// shell.js — sidebar (brand, quota, 研究部, working now, coverage, commander dock) and the top bar.
import { S, $, esc, I, orb, ACT, api, tryApi, post, toast, confirmBox, hm, dt, VEND, ratingCls } from "./core.js";

export function renderSide() {
  $("#side").innerHTML = `
  <div class="side-scroll">
    <div class="brand"><span class="logo"></span><span class="name">Research Desk</span><span class="sub">投研</span>
      <button class="collapse" data-act="side-collapse" title="收起侧栏">${I.side}</button></div>
    <div class="hubline" id="hubline"><span class="dot"></span>连接中…</div>
    <div class="side-sec">
      <button class="sec-h ${S.quotaOpen ? "open" : ""}" data-act="quota-toggle" id="quotaH"><span>额度</span>${I.chevR}</button>
      <div id="quota" class="${S.quotaOpen ? "" : "hidden"}"></div>
    </div>
    <div class="side-sec">
      <div class="sec-t">研究部</div>
      <a class="nav" data-nav="home" href="#/">${I.home}<span>总览</span></a>
      <a class="nav" data-nav="org" href="#/org">${I.org}<span>组织</span></a>
      <a class="nav" data-nav="sources" href="#/sources">${I.plug}<span>模型来源</span></a>
      <a class="nav" data-nav="performance" href="#/performance">${I.check}<span>绩效</span></a>
      <a class="nav" data-nav="repository" href="#/repository">${I.doc}<span>资料库</span></a>
      <a class="nav" data-nav="start" href="#/start">${I.play}<span>开始使用</span><span class="need-dot" id="setupDot" hidden></span></a>
    </div>
    <div class="side-sec"><div class="sec-t">正在工作</div><div class="working" id="workingList"></div></div>
    <div class="side-sec"><div class="sec-t">覆盖<button data-act="new-research" title="新研究">+</button></div><div id="projList"></div></div>
  </div>
  <div class="side-foot">
    <div class="me"><span class="av">你</span><span>你 · 投委会主席</span></div>
    <button class="cmdr-dock" data-act="commander" id="cmdrDock">${orb("sun", 44)}
      <div style="min-width:0"><div class="t">总助理 <span id="needBadge"></span></div><div class="s" id="needSub">照看所有覆盖和你的一天</div></div>
    </button>
  </div>`;
  updateSide();
}

export function updateSide() {
  // hub line
  const h = S.hub;
  const hl = $("#hubline");
  if (hl) {
    if (!h) hl.innerHTML = `<span class="dot bad"></span>服务未连接`;
    else {
      const ok = (h.vendors || []).filter((v) => v.available).length;
      hl.innerHTML = `<span class="dot ok"></span>服务在线 · ${ok}/${(h.vendors || []).length} 家模型可用`;
      hl.title = (h.vendors || []).map((v) => `${v.name}：${v.available ? "可用" : "不可用"}`).join("\n");
    }
  }
  // working now
  const wl = $("#workingList");
  if (wl) {
    const items = S.working || [];
    wl.innerHTML = items.length
      ? items.slice(0, 6).map((w) => `<a class="w" href="#/r/${esc(w.run)}">${orb(w.vendor, 16, "thinking")}<span class="t">${esc(w.name)}</span><span class="p">${esc(w.project_name || "")}</span></a>`).join("")
        + (items.length > 6 ? `<div class="idle">还有 ${items.length - 6} 位</div>` : "")
      : `<div class="idle">大家都空闲</div>`;
  }
  // projects
  const pl = $("#projList");
  if (pl) {
    const cur = S.route.name === "project" ? S.route.args[0] : (S.route.name === "run" ? S.currentProject : null);
    pl.innerHTML = (S.projects || []).map((p) => `
      <a class="proj ${p.id === cur ? "on" : ""}" href="#/p/${esc(p.id)}" title="${esc(p.symbol || "")}">
        <span class="nm">${esc(p.name || p.symbol || p.id)}</span>
        ${p.working ? `<span class="dot ok pulse"></span>` : ""}
        ${p.needs_you ? `<span class="need" title="${p.needs_you} 件需要你"></span>` : ""}
        ${p.status === "paused" ? `<span class="tag">暂停</span>` : p.kind === "沙盒" ? `<span class="tag">沙盒</span>` : (p.latest && p.latest.rating ? `<span class="rt">${esc(p.latest.rating)}</span>` : "")}
      </a>`).join("") || `<div class="proj empty">还没有覆盖项目，点 + 开始第一项研究</div>`;
  }
  // nav state; a dot on 开始使用 while the desk still needs something (pages.js loadSetup)
  document.querySelectorAll(".nav").forEach((a) => a.classList.toggle("on", a.dataset.nav === S.route.name));
  const sd = $("#setupDot");
  if (sd) { sd.hidden = !(S.setup && !S.setup.ready); sd.title = "还有准备工作没完成"; }
  // commander badge
  const n = (S.inbox && S.inbox.count) || 0;
  const nb = $("#needBadge");
  if (nb) nb.innerHTML = n ? `<span class="badge">${n}</span>` : "";
  const ns = $("#needSub");
  if (ns) ns.textContent = n ? `${n} 件需要你 · 点开处理` : "照看所有覆盖和你的一天";
  renderQuota();
}

