// The agent panel: start a task, watch each tool call, approve, stop or undo.
import { api, clock } from "./api.js";
import { $, state } from "./dom.js";
import { esc, md } from "./markdown.js";
import { enterSends } from "./tabs.js";

export const ACT = {
  tree: (a) => ["MAP", a.path && a.path !== "." ? a.path : "project"],
  search: (a) => ["SEARCH", a.pattern],
  read_file: (a) => ["READ", `${short(a.path)}${a.start ? `  lines ${a.start}-${a.end || ""}` : ""}`],
  edit_file: (a) => ["EDIT", short(a.path)],
  write_file: (a) => ["CREATE", `${short(a.path)}  ${(a.content || "").split("\n").length} lines`],
  run: (a) => ["RUN", a.command],
  web_fetch: (a) => ["FETCH", a.url],
};
export function short(p) {
  const folder = $("#aFolder").value.trim().replace(/^~/, "");
  let s = String(p || "").replace(/^.*\/local-ai\/workspace\//, "");
  if (folder.length > 1) {
    const i = s.indexOf(folder);
    if (i >= 0) s = s.slice(i + folder.length).replace(/^\//, "");
  }
  return s || ".";
}
export function argsText(name, a) {
  if (name === "run") return a.command;
  if (name === "write_file") return `${a.path} (${(a.content || "").length} bytes)`;
  if (name === "edit_file") return `${a.path}\n--- old\n${a.old || ""}\n+++ new\n${a.new || ""}`;
  if (name === "read_file") return a.path;
  if (name === "web_fetch") return a.url;
  return JSON.stringify(a, null, 2);
}
export function summarize(name, text) {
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
export const nearBottom = (el) => el.scrollHeight - el.scrollTop - el.clientHeight < 80;
// The log follows the newest step until the user scrolls up, and follows again once they scroll back down.
// Deciding from the scroll position alone lost track whenever a card grew by a long output in one go.
let follow = true;
const setFollow = (v) => { follow = v; };
$("#agentLog").addEventListener("wheel", () => requestAnimationFrame(() => { follow = nearBottom($("#agentLog")); }), { passive: true });
$("#agentLog").addEventListener("keyup", () => { follow = nearBottom($("#agentLog")); });
$("#agentLog").addEventListener("pointerup", () => { follow = nearBottom($("#agentLog")); });
export const keepUp = () => { if (follow) { const log = $("#agentLog"); log.scrollTop = log.scrollHeight; } };
export function addCard(cls, html) {
  const log = $("#agentLog");
  const d = document.createElement("div");
  d.className = "card " + cls;
  d.innerHTML = html;
  log.appendChild(d);
  keepUp();
  return d;
}

$("#aFolder").value = localStorage.getItem("nl.folder") || "";
$("#agentLog").innerHTML = `<div class="idle-card"><h2>It works<br>while you watch.</h2>
  <p class="dim">Point it at a folder and say what you want done.</p>
  <ul><li>Locked to that folder by the macOS kernel</li><li>No internet at all unless you pick Tor</li>
  <li>Anything it reads from the web makes it ask you again</li><li>One click undoes every change</li></ul></div>`;
$("#aNet").value = localStorage.getItem("nl.net") || "off";

let lastTask = "", followId = "";
// Up arrow in an empty box brings back the last task, to rerun or tweak it
$("#agentIn").addEventListener("keydown", (e) => {
  if (e.key === "ArrowUp" && !e.target.value && lastTask) { e.preventDefault(); e.target.value = lastTask; }
});

// After a job, the next task continues in the same project and knows what was done, until "new project"
const followBar = document.createElement("div");
followBar.className = "followbar";
followBar.hidden = true;
$("#agentForm").prepend(followBar);
const home = (f) => String(f || "").replace(/^\/Users\/[^/]+/, "~");
function offerFollowUp(id, folder) {
  if (!folder || /\/local-ai\/workspace\/?$/.test(folder)) return;   // small talk: no project to continue
  followId = id;
  followBar.innerHTML = `<span>NEXT TASK CONTINUES IN <b>${esc(home(folder))}</b> AND KNOWS WHAT WAS DONE</span><button type="button" class="ghost">new project</button>`;
  followBar.hidden = false;
  $("button", followBar).onclick = () => { followId = ""; followBar.hidden = true; $("#agentIn").focus(); };
}

function taskCard(task, folder, net, isFollowUp) {
  $("#agentLog").innerHTML = ""; setFollow(true);
  $("#taint").hidden = true;
  return addCard("task", `<div class="lbl">${isFollowUp ? "FOLLOW-UP" : "TASK"} // <span class="where">${esc(home(folder) || "new folder")}</span>${net === "tor" ? " // INTERNET VIA TOR" : ""}</div><div>${esc(task)}</div>`);
}

const idlePlaceholder = $("#agentIn").placeholder;
$("#agentForm").onsubmit = async (e) => {
  e.preventDefault();
  const task = $("#agentIn").value.trim();
  if (!task) return;
  if (state.job) {                       // a job is running: the message goes to it, read at its next step
    const r = await api("/api/agent/say", { id: state.job, text: task });
    if (r.error) return void addCard("error", esc(r.error));
    $("#agentIn").value = "";
    return;
  }
  const folder = $("#aFolder").value.trim();
  const net = $("#aNet").value;
  localStorage.setItem("nl.folder", folder);
  localStorage.setItem("nl.net", net);
  const prior = followId;
  const card = taskCard(task, folder, net, prior);
  const brain = $("#aDeep").checked ? "qwen38fn" : "";
  const r = await api("/api/agent/start", { task, model: $("#aModel").value, auto: $("#aAuto").checked, folder, net, follow: prior, brain });
  if (r.error) return void addCard("error", esc(r.error));
  lastTask = task;                       // the task now sits in the log; the box is free for the next one
  $("#agentIn").value = "";
  followBar.hidden = true;
  if (r.folder) $(".where", card).textContent = home(r.folder);
  watch(r.id, performance.now(), r.folder);
};

// Reloading the page does not lose a running job: it is shown again from its first event and followed live
api("/api/agent/current").then((c) => {
  if (!c || c.missing) return;
  if (c.running && !state.job) {
    const j = c.running;
    taskCard(j.task, j.folder, j.net, false);
    watch(j.id, performance.now() - (Date.now() / 1000 - j.started) * 1000, j.folder);
  } else if (c.last) {
    const j = c.last;                     // reload must not lose the log: replay the finished job, then offer follow-up
    taskCard(j.task, j.folder, j.net, false);
    watch(j.id, performance.now() - (j.ended - j.started) * 1000, j.folder, false);
  }
});

function watch(id, t0, folder, live = true) {
  state.lastJob = id;
  if (live) {
    state.job = id;
    $("#agentGo").textContent = "SEND";
    $("#agentIn").placeholder = "Tell the running agent something: it reads it at its next step";
    $("#agentKill").hidden = false;
  }
  $("#agentUndo").hidden = true;
  let card = null, thought = null, step = 0, action = "starting", tStep = t0, lastName = "", edits = 0, runs = 0, planCard = null;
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
        keepUp();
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
        keepUp();
        break;
      }
      case "final":
        if (card && thought && !$("details", card)) card.remove();
        addCard("final", `<div class="lbl">DONE // ${clock((performance.now() - t0) / 1000)} // ${step} STEPS</div>${md(x.text)}`);
        break;
      case "plan": {
        const items = (x.steps || []).map((t) => {
          const done = /^\s*\[x\]/i.test(t);
          return `<div class="plan-item ${done ? "done" : ""}">${done ? "\u2713" : "\u25a1"} ${esc(t.replace(/^\s*\[[ x]\]\s*/i, ""))}</div>`;
        }).join("");
        const html = `<div class="lbl">PLAN</div>${items}`;
        if (planCard && planCard.isConnected) planCard.innerHTML = html;
        else planCard = addCard("plan", html);
        card = thought = null;
        break;
      }
      case "note":
        if (x.text) addCard("note", `<div class="lbl">NOTE</div>${esc(x.text)}`);
        card = thought = null;
        break;
      case "escalate":
        addCard("escalate", `<div class="lbl">THINKING HARDER</div>loading the 180B for this ${x.phase === "review" ? "review" : "hard step"}, then back to the fast model`);
        action = "thinking harder (180B)";
        card = thought = null;
        break;
      case "extended":
        addCard("changes", `<div class="lbl">STILL GOING</div>more work to do, carrying on autonomously`);
        break;
      case "ask_continue": {
        const c = addCard("ask", `<div class="lbl">${x.steps} STEPS DONE</div>Not finished yet. Keep going?<div class="row"><button type="button" class="go">KEEP GOING</button><button type="button" class="ghost">STOP HERE</button></div>`);
        const ans = (ok) => { api("/api/agent/approve", { id: x.id, ok }); c.querySelector(".row").innerHTML = ok ? "carrying on" : "stopped"; };
        c.querySelector(".go").onclick = () => ans(true);
        c.querySelector(".ghost").onclick = () => ans(false);
        break;
      }
      case "said":
        addCard("task", `<div class="lbl">YOU, WHILE IT WORKS</div><div>${esc(x.text)}</div>`);
        break;
      case "review":
        addCard("changes", `<div class="lbl">SELF-REVIEW</div>rereading everything it wrote against a senior engineer's checklist, then fixing and testing again`);
        action = "reviewing";
        break;
      case "cool":
        addCard("changes", `<div class="lbl">COOLING</div>the Mac is hot: resting ${x.seconds} s before the next step`);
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
        $("#agentGo").textContent = "START";
        $("#agentIn").placeholder = idlePlaceholder;
        $("#agentKill").hidden = true;
        $("#agentUndo").hidden = edits + runs === 0;   // nothing changed, nothing to undo
        action = "finished";
        offerFollowUp(id, folder);
        paint(false);
        break;
    }
  };
}
$("#agentKill").onclick = () => state.job && api("/api/agent/stop", { id: state.job });
$("#agentUndo").onclick = async () => {
  if (!state.lastJob) return;
  const r = await api("/api/agent/undo", { id: state.lastJob });
  addCard(r.error ? "error" : "changes", esc(r.error || r.text));
};
enterSends($("#agentIn"), $("#agentForm"));
