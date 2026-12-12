// The chat panel: messages, encrypted history, read links and streaming answers.
import { api, stream } from "./api.js";
import { $, $$, state } from "./dom.js";
import { esc, md } from "./markdown.js";
import { enterSends } from "./tabs.js";

export const SUGGESTIONS = [
  "Explain how this dashboard keeps my data on my Mac",
  "Write a Rust function that parses an ELF header",
  "Read nonos.software and tell me what it is",
  "Roast my monthly AI subscriptions",
];
export function bubble(role, html, label) {
  $(".empty", $("#log"))?.remove();
  const d = document.createElement("div");
  d.className = "msg " + role;
  d.innerHTML = `<div class="who"><span>${esc(label)}</span><span class="stamp">${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>${
    role === "ai" ? '<button class="copy" type="button">copy</button>' : ""
  }</div><div class="body">${html}</div>`;
  $(".copy", d)?.addEventListener("click", (e) => {
    navigator.clipboard.writeText(d.dataset.raw || $(".body", d).innerText);
    e.target.textContent = "copied";
    setTimeout(() => (e.target.textContent = "copy"), 1200);
  });
  $("#log").appendChild(d);
  $("#log").scrollTop = $("#log").scrollHeight;
  return d;
}
export function renderChat() {
  const log = $("#log");
  log.innerHTML = "";
  if (!state.chat.length) {
    log.innerHTML = `<div class="empty"><h2>Your AI.<br>Your machine.</h2>
      <p>Nothing you type here leaves this Mac. Ask anything.</p>
      <div class="sugg">${SUGGESTIONS.map((s) => `<button type="button">${esc(s)}</button>`).join("")}</div></div>`;
    $$(".sugg button", log).forEach((b) => (b.onclick = () => { $("#chatIn").value = b.textContent; $("#chatIn").focus(); }));
    return;
  }
  for (const m of state.chat) {
    const d = bubble(m.role === "user" ? "user" : "ai", md(m.content), m.role === "user" ? "YOU" : (m.model || "AI").toUpperCase());
    d.dataset.raw = m.content;
  }
}
// Chats are saved on this Mac by the server, encrypted (AES-256-GCM, key in the macOS Keychain).
// The browser keeps only which chat is open.
export async function saveChat() {
  if (!state.chat.length) return;
  const r = await api("/api/chats/save", { id: state.chatId, messages: state.chat }).catch(() => null);
  if (!r || r.missing || r.error) return;
  state.chatId = r.id;
  localStorage.setItem("nl.chatId", r.id);
  loadHistory();
}
export async function loadHistory() {
  const r = await api("/api/chats").catch(() => null);
  if (!r || r.missing) return ($(".history").hidden = true);
  state.chats = r.chats;
  renderHistory();
}
export function ago(t) {
  const s = Date.now() / 1000 - t;
  if (s < 3600) return Math.max(1, Math.round(s / 60)) + "m";
  if (s < 86400) return Math.round(s / 3600) + "h";
  return Math.round(s / 86400) + "d";
}
export function renderHistory() {
  const q = $("#histFind").value.trim().toLowerCase();
  const list = state.chats.filter((c) => !q || c.title.toLowerCase().includes(q));
  const ul = $("#histList");
  ul.innerHTML = list.length ? "" : `<li class="none">${q ? "no match" : "nothing saved yet"}</li>`;
  for (const c of list) {
    const li = document.createElement("li");
    li.className = c.id === state.chatId ? "on" : "";
    li.title = "Click to open, double-click to rename";
    li.innerHTML = `<span class="t">${esc(c.title)}</span><span class="d">${ago(c.updated)}</span><button type="button" class="x" title="delete">✕</button>`;
    li.onclick = () => openChat(c.id);
    li.ondblclick = (e) => { e.stopPropagation(); renameChat(li, c); };
    const x = $(".x", li);
    x.onclick = async (e) => {
      e.stopPropagation();
      if (!x.classList.contains("sure")) { x.classList.add("sure"); x.textContent = "sure?"; setTimeout(() => { x.classList.remove("sure"); x.textContent = "✕"; }, 2500); return; }
      await api("/api/chats/delete", { id: c.id });
      if (c.id === state.chatId) startNewChat();
      loadHistory();
    };
    ul.appendChild(li);
  }
}
export function renameChat(li, c) {
  const t = $(".t", li);
  const input = document.createElement("input");
  input.value = c.title;
  t.replaceWith(input);
  input.focus(); input.select();
  const done = async (keep) => {
    if (keep && input.value.trim() && input.value !== c.title) await api("/api/chats/rename", { id: c.id, title: input.value.trim() });
    loadHistory();
  };
  input.onkeydown = (e) => { if (e.key === "Enter") done(true); if (e.key === "Escape") done(false); };
  input.onblur = () => done(true);
  input.onclick = (e) => e.stopPropagation();
}
export async function openChat(id) {
  if (state.busy) return;
  const c = await api("/api/chats/" + id).catch(() => null);
  if (!c || c.missing) return loadHistory();
  state.chat = c.messages; state.chatId = id;
  localStorage.setItem("nl.chatId", id);
  renderChat(); renderHistory();
  $("#chatStatus").textContent = "";
}
export function startNewChat() {
  if (state.busy) return;
  state.chat = []; state.chatId = null;
  localStorage.removeItem("nl.chatId");
  renderChat(); renderHistory();
  $("#chatStatus").textContent = "";
  $("#chatIn").focus();
}
$("#histNew").onclick = startNewChat;
$("#histFind").oninput = renderHistory;
// One-time move of a chat kept by older versions in the browser's own storage.
export async function migrateOldChat() {
  const old = JSON.parse(localStorage.getItem("nl.chat") || "[]");
  if (!old.length) return;
  const r = await api("/api/chats/save", { messages: old }).catch(() => null);
  if (r && r.id) localStorage.removeItem("nl.chat");
}