// Claude sends a percentage only near its limit; otherwise it says whether you are under it.
const QSTATUS = { allowed: "未到上限", allowed_warning: "接近上限", rejected: "已到上限" };

function quotaRow(k, w) {
  if (w === null || w === undefined) return `<div class="qr"><span class="k">${k}</span><span>未提供</span></div>`;
  const left = w.left === null || w.left === undefined ? QSTATUS[w.status] || "—" : `${Math.round(w.left * 100)}% 剩余`;
  const rs = w.resets_at ? ` · ${dt(w.resets_at)} 重置` : "";
  const bar = w.left === null || w.left === undefined ? "" : `<div class="qbar"><i style="width:${Math.max(2, Math.round(w.left * 100))}%"></i></div>`;
  return `<div class="qr"><span class="k">${k}</span><span>${left}${rs}${bar}</span></div>`;
}

export function renderQuota() {
  const el = $("#quota");
  if (!el || !S.quotaOpen) return;
  const q = S.quota;
  if (!q) { el.innerHTML = `<div class="quota-card"><div class="qs">读取中…</div></div>`; return; }
  if (!q.vendors || !q.vendors.length) { el.innerHTML = `<div class="quota-card"><div class="qs">没有可显示的额度</div></div>`; return; }
  // Whether a vendor is connected comes from the hub, polled every 8 s and right after 重新检测, so this panel never
  // lags behind the source list; the numbers themselves refresh every minute and after 重新检测.
  const on = Object.fromEntries(((S.hub && S.hub.vendors) || []).map((v) => [v.id, v.available]));
  el.innerHTML = `<div class="quota-card">${q.vendors.map((v) => {
    const state = on[v.vendor]; // true, false, or undefined while the hub is unknown
    const head = `<div class="qn">${orb(v.vendor, 14, state === false ? "off" : "")}${esc(v.name || VEND[v.vendor] || v.vendor)}${
      state === undefined ? "" : `<span class="qst ${state ? "ok" : ""}">${state ? "可用" : "未接上"}</span>`}</div>`;
    if (state === false) return `<div class="qv off">${head}</div>`;
    const none = !v.five_hour && !v.week;
    if (none && v.source === "厂商未提供") return `<div class="qv">${head}<div class="qs">厂商不提供额度信息</div></div>`;
    const src = `<div class="qs">${esc(v.source || "")}${v.updated ? ` · ${dt(v.updated)} 更新` : ""}</div>`;
    // Claude reports its limits only alongside a reply, and the desk keeps them in memory.
    if (none && v.vendor === "claude") return `<div class="qv">${head}${src}<div class="qs">Claude 回复一次后显示</div></div>`;
    // Antigravity reports only the windows the account has (a weekly one, for some plans no five-hour one).
    const five = v.vendor === "gemini" && !v.five_hour ? "" : quotaRow("5 小时", v.five_hour);
    return `<div class="qv">${head}${src}${five}${quotaRow("本周", v.week)}</div>`;
  }).join("")}</div>`;
}

