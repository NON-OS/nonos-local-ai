// NØNOS LOCAL dashboard entry point. Plain browser JavaScript modules: no framework, no CDN, no build step.
// Everything the page needs is served by server/nonos_local.py from 127.0.0.1.
// The panels register their own handlers when imported.
import "./theme.js";
import "./council.js";
import "./agent.js";
import { loadHistory, migrateOldChat, openChat, renderChat, startNewChat } from "./chat.js";
import { state } from "./dom.js";
import { loadModels, poll, torStatus } from "./status.js";
import { openTab } from "./tabs.js";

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
