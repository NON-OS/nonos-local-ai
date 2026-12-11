"use strict";
// NØNOS LOCAL dashboard. No frameworks, no CDNs: everything here is in this file.

const $ = (s) => document.querySelector(s);
const state = { models: {}, current: "qwen4", chat: JSON.parse(localStorage.getItem("nl.chat") || "[]"), busy: false, job: null };

// ---------------------------------------------------------------- markdown
// Escape first, then add a small, safe subset: code blocks, inline code, bold, headings, lists, links.
function esc(s) { return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function md(src) {
  const blocks = [];
  src = src.replace(/```(\w*)\n?([\s\S]*?)(```|$)/g, (_, lang, code) => {
    blocks.push(`<pre>${lang ? `<span class="lang">${esc(lang)}</span>` : ""}<code>${esc(code.replace(/\n$/, ""))}</code></pre>`);
    return `\u0000${blocks.length - 1}\u0000`;
  });
  let html = esc(src)
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  const out = [];
  let list = null;
  for (const line of html.split("\n")) {
    const li = line.match(/^\s*(?:[-*]|\d+\.)\s+(.*)/);
    if (li) { if (!list) { out.push("<ul>"); list = true; } out.push(`<li>${li[1]}</li>`); continue; }
    if (list) { out.push("</ul>"); list = null; }
    const h = line.match(/^#{1,4}\s+(.*)/);
    if (h) out.push(`<h2>${h[1]}</h2>`);
    else if (line.trim()) out.push(`<p>${line}</p>`);
  }
  if (list) out.push("</ul>");
  return out.join("").replace(/\u0000(\d+)\u0000/g, (_, i) => blocks[+i]);
}

// ---------------------------------------------------------------- api
async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {});
  return r.json();
}
async function stream(path, body, onEvent, signal) {
  const r = await fetch(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal });
  const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
  for (;;) {
    const { value, done } = await reader.read(); if (done) break;
    buf += dec.decode(value, { stream: true });
    let i; while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
      if (chunk.startsWith("data: ")) onEvent(JSON.parse(chunk.slice(6)));
    }
  }
}

// ---------------------------------------------------------------- sidebar
async function loadModels() {
  state.models = await api("/api/models");
  const box = $("#models"); box.innerHTML = "";
  for (const [k, m] of Object.entries(state.models)) {
    const b = document.createElement("button");
    b.className = "model" + (m.installed ? "" : " missing"); b.dataset.key = k;
    b.innerHTML = `<b>${esc(m.label)}</b><small>${esc(m.note)}</small><div class="tags"><span class="tag">${m.ram_gb} GB</span><span class="tag">~${m.tok_s} tok/s</span>${m.uncensored ? '<span class="tag unc">uncensored</span>' : ""}</div>`;
    b.onclick = () => { if (!m.installed || state.busy) return; state.current = k; paintModels(); api("/api/load", { model: k }); };
    box.appendChild(b);
  }
  for (const sel of ["#cDrafter", "#cJudge", "#aModel"]) {
    $(sel).innerHTML = Object.entries(state.models).filter(([, m]) => m.installed).map(([k, m]) => `<option value="${k}">${esc(m.label)}</option>`).join("");
  }
  $("#cDrafter").value = "deepseek"; $("#cJudge").value = "qwen4"; $("#aModel").value = "qwen4";
  paintModels();
}
function paintModels(st) {
  document.querySelectorAll(".model").forEach((b) => {
    b.classList.toggle("on", st ? st.model === b.dataset.key && st.state === "ready" : false);
    b.classList.toggle("loading", st ? st.model === b.dataset.key && st.state === "loading" : false);
    b.style.outline = b.dataset.key === state.current ? "1px dashed var(--cyan)" : "";
  });
}
async function poll() {
  try {
    const s = await api("/api/status");
    const pct = Math.min(100, (s.memory.used_gb / s.memory.total_gb) * 100);
    $("#ramBar").style.width = pct + "%";
    $("#ramTxt").textContent = `${s.memory.used_gb}/${s.memory.total_gb} GB`;
    $("#rss").textContent = s.model_rss_gb ? s.model_rss_gb + " GB" : "--";
    $("#toks").textContent = s.tok_s ? s.tok_s + " tok/s" : "--";
    $("#state").textContent = s.model ? `${s.model} · ${s.state}` : "idle";
    $("#state").className = s.state === "ready" ? "ok" : s.state === "error" ? "bad" : s.state === "loading" ? "warn" : "";
    $("#sandbox").textContent = s.sandbox.replace(/^\/Users\/[^/]+/, "~"); $("#sandbox").title = s.sandbox;
    $("#torOn").checked = s.tor.enabled;
    $("#torRun").textContent = s.tor.running ? "running" : "not running"; $("#torRun").className = s.tor.running ? "ok" : "bad";
    if (s.tor.at) { $("#torIp").textContent = s.tor.ok ? `${s.tor.ip} ${s.tor.is_tor ? "(tor)" : "(NOT tor)"}` : "check failed"; $("#torIp").className = s.tor.ok && s.tor.is_tor ? "ok" : "bad"; }
    paintModels(s);
  } catch (e) { $("#state").textContent = "dashboard offline"; $("#state").className = "bad"; }
}
$("#unload").onclick = () => api("/api/unload", {});
$("#torOn").onchange = (e) => api("/api/tor", { enabled: e.target.checked });
$("#torCheck").onclick = async () => { $("#torIp").textContent = "checking..."; await api("/api/tor", { check: true }); poll(); };

