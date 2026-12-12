"use strict";
// NØNOS LOCAL dashboard. Plain browser JavaScript: no framework, no CDN, no build step.
// Everything the page needs is served by server/nonos_local.py from 127.0.0.1.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const state = {
  models: {},
  current: null,
  chat: [],
  chatId: null,
  chats: [],
  busy: false,
  job: null,
  lastJob: null,
};

// ------------------------------------------------------------------ theme + logo
function setTheme(name) {
  document.documentElement.dataset.theme = name;
  localStorage.setItem("nl.theme", name);
  $$(".themes button").forEach((b) => b.classList.toggle("on", b.dataset.theme === name));
}
$$(".themes button").forEach((b) => (b.onclick = () => setTheme(b.dataset.theme)));
setTheme(localStorage.getItem("nl.theme") || "rosa");

// The official artwork is inlined so its colours follow the theme.
$$("[data-logo]").forEach(async (el) => {
  const svg = await (await fetch(`brand/${el.dataset.logo}.svg`)).text();
  el.innerHTML = svg;
  el.firstElementChild?.classList.add("logo");
  el.firstElementChild?.setAttribute("role", "img");
});

// ------------------------------------------------------------------ markdown
// Escape everything first, then add back a small safe subset.
function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
function md(src) {
  const blocks = [];
  src = src.replace(/```(\w*)\n?([\s\S]*?)(```|$)/g, (_, lang, code) => {
    blocks.push(`<pre>${lang ? `<span class="lang">${esc(lang)}</span>` : ""}<code>${esc(code.replace(/\n$/, ""))}</code></pre>`);
    return `\u0000${blocks.length - 1}\u0000`;
  });
  const html = esc(src)
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  const out = [];
  let inList = false;
  for (const line of html.split("\n")) {
    const li = line.match(/^\s*(?:[-*]|\d+\.)\s+(.*)/);
    if (li) {
      if (!inList) out.push("<ul>");
      inList = true;
      out.push(`<li>${li[1]}</li>`);
      continue;
    }
    if (inList) out.push("</ul>");
    inList = false;
    const h = line.match(/^#{1,4}\s+(.*)/);
    if (h) out.push(`<h2>${h[1]}</h2>`);
    else if (line.trim()) out.push(`<p>${line}</p>`);
  }
  if (inList) out.push("</ul>");
  return out.join("").replace(/\u0000(\d+)\u0000/g, (_, i) => blocks[+i]);
}

