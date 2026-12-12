// app.js — boot, hash router, global polling.
import { S, $, esc, api, askToken, closePop } from "./core.js";
import { renderSide, updateSide, pollGlobal, loadQuota } from "./shell.js";
import { openRun, closeRun } from "./room.js";
import { home, project, org, sources, performance, repository } from "./pages.js";
import "./commander.js";

function parse() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  switch (parts[0]) {
    case "p": return { name: "project", args: [parts[1]] };
    case "r": return { name: "run", args: [parts[1], parts[2] || "room"] };
    case "org": case "sources": case "performance": case "repository": return { name: parts[0], args: [] };
    default: return { name: "home", args: [] };
  }
}

let routing = 0;
async function route() {
  const r = parse();
  const n = ++routing;
  S.route = r;
  closePop();
  if (r.name !== "run") closeRun();
  updateSide();
  try {
    if (r.name === "run") await openRun(r.args[0], r.args[1]);
    else if (r.name === "project") await project(r.args[0]);
    else if (r.name === "org") await org();
    else if (r.name === "sources") await sources();
    else if (r.name === "performance") await performance();
    else if (r.name === "repository") await repository();
    else await home();
    if (r.name !== "run") $("#view").scrollTop = 0;
  } catch (e) {
    if (e.status === 401 || n !== routing) return;
    $("#view").innerHTML = `<div class="page"><h1>出错了</h1><div class="empty">${esc(e.message || String(e))}</div></div>`;
  }
  if (n === routing) updateSide();
}

async function boot() {
  renderSide();
  if (!S.token) { askToken(); return; }
  try {
    S.meta = await api("/api/meta");
  } catch (e) {
    if (e.status === 401) return;
    S.meta = null; // an older backend without /api/meta: the UI falls back to built-in stage and channel lists
  }
  await pollGlobal().catch(() => {});
  window.addEventListener("hashchange", route);
  await route();
  setInterval(() => pollGlobal().catch(() => {}), 8000);
  loadQuota().catch(() => {});
  setInterval(() => loadQuota().catch(() => {}), 60000);
}

boot();