let chatAbort = null;
$("#chatForm").onsubmit = async (e) => {
  e.preventDefault();
  const text = $("#chatIn").value.trim();
  if (!text || state.busy) return;
  state.busy = true;
  $("#chatIn").value = "";
  $("#chatStop").hidden = false;
  state.chat.push({ role: "user", content: text });
  bubble("user", md(text), "YOU");

  const model = state.current;
  const d = bubble("ai", "", model.toUpperCase());
  const body = $(".body", d);
  d.classList.add("streaming");
  let answer = "", think = "", thinkEl = null, srcEl = null, n = 0, t0 = 0;
  const live = (what) => {
    const s = (performance.now() - t0) / 1000;
    $("#chatStatus").textContent = `${what} · ${n} tokens · ${s > 0.5 ? (n / s).toFixed(1) : "…"} tok/s`;
  };
  const onEvent = (ev) => {
    if (ev.kind === "status" && ev.text !== "signing receipt") $("#chatStatus").textContent = ev.text + "...";
    if (ev.kind === "source") {
      if (!srcEl) { srcEl = document.createElement("div"); srcEl.className = "sources"; d.insertBefore(srcEl, body); }
      const c = document.createElement("span");
      c.textContent = ev.error ? `✕ ${ev.url}` : `read ${ev.url}`;
      if (ev.error) { c.className = "bad"; c.title = ev.error; }
      srcEl.appendChild(c);
    }
    if (ev.kind === "think") {
      t0 ||= performance.now();
      n++;
      think += ev.text;
      if (!thinkEl) {
        thinkEl = document.createElement("details");
        thinkEl.className = "think";
        thinkEl.open = true;
        thinkEl.innerHTML = "<summary>REASONING</summary><div></div>";
        d.insertBefore(thinkEl, body);
      }
      const box = $("div", thinkEl);
      box.textContent = think;
      box.scrollTop = box.scrollHeight;
      live("thinking");
    }
    if (ev.kind === "text") {
      t0 ||= performance.now();
      n++;
      if (thinkEl?.open && !answer) thinkEl.open = false;
      answer += ev.text;
      body.innerHTML = md(answer);
      live("writing");
    }
    if (ev.kind === "done") $("#chatStatus").textContent = `${ev.tok_s} tok/s · ${n} tokens`;
    if (ev.kind === "error") { d.classList.add("err"); body.textContent = ev.text; }
    const log = $("#log");
    log.scrollTop = log.scrollHeight;
  };
  chatAbort = new AbortController();
  try {
    await stream("/api/chat", {
      model,
      think: $("#cThink").checked,
      web: $("#cWeb").checked,
      messages: state.chat.map(({ role, content }) => ({ role, content })),
    }, onEvent, chatAbort.signal);
  } catch (err) {
    if (err.name !== "AbortError") { d.classList.add("err"); body.textContent = String(err); }
  }
  d.classList.remove("streaming");
  d.dataset.raw = answer;
  if (answer) { state.chat.push({ role: "assistant", content: answer, model }); saveChat(); }
  state.busy = false;
  $("#chatStop").hidden = true;
  chatAbort = null;
};
$("#chatStop").onclick = () => chatAbort?.abort();
enterSends($("#chatIn"), $("#chatForm"));