export async function loadQuota() {
  if (!S.quotaOpen) return;
  S.quota = await tryApi("/api/quota") || { vendors: [] };
  renderQuota();
}

ACT["quota-toggle"] = () => {
  S.quotaOpen = !S.quotaOpen;
  localStorage.setItem("rd_quota", S.quotaOpen ? "1" : "0");
  $("#quotaH").classList.toggle("open", S.quotaOpen);
  $("#quota").classList.toggle("hidden", !S.quotaOpen);
  loadQuota();
};
ACT["side-collapse"] = () => {
  $("#app").classList.toggle("side-collapsed");
  renderTopToggle();
};

function renderTopToggle() {
  const b = $("#sideOpenBtn");
  if (b) b.classList.toggle("hidden", !$("#app").classList.contains("side-collapsed"));
}

// ---------------------------------------------------------------------------------------- top bar
/**
 * crumbs: [{t, href?}], tabs: html for a segmented control, status: html (pill), extra: html (buttons).
 */
export function setTop({ crumbs = [], tabs = "", status = "", extra = "" } = {}) {
  const cr = crumbs.map((c, i) => {
    const last = i === crumbs.length - 1;
    const node = last ? `<span class="cur">${esc(c.t)}</span>` : (c.href ? `<a href="${c.href}">${esc(c.t)}</a>` : `<span class="c">${esc(c.t)}</span>`);
    return node + (last ? "" : `<span class="sep">/</span>`);
  }).join("");
  $("#top").innerHTML = `
    <button class="iconbtn hidden" id="sideOpenBtn" data-act="side-collapse" title="展开侧栏">${I.side}</button>
    <div class="crumb">${cr}</div>
    ${tabs ? `<div class="seg">${tabs}</div>` : ""}
    <div class="grow"></div>
    ${status}
    ${extra}
    <button class="iconbtn" data-act="open-window" title="在新窗口打开">${I.ext}</button>
    <button class="pill stopall" data-act="stop-all" title="停止所有正在进行的研究、对话和任务"><span class="sqi"></span>全部停止</button>`;
  renderTopToggle();
}

ACT["open-window"] = () => window.open(location.href, "_blank", "noopener");
ACT["stop-all"] = async () => {
  const ok = await confirmBox("全部停止？", "所有正在进行的研究、对话和任务都会停下，正在运行的模型进程会被结束。已经完成的工作不受影响，之后可以从断点继续。", "全部停止", true);
  if (!ok) return;
  const r = await tryApi("/api/stop-all", { method: "POST", body: {} });
  if (!r) return toast("后端还不支持全部停止", true);
  toast(r.stopped && r.stopped.length ? `已停止 ${r.stopped.length} 项` : "没有正在进行的工作");
  window.dispatchEvent(new Event("rd:refresh"));
};

// ---------------------------------------------------------------------------------------- polling of global state
export async function pollGlobal() {
  const [hub, working, inbox, projects] = await Promise.all([
    tryApi("/api/hub").catch(() => null),
    tryApi("/api/working").catch(() => null),
    tryApi("/api/inbox").catch(() => null),
    tryApi("/api/projects").catch(() => null),
  ]);
  S.hub = hub;
  S.working = (working && working.items) || [];
  S.inbox = inbox || { count: 0, items: [] };
  S.projects = (projects && projects.projects) || S.projects || [];
  updateSide();
  window.dispatchEvent(new Event("rd:global"));
}

export { ratingCls, hm };
