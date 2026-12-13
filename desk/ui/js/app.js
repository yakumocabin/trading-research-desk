// app.js — boot, hash router, global polling.
import { S, $, esc, api, askToken, closePop, t, LANG } from "./core.js";
import { renderSide, updateSide, pollGlobal, loadQuota } from "./shell.js";
import { openRun, closeRun } from "./room.js";
import { home, project, org, sources, performance, repository, start, loadSetup } from "./pages.js";
import "./commander.js";

function parse() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  switch (parts[0]) {
    case "p": return { name: "project", args: [parts[1]] };
    case "r": return { name: "run", args: [parts[1], parts[2] || "room"] };
    case "org": case "sources": case "performance": case "repository": case "start": return { name: parts[0], args: [] };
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
    else if (r.name === "start") await start();
    else await home();
    if (r.name !== "run") $("#view").scrollTop = 0;
  } catch (e) {
    if (e.status === 401 || n !== routing) return;
    $("#view").innerHTML = `<div class="page"><h1>${t("出错了")}</h1><div class="empty">${esc(e.message || String(e))}</div></div>`;
  }
  if (n === routing) updateSide();
}

// A link from start.bat (#connect=<one-time code>) trades its code for the token, so nobody pastes it. The code leaves
// the address bar at once; an empty answer means connected.
async function connectFromLink() {
  const m = location.hash.match(/^#connect=([\w-]{8,200})$/);
  if (!m) return "";
  history.replaceState(null, "", location.pathname + location.search + "#/");
  let r = null;
  try {
    r = await fetch("/api/connect", { method: "POST", headers: { "Content-Type": "application/json", "X-Desk-Lang": LANG }, body: JSON.stringify({ code: m[1] }) });
  } catch { return t("连不上研究台服务，请确认它在运行。"); }
  if (!r.ok) {
    try { return (await r.json()).detail || t("连接链接已经失效。"); } catch { return t("连接链接已经失效。"); }
  }
  const { token } = await r.json();
  S.token = token;
  localStorage.setItem("rd_token", token);
  S.fromLink = true;
  return "";
}

async function boot() {
  renderSide();
  const why = await connectFromLink();
  if (!S.token) { askToken(why); return; }
  try {
    S.meta = await api("/api/meta");
  } catch (e) {
    if (e.status === 401) return;
    S.meta = null; // an older backend without /api/meta: the UI falls back to built-in stage and channel lists
  }
  await pollGlobal().catch(() => {});
  // A desk with no position set yet opens on 开始使用 instead of an empty overview.
  const setup = await loadSetup();
  if (setup && !setup.positions.set && parse().name === "home") history.replaceState(null, "", location.pathname + location.search + "#/start");
  window.addEventListener("hashchange", route);
  await route();
  setInterval(() => pollGlobal().catch(() => {}), 8000);
  loadQuota().catch(() => {});
  setInterval(() => { loadQuota().catch(() => {}); loadSetup(); }, 60000);
}

boot();