// ------------------------------------------------------------------ api
async function api(path, body) {
  const opts = body ? { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {};
  const r = await fetch(path, opts);
  if (r.status === 404) return { missing: true };
  return r.json();
}
async function stream(path, body, onEvent, signal) {
  const r = await fetch(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal });
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      if (chunk.startsWith("data: ")) onEvent(JSON.parse(chunk.slice(6)));
    }
  }
}
const unit = (n, u) => `${n}<small>${u}</small>`;
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s) % 60).padStart(2, "0")}`;

// ------------------------------------------------------------------ sidebar
async function loadModels() {
  state.models = await api("/api/models");
  const keys = Object.keys(state.models);
  state.current = localStorage.getItem("nl.model");
  if (!state.models[state.current]?.installed) state.current = keys.find((k) => state.models[k].installed) || keys[0];

  const box = $("#models");
  box.innerHTML = "";
  // the engine's big model goes first so it is never below the fold; the default stays the first in models.json
  const ordered = Object.entries(state.models).sort(([, a], [, b]) => (b.engine === "nonos") - (a.engine === "nonos"));
  for (const [k, m] of ordered) {
    const b = document.createElement("button");
    b.className = "model" + (m.installed ? "" : " missing") + (m.engine === "nonos" ? " engine" : "");
    b.dataset.key = k;
    b.innerHTML = `<b>${esc(m.label)}</b><small>${esc(m.note)}</small>
      <div class="tags"><span class="tag">${m.ram_gb} GB</span><span class="tag">~${m.tok_s} tok/s</span>${m.uncensored ? '<span class="tag unc">uncensored</span>' : ""}${m.engine === "nonos" ? '<span class="tag unc">nønos engine</span>' : ""}</div>`;
    b.title = m.installed ? "Use this model for chat" : "Not downloaded. Run scripts/setup.sh";
    b.onclick = () => {
      if (!m.installed || state.busy) return;
      state.current = k;
      localStorage.setItem("nl.model", k);
      paintModels();
      api("/api/load", { model: k });
    };
    box.appendChild(b);
  }
  const options = Object.entries(state.models)
    .filter(([, m]) => m.installed)
    .map(([k, m]) => `<option value="${k}">${esc(m.label)}</option>`)
    .join("");
  for (const sel of ["#cDrafter", "#cJudge", "#aModel"]) $(sel).innerHTML = options;
  // Council: the smaller model drafts, the bigger one judges.
  const bySize = keys.filter((k) => state.models[k].installed).sort((a, b) => state.models[a].ram_gb - state.models[b].ram_gb);
  if (bySize.length) {
    $("#cDrafter").value = bySize[0];
    $("#cJudge").value = bySize[bySize.length - 1];
    $("#aModel").value = bySize[bySize.length - 1];
  }
  paintModels();
}
function paintModels(st) {
  $$(".model").forEach((b) => {
    const k = b.dataset.key;
    b.classList.toggle("on", !!st && st.model === k && st.state === "ready");
    b.classList.toggle("loading", !!st && st.model === k && (st.state === "loading" || st.state === "warming"));
    b.classList.toggle("picked", k === state.current);
  });
}

// Battery: what the Mac draws, how full it is, and how hard the dashboard runs it.
function paintPower(pw) {
  const b = pw && pw.battery;
  $("#powerStat").hidden = !b;
  if (!b) return;
  $("#powerProf").textContent = { plugged: "CHARGER", battery: "BATTERY", saver: "SAVER" }[pw.profile] || "--";
  $("#powerTxt").innerHTML = unit(b.percent ?? "--", "%") + (b.watts ? ` <small>${b.watts} W</small>` : "");
  $("#powerBar").style.width = (b.percent || 0) + "%";
  $("#powerStat").classList.toggle("lowbat", pw.profile === "saver");
  const bits = [];
  if (b.on_ac) bits.push(b.charging ? "charging" : "on the charger");
  else if (b.minutes_left) bits.push(`${Math.floor(b.minutes_left / 60)} h ${b.minutes_left % 60} min left`);
  if (pw.idle_unload_min) bits.push(`model sleeps after ${pw.idle_unload_min} idle min`);
  if (b.health_pct) bits.push(`health ${b.health_pct} %`);
  $("#powerSub").textContent = pw.note || bits.join(" · ");
}

async function poll() {
  try {
    const s = await api("/api/status");
    const pct = Math.min(100, (s.memory.used_gb / s.memory.total_gb) * 100);
    $("#ramBar").style.width = pct + "%";
    $("#ramTxt").innerHTML = unit(`${s.memory.used_gb} / ${s.memory.total_gb}`, "GB");
    $("#rss").textContent = s.model_rss_gb ? s.model_rss_gb : "--";
    $("#toks").textContent = s.tok_s ? s.tok_s : "--";
    $("#state").textContent = s.model ? `${s.model} · ${s.state}` : "idle";
    $("#state").className = { ready: "ok", error: "bad", loading: "warn", warming: "warn" }[s.state] || "";
    $("#sandbox").textContent = s.sandbox.replace(/^\/Users\/[^/]+/, "~");
    $("#aFolder").placeholder = "empty = a new folder for this task";
    $("#sandbox").title = s.sandbox;
    $("#footState").textContent = `127.0.0.1 // ${s.model ? s.model.toUpperCase() + " " + s.state.toUpperCase() : "NO MODEL LOADED"}`;

    $("#torOn").checked = s.tor.enabled;
    $("#torOn").disabled = !!s.tor.tor_only;
    $("#torOnly").checked = !!s.tor.tor_only;
    $("#torRun").textContent = s.tor.running ? "running" : "not running";
    $("#torRun").className = s.tor.running ? "ok" : "bad";
    $("#torBadge").textContent = !s.tor.running ? "OFF" : s.tor.enabled ? "ON" : "STANDBY";
    $("#torBadge").className = "badge" + (s.tor.running && s.tor.enabled ? "" : " next");
    if (s.tor.at && !torDetail) {
      $("#torIp").textContent = s.tor.ok ? `${s.tor.ip}${s.tor.is_tor ? "" : " NOT TOR"}` : "check failed";
      $("#torIp").className = s.tor.ok && s.tor.is_tor ? "ok" : "bad";
    }
    paintPower(s.power);
    const route = s.tor.enabled && s.tor.running ? "through Tor" : "direct, Tor is off";
    $("#cWebTxt").textContent = s.tor.enabled && s.tor.running ? "read links · tor" : "read links · direct";
    $("#cWeb").parentElement.title = `Reads any link or domain you mention, ${route}. Sites see your IP when it is direct.`;
    const hb = $("#histBadge");
    if (hb && s.chats_key === "file") { hb.textContent = "KEY IN A FILE"; hb.title = "The Keychain refused the key, so it is in ~/local-ai/chats.key. Chats are encrypted, but the key sits next to them."; }
    paintModels(s);
  } catch {
    $("#state").textContent = "dashboard offline";
    $("#state").className = "bad";
  }
}