// ---------------------------------------------------------------- tabs
document.querySelectorAll("[data-tab]").forEach((b) => b.onclick = () => {
  document.querySelectorAll("[data-tab]").forEach((x) => x.classList.toggle("on", x === b));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.id === "tab-" + b.dataset.tab));
});
function enterSends(ta, form) { ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } }); }

// ---------------------------------------------------------------- chat
function bubble(role, html, label) {
  const d = document.createElement("div"); d.className = "msg " + role;
  d.innerHTML = `<div class="who">${esc(label || (role === "user" ? "YOU" : "AI"))}</div><div class="body">${html}</div>`;
  $("#log").appendChild(d); $("#log").scrollTop = $("#log").scrollHeight; return d;
}
function renderChat() {
  $("#log").innerHTML = "";
  for (const m of state.chat) bubble(m.role === "user" ? "user" : "ai", md(m.content), m.role === "user" ? "YOU" : (m.model || "AI").toUpperCase());
}
function save() { localStorage.setItem("nl.chat", JSON.stringify(state.chat.slice(-200))); }
let chatAbort = null;
$("#chatForm").onsubmit = async (e) => {
  e.preventDefault(); const text = $("#chatIn").value.trim(); if (!text || state.busy) return;
  state.busy = true; $("#chatIn").value = ""; $("#chatStop").hidden = false;
  state.chat.push({ role: "user", content: text }); bubble("user", md(text));
  const model = state.current, d = bubble("ai", "", model.toUpperCase()), body = d.querySelector(".body");
  let answer = "", think = "", thinkEl = null;
  chatAbort = new AbortController();
  try {
    await stream("/api/chat", { model, messages: state.chat.map(({ role, content }) => ({ role, content })) }, (ev) => {
      if (ev.kind === "status") $("#chatStatus").textContent = ev.text + "...";
      if (ev.kind === "think") { think += ev.text; if (!thinkEl) { thinkEl = document.createElement("details"); thinkEl.className = "think"; thinkEl.innerHTML = "<summary>REASONING</summary><div></div>"; d.insertBefore(thinkEl, body); } thinkEl.querySelector("div").textContent = think; }
      if (ev.kind === "text") { answer += ev.text; body.innerHTML = md(answer); $("#chatStatus").textContent = "streaming"; }
      if (ev.kind === "done") $("#chatStatus").textContent = `${ev.tok_s} tok/s`;
      if (ev.kind === "error") { d.classList.add("err"); body.textContent = ev.text; }
      $("#log").scrollTop = $("#log").scrollHeight;
    }, chatAbort.signal);
  } catch (err) { if (err.name !== "AbortError") { d.classList.add("err"); body.textContent = String(err); } }
  if (answer) { state.chat.push({ role: "assistant", content: answer, model }); save(); }
  state.busy = false; $("#chatStop").hidden = true; chatAbort = null;
};
$("#chatStop").onclick = () => chatAbort && chatAbort.abort();
$("#newChat").onclick = () => { if (state.busy) return; state.chat = []; save(); renderChat(); };
enterSends($("#chatIn"), $("#chatForm"));

