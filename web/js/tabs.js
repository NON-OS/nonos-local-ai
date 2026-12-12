// Tab switching and keyboard shortcuts.
import { $$ } from "./dom.js";
import { loadSetup } from "./setup.js";

export function openTab(name) {
  $$("[data-tab]").forEach((x) => x.classList.toggle("on", x.dataset.tab === name));
  $$(".tab").forEach((t) => t.classList.toggle("on", t.id === "tab-" + name));
  if (name === "setup") loadSetup();
}
$$("[data-tab]").forEach((b) => (b.onclick = () => openTab(b.dataset.tab)));
export function enterSends(ta, form) {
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
