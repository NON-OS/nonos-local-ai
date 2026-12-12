// Theme switcher and the inlined logo artwork, so its colours follow the theme.
import { $$ } from "./dom.js";

export function setTheme(name) {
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