// ---------------------------------------------------------------- council
$("#councilForm").onsubmit = async (e) => {
  e.preventDefault(); const text = $("#councilIn").value.trim(); if (!text || state.busy) return;
  state.busy = true; let draft = "", final = "";
  $("#cDrafterName").textContent = $("#cDrafter").value; $("#cJudgeName").textContent = $("#cJudge").value;
  $("#cDraft").innerHTML = ""; $("#cFinal").innerHTML = "";
  try {
    await stream("/api/council", { drafter: $("#cDrafter").value, judge: $("#cJudge").value, messages: [{ role: "user", content: text }] }, (ev) => {
      if (ev.kind === "status") $("#councilStatus").textContent = ev.text + "...";
      if (ev.kind === "draft") { draft += ev.text; $("#cDraft").innerHTML = md(draft); }
      if (ev.kind === "text") { final += ev.text; $("#cFinal").innerHTML = md(final); }
      if (ev.kind === "done") $("#councilStatus").textContent = "done";
      if (ev.kind === "error") $("#councilStatus").textContent = "error: " + ev.text;
    });
  } finally { state.busy = false; }
};
enterSends($("#councilIn"), $("#councilForm"));

// ---------------------------------------------------------------- agent
function ev(cls, html) { const d = document.createElement("div"); d.className = "ev " + cls; d.innerHTML = html; $("#agentLog").appendChild(d); $("#agentLog").scrollTop = $("#agentLog").scrollHeight; return d; }
function argsText(name, a) { if (name === "run") return a.command; if (name === "write_file") return `${a.path} (${(a.content || "").length} bytes)`; if (name === "web_fetch") return a.url; return JSON.stringify(a); }
$("#agentForm").onsubmit = async (e) => {
  e.preventDefault(); const task = $("#agentIn").value.trim(); if (!task || state.job) return;
  $("#agentLog").innerHTML = ""; ev("final", `<b>TASK</b> ${esc(task)}`);
  const { id } = await api("/api/agent/start", { task, model: $("#aModel").value, auto: $("#aAuto").checked });
  state.job = id; $("#agentKill").hidden = false; $("#agentStatus").textContent = "running";
  let live = null;
  const es = new EventSource("/api/agent/events/" + id);
  es.onmessage = (m) => {
    const x = JSON.parse(m.data);
    if (x.kind === "step") { ev("step", `STEP ${x.n}`); live = null; }
    if (x.kind === "token") { if (!live) live = ev("thinking", ""); live.textContent += x.text; }
    if (x.kind === "tool") { live = null; ev("tool", `<b>${esc(x.name)}</b> ${esc(argsText(x.name, x.args))}`); }
    if (x.kind === "approve") {
      const d = ev("approve", `<b>APPROVE ${esc(x.name)}?</b>\n${esc(x.name === "write_file" ? x.args.path + "\n\n" + (x.args.content || "").slice(0, 1500) : argsText(x.name, x.args))}<div class="row"><button class="ok-btn">ALLOW</button><button class="ghost no-btn">refuse</button></div>`);
      const answer = (ok) => { api("/api/agent/approve", { id, approval: x.id, ok }); d.querySelector(".row").textContent = ok ? "allowed" : "refused"; };
      d.querySelector(".ok-btn").onclick = () => answer(true); d.querySelector(".no-btn").onclick = () => answer(false);
    }
    if (x.kind === "result") ev("result", esc(x.text));
    if (x.kind === "final") { live = null; ev("final", md(x.text)); }
    if (x.kind === "error") ev("error", esc(x.text));
    if (x.kind === "stopped") ev("error", "stopped by you");
    if (x.kind === "done") { es.close(); state.job = null; $("#agentKill").hidden = true; $("#agentStatus").textContent = "finished"; }
  };
};
$("#agentKill").onclick = () => state.job && api("/api/agent/stop", { id: state.job });
enterSends($("#agentIn"), $("#agentForm"));

loadModels(); renderChat(); poll(); setInterval(poll, 2000);