// Tor. The detailed endpoints are optional: older servers only have /api/tor.
let torDetail = false;
async function torStatus() {
  const t = await api("/api/tor/status").catch(() => ({ missing: true }));
  if (t.missing) return;
  torDetail = true;
  $("#torBoot").textContent = t.bootstrap == null ? "unknown" : `${t.bootstrap}% built`;
  $("#torBoot").className = t.bootstrap === 100 ? "ok" : "warn";
  if (t.exit_ip) {
    $("#torIp").textContent = `${t.exit_ip}${t.exit_country ? " · " + t.exit_country : ""}`;
    $("#torIp").className = t.is_tor === false ? "bad" : "ok";
  }
  $("#torIso").textContent = t.isolation ? "one circuit per task" : "shared";
  if (!t.control_port && t.bootstrap == null) { $("#torBoot").textContent = "no control port"; $("#torBoot").className = "warn"; $("#torBoot").title = "Add ControlPort 9051 and CookieAuthentication 1 to torrc to see build progress and exit country"; }
  $("#torIso").className = t.isolation ? "ok" : "warn";
}
$("#unload").onclick = () => api("/api/unload", {});
$("#torOn").onchange = (e) => api("/api/tor", { enabled: e.target.checked });
$("#torOnly").onchange = (e) => api("/api/tor", { tor_only: e.target.checked }).then(poll);
$("#torCheck").onclick = async () => {
  $("#torIp").textContent = "checking...";
  await api("/api/tor", { check: true });
  torDetail = false;
  await poll();
  torStatus();
};
$("#torLeak").onclick = async () => {
  const out = $("#torLeakOut");
  out.innerHTML = "<li>running...</li>";
  const r = await api("/api/tor/leaktest", {});
  if (r.missing) return (out.innerHTML = "<li class='fail'>this server has no leak test yet</li>");
  out.innerHTML = (r.checks || [])
    .map((c) => `<li class="${c.pass ? "pass" : "fail"}" title="${esc(c.detail || "")}">${esc(c.check || c.name)}</li>`)
    .join("");
};
$("#torNew").onclick = async () => {
  const r = await api("/api/tor/newnym", {});
  $("#torIp").textContent = r.missing ? "not available" : r.ok ? "new circuits, check again" : r.error || "refused";
};

