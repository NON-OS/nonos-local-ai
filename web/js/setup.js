// The machine panel: what this Mac can run and how to connect other apps.
import { api, unit } from "./api.js";
import { $, state } from "./dom.js";
import { esc } from "./markdown.js";

let setupLoaded = false;
export async function loadSetup() {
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
      <p>Only our three models are measured, on a 24 GB Apple M5. The rest are scaled from each chip's memory bandwidth. Ran one on your Mac? Tell us the chip, the model and the tok/s the sidebar shows, and we will replace the estimate with your number.</p>
      <code class="cmd">github.com/NON-OS/nonos-local-ai/issues</code>
    </div>
    <div class="box wide"><span class="legend">[ CONNECT YOUR APPS ]</span><span class="badge">YOUR MODELS, ANY APP</span>
      <p>Editors, scripts and chat apps can use Qwen and DeepSeek from this Mac. Give them this address as the server, any text as the key, and a model name. They speak the common chat format most AI apps use, so no plugin is needed. Nothing leaves this Mac, and web pages cannot reach it.</p>
      <code class="cmd">http://127.0.0.1:7777/v1</code>
      <p class="dim" style="font-size:14px">Models: ${Object.entries(state.models || {}).filter(([, m]) => m.installed).map(([k]) => esc(k)).join(", ") || "none installed yet"}. A name this Mac does not have gets the model that is loaded. While an agent task runs, its model stays put.</p>
      <code class="cmd">curl http://127.0.0.1:7777/v1/chat/completions -H 'content-type: application/json' -d '{"model":"qwen4u","messages":[{"role":"user","content":"hi"}]}'</code>
    </div>`;
}
