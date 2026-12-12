// The council panel: one model drafts, another reviews, shown as a flow.
import { stream } from "./api.js";
import { $, $$, state } from "./dom.js";
import { md } from "./markdown.js";
import { enterSends } from "./tabs.js";

export function flow(step) {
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