// ------------------------------------------------------------------ tabs
function openTab(name) {
  $$("[data-tab]").forEach((x) => x.classList.toggle("on", x.dataset.tab === name));
  $$(".tab").forEach((t) => t.classList.toggle("on", t.id === "tab-" + name));
  if (name === "setup") loadSetup();
}
$$("[data-tab]").forEach((b) => (b.onclick = () => openTab(b.dataset.tab)));
function enterSends(ta, form) {
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      form.requestSubmit();
    }
  });
}
document.addEventListener("keydown", (e) => {
  if (!(e.metaKey || e.ctrlKey)) return;
  const n = { 1: "chat", 2: "council", 3: "agent", 4: "setup" }[e.key];
  if (n) {
    e.preventDefault();
    openTab(n);
  }
});

// ------------------------------------------------------------------ chat
const SUGGESTIONS = [
  "Explain how this dashboard keeps my data on my Mac",
  "Write a Rust function that parses an ELF header",
  "Read nonos.software and tell me what it is",
  "Roast my monthly AI subscriptions",
];
function bubble(role, html, label) {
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
function renderChat() {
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
async function saveChat() {
  if (!state.chat.length) return;
  const r = await api("/api/chats/save", { id: state.chatId, messages: state.chat }).catch(() => null);
  if (!r || r.missing || r.error) return;
  state.chatId = r.id;
  localStorage.setItem("nl.chatId", r.id);
  loadHistory();
}
async function loadHistory() {
  const r = await api("/api/chats").catch(() => null);
  if (!r || r.missing) return ($(".history").hidden = true);
  state.chats = r.chats;
  renderHistory();
}
function ago(t) {
  const s = Date.now() / 1000 - t;
  if (s < 3600) return Math.max(1, Math.round(s / 60)) + "m";
  if (s < 86400) return Math.round(s / 3600) + "h";
  return Math.round(s / 86400) + "d";
}
function renderHistory() {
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
function renameChat(li, c) {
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
async function openChat(id) {
  if (state.busy) return;
  const c = await api("/api/chats/" + id).catch(() => null);
  if (!c || c.missing) return loadHistory();
  state.chat = c.messages; state.chatId = id;
  localStorage.setItem("nl.chatId", id);
  renderChat(); renderHistory();
  $("#chatStatus").textContent = "";
}
function startNewChat() {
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
async function migrateOldChat() {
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

// ------------------------------------------------------------------ council
function flow(step) {
  const order = ["draft", "swap", "judge"];
  $$("#cFlow b").forEach((b) => {
    const i = order.indexOf(b.dataset.s), at = order.indexOf(step);
    b.className = step === "done" || i < at ? "done" : i === at ? "on" : "";
  });
}
$("#councilForm").onsubmit = async (e) => {
  e.preventDefault();
  const text = $("#councilIn").value.trim();
  if (!text || state.busy) return;
  state.busy = true;
  let draft = "", final = "";
  $("#cDrafterName").textContent = $("#cDrafter").value;
  $("#cJudgeName").textContent = $("#cJudge").value;
  $("#cDraft").innerHTML = "";
  $("#cFinal").innerHTML = "";
  flow("draft");
  try {
    await stream("/api/council", { drafter: $("#cDrafter").value, judge: $("#cJudge").value, messages: [{ role: "user", content: text }] }, (ev) => {
      if (ev.kind === "status") {
        $("#councilStatus").textContent = ev.text + "...";
        if (/load|swap/i.test(ev.text) && draft) flow("swap");
      }
      if (ev.kind === "draft") { draft += ev.text; $("#cDraft").innerHTML = md(draft); }
      if (ev.kind === "text") { if (!final) flow("judge"); final += ev.text; $("#cFinal").innerHTML = md(final); }
      if (ev.kind === "done") { $("#councilStatus").textContent = "done"; flow("done"); }
      if (ev.kind === "error") $("#councilStatus").textContent = "error: " + ev.text;
    });
  } finally {
    state.busy = false;
  }
};
enterSends($("#councilIn"), $("#councilForm"));

// ------------------------------------------------------------------ agent
const ACT = {
  tree: (a) => ["MAP", a.path && a.path !== "." ? a.path : "project"],
  search: (a) => ["SEARCH", a.pattern],
  read_file: (a) => ["READ", `${short(a.path)}${a.start ? `  lines ${a.start}-${a.end || ""}` : ""}`],
  edit_file: (a) => ["EDIT", short(a.path)],
  write_file: (a) => ["CREATE", `${short(a.path)}  ${(a.content || "").split("\n").length} lines`],
  run: (a) => ["RUN", a.command],
  web_fetch: (a) => ["FETCH", a.url],
};
function short(p) {
  const folder = $("#aFolder").value.trim().replace(/^~/, "");
  let s = String(p || "").replace(/^.*\/local-ai\/workspace\//, "");
  if (folder.length > 1) {
    const i = s.indexOf(folder);
    if (i >= 0) s = s.slice(i + folder.length).replace(/^\//, "");
  }
  return s || ".";
}
function argsText(name, a) {
  if (name === "run") return a.command;
  if (name === "write_file") return `${a.path} (${(a.content || "").length} bytes)`;
  if (name === "edit_file") return `${a.path}\n--- old\n${a.old || ""}\n+++ new\n${a.new || ""}`;
  if (name === "read_file") return a.path;
  if (name === "web_fetch") return a.url;
  return JSON.stringify(a, null, 2);
}
function summarize(name, text) {
  const lines = text.split("\n");
  if (text.startsWith("ERROR") || /^(refused|blocked)/i.test(text)) return ["bad", lines[0]];
  if (name === "run") {
    const m = /^exit (-?\d+)/.exec(text);
    const code = m ? +m[1] : null;
    return [code === 0 ? "ok" : code === null ? "" : "bad", `${m ? "exit " + m[1] + " · " : ""}${lines.length - 1} lines of output`];
  }
  if (name === "read_file") return ["", lines[0]];
  if (name === "search") return ["", `${text === "(no matches)" ? 0 : lines.length} matches`];
  if (name === "tree") return ["", `${lines.length} entries`];
  return ["ok", lines[0].slice(0, 140)];
}
const nearBottom = (el) => el.scrollHeight - el.scrollTop - el.clientHeight < 80;
function addCard(cls, html) {
  const log = $("#agentLog"), stick = nearBottom(log);
  const d = document.createElement("div");
  d.className = "card " + cls;
  d.innerHTML = html;
  log.appendChild(d);
  if (stick) log.scrollTop = log.scrollHeight;
  return d;
}

$("#aFolder").value = localStorage.getItem("nl.folder") || "";
$("#agentLog").innerHTML = `<div class="idle-card"><h2>It works<br>while you watch.</h2>
  <p class="dim">Point it at a folder and say what you want done.</p>
  <ul><li>Locked to that folder by the macOS kernel</li><li>No internet for its commands unless you pick Tor</li>
  <li>Anything it reads from the web makes it ask you again</li><li>One click undoes every change</li></ul></div>`;
$("#aNet").value = localStorage.getItem("nl.net") || "off";

$("#agentForm").onsubmit = async (e) => {
  e.preventDefault();
  const task = $("#agentIn").value.trim();
  if (!task || state.job) return;
  const folder = $("#aFolder").value.trim();
  const net = $("#aNet").value;
  localStorage.setItem("nl.folder", folder);
  localStorage.setItem("nl.net", net);

  $("#agentLog").innerHTML = "";
  $("#taint").hidden = true;
  const taskCard = addCard("task", `<div class="lbl">TASK // <span class="where">${esc(folder || "new folder")}</span>${net === "tor" ? " // INTERNET VIA TOR" : ""}</div><div>${esc(task)}</div>`);
  const r = await api("/api/agent/start", { task, model: $("#aModel").value, auto: $("#aAuto").checked, folder, net });
  if (r.error) return void addCard("error", esc(r.error));
  if (r.folder) $(".where", taskCard).textContent = r.folder.replace(/^\/Users\/[^/]+/, "~");

  const id = r.id, t0 = performance.now();
  state.job = state.lastJob = id;
  $("#agentKill").hidden = false;
  $("#agentUndo").hidden = true;
  let card = null, thought = null, step = 0, action = "starting", tStep = t0, lastName = "", edits = 0, runs = 0;
  const bar = $("#agentBar");
  bar.hidden = false;
  const paint = (live = true) => {
    bar.innerHTML = `${live ? '<span class="pulse"></span>' : ""}<b>STEP ${step || "-"}</b><span class="act">${esc(action)}</span>
      <span>${edits} edits · ${runs} runs</span><span>${clock((performance.now() - t0) / 1000)}</span>`;
  };
  const ticker = setInterval(paint, 500);
  paint();

  const es = new EventSource("/api/agent/events/" + id);
  es.onmessage = (m) => {
    const x = JSON.parse(m.data);
    const log = $("#agentLog");
    switch (x.kind) {
      case "step":
        step = x.n;
        tStep = performance.now();
        action = "thinking";
        card = addCard("step", `<div class="hd"><span class="n">${x.n}</span><span class="what">thinking…</span><span class="time"></span></div>`);
        thought = null;
        break;
      case "token":
        if (x.part === "tool") { action = "writing the next action"; break; }
        if (!card) break;
        if (!thought) {
          thought = document.createElement("div");
          thought.className = x.part === "think" ? "thought dim" : "thought";
          card.appendChild(thought);
        }
        thought.textContent += x.text;
        if (nearBottom(log)) log.scrollTop = log.scrollHeight;
        break;
      case "tool": {
        if (!card) break;
        const [verb, what] = (ACT[x.name] || ((a) => [x.name.toUpperCase(), JSON.stringify(a)]))(x.args);
        lastName = x.name;
        action = `${verb.toLowerCase()} ${what}`.slice(0, 120);
        if (x.name === "edit_file" || x.name === "write_file") edits++;
        if (x.name === "run") runs++;
        $(".what", card).innerHTML = `<span class="verb v-${x.name}">${verb}</span> <code>${esc(what)}</code>`;
        if (x.name === "edit_file") {
          const d = document.createElement("pre");
          d.className = "diff";
          d.innerHTML = [
            ...(x.args.old || "").split("\n").map((l) => `<span class="del">- ${esc(l)}</span>`),
            ...(x.args.new || "").split("\n").map((l) => `<span class="add">+ ${esc(l)}</span>`),
          ].join("\n");
          card.appendChild(d);
        }
        break;
      }
      case "taint":
        $("#taint").hidden = false;
        $("#taintWhy").textContent = (x.reason ? `Step ${x.step} read something that looks like an instruction: "${x.reason}".` : "The agent read content from outside your folder.") + " Commands and edits need your click again for the rest of this task.";
        break;
      case "approve": {
        action = "waiting for you";
        const why = x.why === "tainted" ? `<div class="why">asking because this task read outside content: ${esc(x.taint || "web page")}</div>` : "";
        const d = addCard("approve", `<b>ALLOW ${esc(x.name.toUpperCase())}?</b>${why}<pre>${esc(argsText(x.name, x.args)).slice(0, 2000)}</pre>
          <div class="row"><button class="yes">ALLOW</button><button class="ghost no">refuse</button></div>`);
        const answer = (ok) => {
          api("/api/agent/approve", { id, approval: x.id, ok });
          $(".row", d).textContent = ok ? "allowed" : "refused";
        };
        $(".yes", d).onclick = () => answer(true);
        $(".no", d).onclick = () => answer(false);
        $(".yes", d).focus();
        break;
      }
      case "result": {
        if (!card) break;
        const [cls, sum] = summarize(lastName, x.text);
        const det = document.createElement("details");
        det.className = "res " + cls;
        det.innerHTML = `<summary>${esc(sum)}</summary><pre>${esc(x.text)}</pre>`;
        det.open = cls === "bad";
        card.appendChild(det);
        card.classList.add(cls || "done");
        $(".time", card).textContent = ((performance.now() - tStep) / 1000).toFixed(1) + "s";
        action = "thinking";
        if (nearBottom(log)) log.scrollTop = log.scrollHeight;
        break;
      }
      case "final":
        if (card && thought && !$("details", card)) card.remove();
        addCard("final", `<div class="lbl">DONE // ${clock((performance.now() - t0) / 1000)} // ${step} STEPS</div>${md(x.text)}`);
        break;
      case "redacted":
        addCard("changes", `<div class="lbl">SECRETS HIDDEN</div>${x.count} secret${x.count === 1 ? "" : "s"} in ${esc(x.name)} output masked before the model saw them`);
        break;
      case "changes":
        addCard("changes", `<div class="lbl">FILES CHANGED</div><pre>${esc(x.text)}</pre>`);
        break;
      case "undo":
        addCard("changes", `undone: back to before step ${esc(x.step)}`);
        break;
      case "error":
        addCard("error", esc(x.text));
        break;
      case "stopped":
        addCard("error", "stopped by you");
        break;
      case "done":
        es.close();
        clearInterval(ticker);
        state.job = null;
        $("#agentKill").hidden = true;
        $("#agentUndo").hidden = false;
        action = "finished";
        paint(false);
        break;
    }
  };
};
$("#agentKill").onclick = () => state.job && api("/api/agent/stop", { id: state.job });
$("#agentUndo").onclick = async () => {
  if (!state.lastJob) return;
  const r = await api("/api/agent/undo", { id: state.lastJob });
  addCard(r.error ? "error" : "changes", esc(r.error || r.text));
};
enterSends($("#agentIn"), $("#agentForm"));

// ------------------------------------------------------------------ machine / setup
let setupLoaded = false;
async function loadSetup() {
  if (setupLoaded) return;
  const el = $("#setup");
  el.innerHTML = `<div class="wide"><span class="status">reading this machine...</span></div>`;
  const r = await api("/api/setup").catch(() => ({ missing: true }));
  if (r.missing || r.error) {
    el.innerHTML = `<div class="box wide"><span class="legend">SETUP</span>
      <p>Run the setup from a terminal. It reads your Mac and downloads only the models that fit.</p>
      <code class="cmd">scripts/setup.sh</code></div>`;
    return;
  }
  setupLoaded = true;
  const hw = r.hardware || {};
  const plan = r.plan || {};
  const fmt = (b) => (b == null ? "--" : (b / 1e9).toFixed(b > 1e11 ? 0 : 1));
  const chosen = plan.chosen || [];
  const also = plan.also_fits || [];
  const no = plan.does_not_fit || [];
  const row = (m, cls = "") => `<tr class="${cls}"><td><b>${esc(m.label || m.id)}</b><br><span class="dim mono" style="font-size:12px">${esc(m.quant || "")}${m.installed ? " · on disk" : ""}</span></td><td>${m.ram_gb ?? fmt(m.ram_bytes)} GB</td>
    <td>${m.disk_gb ?? fmt(m.disk_bytes)} GB</td><td>${m.tok_s ? (m.tok_s_measured ? "" : "~") + m.tok_s : "--"}</td><td class="dim">${esc(m.reason || m.why || "")}</td></tr>`;
  const maxTok = Math.max(1, ...chosen.map((m) => m.tok_s || 0));
  el.innerHTML = `
    <div class="wide"><div class="lbl">[ THIS MACHINE ]</div><h2>${esc(hw.chip || "Your Mac")}</h2>${plan.refused ? `<p><b>${esc(plan.refused)}</b></p>` : ""}${(plan.warnings || []).map((w) => `<p class="dim">${esc(w)}</p>`).join("")}</div>
    <div class="stats wide" style="grid-template-columns:repeat(4,1fr)">
      <div class="stat"><span class="legend">MEMORY</span><div class="big">${unit(fmt(hw.mem_bytes), "GB")}</div><p>unified memory</p></div>
      <div class="stat"><span class="legend">CORES</span><div class="big">${hw.p_cores ?? "--"}<small>+ ${hw.e_cores ?? "--"}</small></div><p>performance + efficiency</p></div>
      <div class="stat"><span class="legend">DISK FREE</span><div class="big">${unit(fmt(hw.disk_free_bytes), "GB")}</div><p>for models</p></div>
      <div class="stat"><span class="legend">MACOS</span><div class="big">${esc(hw.macos || "--")}</div><p>${hw.apple_silicon === false ? "Apple Silicon needed" : "supported"}</p></div>
    </div>
    <div class="box wide"><span class="legend">[ RECOMMENDED FOR THIS MAC ]</span><span class="badge">${plan.download_gb ? plan.download_gb + " GB TO DOWNLOAD" : "ALL ON DISK"}</span>
      <table class="plan"><tr><th>model</th><th>ram</th><th>disk</th><th>tok/s</th><th>why</th></tr>
      ${chosen.map((m) => row(m)).join("")}${also.map((m) => row(m)).join("")}${no.map((m) => row(m, "no")).join("")}</table>
    </div>
    <div class="box"><span class="legend">[ SPEED ]</span>
      ${chosen.map((m) => `<div class="barrow"><span>${esc((m.id || "").toUpperCase())}</span><div class="b" style="width:${(100 * (m.tok_s || 0)) / maxTok}%"></div><em>${m.tok_s || "--"}</em></div>`).join("") || "<p class='dim'>no speeds measured yet</p>"}
    </div>
    <div class="box"><span class="legend">[ INSTALL ]</span>
      <p>Downloads only what fits, checks every file, then adds the models here.</p>
      <code class="cmd">scripts/setup.sh</code>
      <p class="dim" style="font-size:14px">Add <b>--tor</b> to download through Tor. Hugging Face sometimes refuses Tor exits.</p>
    </div>
    <div class="box wide"><span class="legend">[ SPEEDS WITH ~ ARE ESTIMATES ]</span>
      <p>Only our two models are measured, on a MacBook Air M5. The rest are scaled from each chip's memory bandwidth. Ran one on your Mac? Tell us the chip, the model and the tok/s the sidebar shows, and we will replace the estimate with your number.</p>
      <code class="cmd">github.com/NON-OS/nonos-local-ai/issues</code>
    </div>
    <div class="box wide"><span class="legend">[ CONNECT YOUR APPS ]</span><span class="badge">YOUR MODELS, ANY APP</span>
      <p>Editors, scripts and chat apps can use Qwen and DeepSeek from this Mac. Give them this address as the server, any text as the key, and a model name. They speak the common chat format most AI apps use, so no plugin is needed. Nothing leaves this Mac, and web pages cannot reach it.</p>
      <code class="cmd">http://127.0.0.1:7777/v1</code>
      <p class="dim" style="font-size:14px">Models: ${Object.entries(state.models || {}).filter(([, m]) => m.installed).map(([k]) => esc(k)).join(", ") || "none installed yet"}. A name this Mac does not have gets the model that is loaded. While an agent task runs, its model stays put.</p>
      <code class="cmd">curl http://127.0.0.1:7777/v1/chat/completions -H 'content-type: application/json' -d '{"model":"qwen4u","messages":[{"role":"user","content":"hi"}]}'</code>
    </div>`;
}

// ------------------------------------------------------------------ start
loadModels();
renderChat();
migrateOldChat().then(async () => {
  await loadHistory();
  const last = localStorage.getItem("nl.chatId");
  if (last && state.chats.some((c) => c.id === last)) openChat(last);
});
document.addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "n" && e.shiftKey) { e.preventDefault(); openTab("chat"); startNewChat(); } });
poll();
torStatus();
setInterval(poll, 2000);
setInterval(torStatus, 30000);
