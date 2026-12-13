// pages.js — overview, coverage project, organisation, performance, repository, new-research dialog.
import {
  S, $, $$, esc, md, inl, plain, I, orb, ACT, api, tryApi, post, put, patch, del, toast, hm, dt, md_, pct, num, pos, vendorOf,
  dialog, closeDialog, confirmBox, ratingCls, ratingText, fairText, STATUS_ZH, VEND, webUrl, srcTitle,
  t, tv, LANG, SEP, moneyUnit, currencyOf,
} from "./core.js";
import { setTop, pollGlobal, loadQuota, updateSide } from "./shell.js";

// After anything that can change which sources work, refresh the sidebar's count and its quota panel together.
const syncSide = () => Promise.all([pollGlobal(), loadQuota().catch(() => {})]);

const view = () => $("#view");
const ratingPill = (r, en) => (r ? `<span class="rp ${ratingCls(r)}">${esc(ratingText(r, en))}</span>` : "");
// A value range in the stock's trading currency (A shares in CNY, .HK in HKD, the rest in USD).
const fairIn = (fv, symbol) => fairText(fv, moneyUnit(currencyOf(symbol)));

// ======================================================================================== overview
export async function home() {
  setTop({ crumbs: [{ t: t("研究部") }, { t: t("总览") }] });
  const [pr, inbox, setup] = await Promise.all([tryApi("/api/projects"), tryApi("/api/inbox").catch(() => null), loadSetup()]);
  const projects = (pr && pr.projects) || [];
  const items = (inbox && inbox.items) || [];
  view().innerHTML = `<div class="page">
    <h1>${t("总览")}</h1>
    <p class="lede">${t("每个覆盖项目是一只股票或一个主题；每做一次研究，就多一个版本。每个岗位由你在组织页选的模型担任：研究和写作，复核和挑战，执行端只写代码、跑计算。")}</p>
    ${setup && !setup.ready ? `<div class="banner amber" style="margin:16px 0 0">${I.alert}<div>${esc(setupTodo(setup))}</div><div class="acts"><a class="btn sm dark" href="#/start">${t("开始使用")}</a></div></div>` : ""}
    <div class="toolbar" style="margin-top:18px"><button class="btn dark" data-act="new-research">${I.plus}${t("新研究")}</button><div class="grow"></div></div>
    ${items.length ? `<div class="seclabel">${t("需要你")} · ${items.length}</div><div class="card inbox">${items.map(inboxItem).join("")}</div>` : ""}
    <div class="seclabel">${t("覆盖")} · ${projects.length}</div>
    ${projects.length ? `<div class="cards3">${projects.map(projectCard).join("")}</div>` : `<div class="empty">${t("还没有覆盖项目。点“新研究”，输入代码（如 600036.SS、0700.HK、AAPL）开始。")}</div>`}
  </div>`;
}

function projectCard(p) {
  const l = p.latest || {};
  return `<div class="card pcard" data-act="go" data-href="#/p/${esc(p.id)}">
    <div style="display:flex;align-items:flex-start;gap:10px"><div style="flex:1;min-width:0"><div class="pn">${esc(p.name || p.symbol)}</div>
      <div class="ps">${esc(p.symbol || "")} · ${esc(tv("kind", p.kind || ""))}${p.status === "paused" ? " · " + t("暂停") : ""} · ${t("{n} 个版本", { n: p.runs || 0 })}</div></div>
      ${l.rating ? `<span class="rating" style="font-size:20px">${esc(ratingText(l.rating, l.rating_en))}</span>` : ""}</div>
    ${l.one_liner ? `<div class="pl">${inl(l.one_liner)}</div>` : ""}
    <div class="pr">${l.fair_value ? `<span class="muted">${t("价值区间 {v}", { v: esc(fairIn(l.fair_value, p.symbol)) })}</span>` : ""}${l.price ? `<span class="muted">· ${t("研究时 {p}", { p: num(l.price) })}</span>` : ""}
      <span style="flex:1"></span>${p.working ? `<span class="pill" style="height:26px"><span class="dot ok pulse"></span>${t("工作中")}</span>` : ""}${p.needs_you ? `<span class="pill gold" style="height:26px">${t("{n} 件需要你", { n: p.needs_you })}</span>` : ""}
      ${l.status && !p.working ? `<span class="muted" style="font-size:13px">${esc(STATUS_ZH[l.status] || l.status)} · ${esc(md_(l.date || ""))}</span>` : ""}</div>
  </div>`;
}

export function inboxItem(it) {
  const IC = { gate: I.flag, blocked: I.alert, tasks: I.bolt, rework: I.alert, hold: I.flag, trigger: I.bolt, failed: I.alert, interrupted: I.clock };
  return `<div class="it"><span class="ic ${esc(it.kind)}">${IC[it.kind] || I.flag}</span><div class="bd">
    <div class="tt">${it.project_name ? `<b>${esc(it.project_name)}</b> · ` : ""}${inl(it.title || "")}</div>
    ${it.detail ? `<div class="dd">${inl(it.detail)}</div>` : ""}
    <div class="aa">${(it.actions || []).map((a, i) => `<button class="btn xs ${i === 0 ? "dark" : ""}" data-act="inbox-do" data-id="${esc(it.id)}" data-i="${i}">${esc(a.label)}</button>`).join("")}
      ${it.run ? `<a class="btn xs" href="#/r/${esc(it.run)}">${t("打开")}</a>` : ""}</div></div>
    <span class="muted" style="font-size:12.5px">${esc(dt(it.t))}</span></div>`;
}

ACT["inbox-do"] = async (el) => {
  const it = ((S.inbox && S.inbox.items) || []).find((x) => x.id === el.dataset.id);
  const a = it && (it.actions || [])[Number(el.dataset.i)];
  if (!a) return;
  if (a.url && a.url.startsWith("#")) { location.hash = a.url; return; }
  if (!a.url || !a.url.startsWith("/api/")) return;
  if (a.confirm && !(await confirmBox(a.label, esc(a.confirm), a.label))) return;
  await api(a.url, { method: a.method || "POST", body: a.body || {} });
  toast(t("{label}：已执行", { label: a.label }));
  await pollGlobal();
  window.dispatchEvent(new Event("rd:refresh"));
  if (S.route.name === "home") home();
};
ACT.go = (el) => { location.hash = el.dataset.href; };

// ======================================================================================== coverage project
export async function project(pid) {
  const p = await api(`/api/projects/${encodeURIComponent(pid)}`);
  setTop({
    crumbs: [{ t: t("覆盖"), href: "#/" }, { t: p.name || p.symbol }],
    status: p.sample || p.kind === "沙盒" ? `<span class="pill ghost">${p.kind === "沙盒" ? t("沙盒") : t("样例数据")}</span>` : "",
  });
  const runs = p.runs || [];
  const last = runs.find((r) => r.result && r.result.rating) || runs[0];
  const res = (last && last.result) || {};
  const plan = res.plan || {};
  const trig = p.triggers || [];
  const ov = p.holders || {};
  view().innerHTML = `<div class="page">
    <div style="display:flex;align-items:flex-end;gap:16px;flex-wrap:wrap">
      <div style="flex:1;min-width:300px"><h1 style="margin-bottom:2px">${esc(p.name || p.symbol)}</h1>
        <div class="muted">${esc(p.symbol || "")} · ${esc(tv("kind", p.kind || ""))} · ${p.status === "paused" ? t("已暂停") : t("覆盖中")} · ${t("{n} 个版本", { n: runs.length })}</div></div>
      <button class="btn" data-act="proj-pause" data-id="${esc(p.id)}" data-st="${esc(p.status)}">${p.status === "paused" ? t("恢复覆盖") : t("暂停覆盖")}</button>
      <button class="btn dark" data-act="new-research" data-project="${esc(p.id)}" data-symbol="${esc(p.symbol || "")}">${I.plus}${t("新一轮研究")}</button>
    </div>
    <div class="seclabel">${t("最新结论")}${last ? ` · ${t("{date} 版本", { date: esc(md_(last.created)) })}` : ""}</div>
    ${last ? `<div class="cards2">
      <div class="card">
        <div style="display:flex;align-items:baseline;gap:14px;flex-wrap:wrap">${res.rating ? `<span class="rating" style="font-size:34px">${esc(LANG === "en" && res.rating_en ? res.rating_en : res.rating)}<small>${esc(LANG === "en" ? (res.rating_en ? res.rating : "") : res.rating_en || "")}</small></span>` : `<span class="muted">${esc(STATUS_ZH[last.status] || last.status)}</span>`}
          <span class="muted">${t("价值区间 {v}", { v: esc(fairIn(res.fair_value, p.symbol)) })}</span>${last.price ? `<span class="muted">· ${t("研究时价格 {p}", { p: num(last.price) })}</span>` : ""}</div>
        ${res.one_liner ? `<div style="font-family:var(--serif);font-size:16px;line-height:1.75;margin-top:12px">${inl(res.one_liner)}</div>` : ""}
        <div style="display:flex;gap:8px;margin-top:14px"><a class="btn sm" href="#/r/${esc(last.id)}">${t("打开团队房间")}</a>${last.has_report ? `<a class="btn sm" href="#/r/${esc(last.id)}/report">${t("看报告")}</a>` : ""}</div>
      </div>
      <div class="card"><h3>${t("触发价")}</h3>
        ${trig.length ? `<table style="width:100%;font-size:14.5px;border-collapse:collapse">${trig.map((x) => `<tr style="border-top:1px solid var(--line-soft)">
          <td style="padding:8px 0">${esc(x.label)}</td><td class="num" style="text-align:right">${num(x.price)}</td>
          <td style="text-align:right;padding-left:14px">${x.hit ? `<span class="rp ${x.kind === "stop" ? "r-sell" : "r-buy"}">${t("已触发")}</span>` : `<span class="muted" style="font-size:13px">${t("未触发")}${x.last ? ` · ${t("最新 {p}", { p: num(x.last) })}` : ""}</span>`}</td></tr>`).join("")}</table>`
          : plan.entries || plan.stop ? `<div class="hint muted">${(plan.entries || []).map((e) => `${esc(e.label)} ${num(e.price)}`).join(t("；"))}${plan.stop ? `${t("；")}${t("止损 {p}", { p: num(plan.stop.price) })}` : ""}</div>` : `<div class="muted">${t("最新方案里没有价位。")}</div>`}
        ${plan.review && plan.review.when ? `<div class="muted" style="font-size:13px;margin-top:10px">${t("复核：")}${inl(plan.review.when)}</div>` : ""}
      </div></div>` : `<div class="empty">${t("这个项目还没有研究。")}</div>`}
    <div class="seclabel">${t("评级历史")}</div>
    <div class="card">${historyChart(p.history || [])}</div>
    <div class="seclabel">${t("版本")}</div>
    ${runs.length ? `<table class="tbl"><tr><th>${t("日期")}</th><th>${t("问题")}</th><th>${t("状态")}</th><th>${t("评级")}</th><th>${t("价值区间")}</th><th>${t("研究时价格")}</th></tr>
      ${runs.map((r) => `<tr class="clk" data-act="go" data-href="#/r/${esc(r.id)}"><td class="n">${esc(dt(r.created))}</td><td>${esc(r.question || "—")}</td>
        <td>${esc(STATUS_ZH[r.status] || r.status)}${r.stage && r.status !== "done" ? ` · ${esc(r.stage)}` : ""}</td><td>${ratingPill(r.result && r.result.rating, r.result && r.result.rating_en)}</td>
        <td class="n">${esc(fairText(r.result && r.result.fair_value))}</td><td class="n">${r.price ? num(r.price) : "—"}</td></tr>`).join("")}</table>` : `<div class="empty">${t("还没有版本。")}</div>`}
    <div class="seclabel">${t("本项目的岗位覆盖")}</div>
    <div class="card"><div class="muted" style="font-size:14px;margin-bottom:10px">${t("默认沿用组织里的担任者。这里可以只为这个项目换人，比如沙盒项目全部交给一个模型做测试。")}</div>
      ${Object.keys(ov).length ? Object.entries(ov).map(([role, prov]) => `<div style="display:flex;align-items:center;gap:10px;padding:6px 0;border-top:1px solid var(--line-soft)">
        <span style="width:140px">${esc(pos(role).name)}</span><span class="muted">${esc(prov)}</span><span style="flex:1"></span><button class="btn xs" data-act="ov-del" data-p="${esc(p.id)}" data-role="${esc(role)}">${t("恢复默认")}</button></div>`).join("") : `<div class="muted" style="font-size:14px">${t("没有覆盖。")}</div>`}
      <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap" id="ovAdd"><button class="btn sm" data-act="ov-add" data-p="${esc(p.id)}">${I.plus}${t("为某个岗位换人")}</button>
        <button class="btn sm" data-act="ov-all" data-p="${esc(p.id)}">${t("所有岗位交给同一个模型…")}</button></div></div>
  </div>`;
}

function historyChart(h) {
  if (!h.length) return `<div class="muted">${t("完成第一项研究后，这里会画出每个版本的价值区间和当时的价格。")}</div>`;
  const W = 1080, H = 210, L = 56, Rr = 20, T = 16, B = 34;
  const vals = h.flatMap((x) => [x.fair_low, x.fair_high, x.price]).filter((v) => typeof v === "number");
  if (!vals.length) return `<div class="muted">${t("历史版本里没有可画的数字。")}</div>`;
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi - lo) * 0.15 || hi * 0.1 || 1;
  lo -= pad; hi += pad;
  const y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const n = h.length;
  const x = (i) => (n === 1 ? (L + W - Rr) / 2 : L + (W - L - Rr) * (i / (n - 1)));
  const ticks = 4;
  let g = "";
  for (let k = 0; k <= ticks; k++) {
    const v = lo + (hi - lo) * (k / ticks);
    g += `<line x1="${L}" x2="${W - Rr}" y1="${y(v)}" y2="${y(v)}" stroke="#EEEAE3"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="#8A8479">${v.toFixed(1)}</text>`;
  }
  const bars = h.map((r, i) => {
    const cx = x(i);
    const band = typeof r.fair_low === "number" && typeof r.fair_high === "number"
      ? `<rect x="${cx - 14}" y="${y(r.fair_high)}" width="28" height="${Math.max(2, y(r.fair_low) - y(r.fair_high))}" rx="5" fill="#D7E4F3" stroke="#9DB7D6"/>` : "";
    const px = typeof r.price === "number" ? `<circle cx="${cx}" cy="${y(r.price)}" r="5" fill="#24211D"/><text x="${cx + 10}" y="${y(r.price) + 4}" font-size="11" fill="#24211D">${r.price.toFixed(2)}</text>` : "";
    return `${band}${px}<text x="${cx}" y="${H - 14}" text-anchor="middle" font-size="12" fill="#4A453E">${esc(md_(r.date))} ${esc(ratingText(r.rating, r.rating_en))}</text>`;
  }).join("");
  const line = h.filter((r) => typeof r.price === "number").map((r) => `${x(h.indexOf(r))},${y(r.price)}`).join(" ");
  return `<svg class="hist" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${g}${n > 1 && line ? `<polyline points="${line}" fill="none" stroke="#8A8479" stroke-dasharray="4 4"/>` : ""}${bars}</svg>
    <div class="muted" style="font-size:12.5px">${t("浅蓝竖条：价值区间；黑点：研究时价格。")}</div>`;
}

ACT["proj-pause"] = async (el) => {
  await patch(`/api/projects/${el.dataset.id}`, { status: el.dataset.st === "paused" ? "active" : "paused" });
  await pollGlobal();
  project(el.dataset.id);
};
ACT["ov-del"] = async (el) => {
  await patch(`/api/projects/${el.dataset.p}`, { holders: { [el.dataset.role]: null } });
  project(el.dataset.p);
};
async function providerOptions(selected = "") {
  const org = await api("/api/org");
  S.org = org;
  const byV = {};
  for (const p of org.providers || []) (byV[p.vendor] = byV[p.vendor] || []).push(p);
  return Object.entries(byV).map(([v, ps]) => `<optgroup label="${esc(VEND[v] || v)}">${ps.map((p) => `<option value="${esc(p.id)}" ${p.id === selected ? "selected" : ""}>${esc(p.label)}${p.available ? "" : t("（不可用）")}</option>`).join("")}</optgroup>`).join("");
}
ACT["ov-add"] = async (el) => {
  const opts = await providerOptions();
  const roles = Object.keys((S.meta && S.meta.positions) || {});
  dialog(`<h2>${t("为这个项目换人")}</h2><div class="sub">${t("只影响这个项目，组织里的默认不变。")}</div>
    <div class="form"><label>${t("岗位")}<select id="ovRole">${roles.map((r) => `<option value="${r}">${esc(pos(r).name)}</option>`).join("")}</select></label>
      <label>${t("担任者")}<select id="ovProv">${opts}</select></label></div>
    <div class="acts"><button class="btn" data-act="dlg-close">${t("取消")}</button><button class="btn dark" data-act="ov-save" data-p="${esc(el.dataset.p)}">${t("保存")}</button></div>`);
};
ACT["ov-save"] = async (el) => {
  await patch(`/api/projects/${el.dataset.p}`, { holders: { [$("#ovRole").value]: $("#ovProv").value } });
  closeDialog();
  project(el.dataset.p);
};
ACT["ov-all"] = async (el) => {
  const opts = await providerOptions();
  dialog(`<h2>${t("所有岗位交给同一个模型")}</h2><div class="sub">${t("适合沙盒测试。复核员和挑战者也会换成它，报告会注明“复核不独立”。")}</div>
    <div class="form"><label class="full">${t("担任者")}<select id="ovProv">${opts}</select></label></div>
    <div class="acts"><button class="btn" data-act="dlg-close">${t("取消")}</button><button class="btn dark" data-act="ov-all-save" data-p="${esc(el.dataset.p)}">${t("全部替换")}</button></div>`);
};
ACT["ov-all-save"] = async (el) => {
  const prov = $("#ovProv").value;
  const holders = {};
  Object.keys((S.meta && S.meta.positions) || {}).forEach((r) => { holders[r] = prov; });
  await patch(`/api/projects/${el.dataset.p}`, { holders });
  closeDialog();
  project(el.dataset.p);
};

// ======================================================================================== organisation
export async function org() {
  setTop({ crumbs: [{ t: t("研究部") }, { t: t("组织") }], extra: `<button class="btn sm" data-act="prov-refresh">${I.refresh}${t("重新检测")}</button>` });
  const o = await api("/api/org");
  S.org = o;
  const units = (S.meta && S.meta.units) || [];
  const byId = Object.fromEntries((o.positions || []).map((p) => [p.id, p]));
  const provs = o.providers || [];
  const set = (r) => byId[r] && byId[r].holder;
  const reviewerV = set("reviewer") ? byId.reviewer.vendor : "";
  const authorV = new Set(["equity", "bull", "bear", "portfolio_manager", "research_manager", "trader", "thesis"].filter(set).map((r) => byId[r].vendor));
  const indep = reviewerV && !authorV.has(reviewerV);
  const empty = (o.positions || []).filter((p) => !p.holder);
  const banner = !reviewerV
    ? `<div class="banner amber" style="margin:14px 0 0">${I.alert}<div>${t("复核员还没有安排模型。建议选一家和作者岗位不同的厂商，复核才独立。")}</div></div>`
    : `<div class="banner ${indep ? "gold" : "amber"}" style="margin:14px 0 0">${indep ? I.check : I.alert}<div>${indep ? t("复核独立：复核员（{v}）和作者岗位来自不同厂商。", { v: esc(VEND[reviewerV] || reviewerV) }) : t("复核不独立：复核员和部分作者岗位都用 {v}。报告会注明这一点。", { v: esc(VEND[reviewerV] || reviewerV) })}</div></div>`;
  view().innerHTML = `<div class="page">
    <h1>${t("组织")}</h1>
    <p class="lede">${t("每个岗位由你选一个模型担任，可以随时换人；备选只用同一家厂商，不会在背后换成别家。建议研究和写作用一家，复核员和挑战者用另一家，保证复核独立；执行端只写代码、跑计算，不做投资判断：Codex 担任时自己在沙盒里运行代码，换成别的模型时，它写的代码由研究台在同一个沙盒里运行。模型的登录、密钥和可用性在左侧“模型来源”页。")}</p>
    ${banner}
    ${empty.length ? `<div class="fillbar">${I.alert}<span>${t("{n} 个岗位还没有安排模型，研究要用到的岗位都安排好才能开始。", { n: empty.length })}</span><span class="grow"></span>
      <label>${t("把空着的岗位都设为")}<select id="fillProv"><option value="">${t("选一个模型…")}</option>${providerGroups(provs)}</select></label>
      <button class="btn sm dark" data-act="org-fill">${t("设置")}</button></div>` : ""}
    ${units.map((u) => `<div class="org-unit"><div class="seclabel" style="margin-top:0">${esc(u.name)}</div><div class="org-grid">${u.positions.map((id) => posCard(byId[id], provs)).join("")}</div></div>`).join("")}
  </div>`;
}

// Models grouped by vendor, as <optgroup>s for a <select>.
function providerGroups(provs, sel = "") {
  const byV = {};
  provs.forEach((x) => (byV[x.vendor] = byV[x.vendor] || []).push(x));
  return Object.entries(byV).map(([v, ps]) => `<optgroup label="${esc(VEND[v] || v)}">${ps.map((x) => `<option value="${esc(x.id)}" ${x.id === sel ? "selected" : ""}>${esc(x.label)}${x.available ? "" : t("（不可用）")}</option>`).join("")}</optgroup>`).join("");
}

ACT["org-fill"] = async () => {
  const v = $("#fillProv").value;
  if (!v) { toast(t("先选一个模型"), true); return; }
  const empty = (S.org.positions || []).filter((p) => !p.holder);
  const label = ((S.org.providers || []).find((x) => x.id === v) || {}).label || v;
  try {
    for (const p of empty) await put(`/api/org/${p.id}`, { holder: v, backups: [] });
    toast(t("{n} 个岗位改由 {label} 担任", { n: empty.length, label }));
  } catch (err) { toast(err.message, true); }
  org();
  loadSetup();
};

// ======================================================================================== model sources
export async function sources() {
  setTop({ crumbs: [{ t: t("研究部") }, { t: t("模型来源") }], extra: `<button class="btn sm" data-act="prov-refresh">${I.refresh}${t("重新检测")}</button>` });
  const o = await api("/api/org");
  S.org = o;
  const provs = o.providers || [];
  const byV = {};
  provs.forEach((p) => (byV[p.vendor] = byV[p.vendor] || []).push(p));
  view().innerHTML = `<div class="page">
    <h1>${t("模型来源")}</h1>
    <p class="lede">${t("研究台能用的模型，按厂商分组。Claude Code、Codex 和 Antigravity 用研究台专用的登录：点「登录」，在浏览器里用你的账户授权，登录由它们自己保存在研究台的文件夹里，和你自己电脑上的 Claude Code、Codex、Antigravity 互不影响。API 来源用 API 密钥，只保存在这台电脑上。哪个岗位由哪个模型担任、思考强度多高，在“组织”页设置。")}</p>
    <div class="seclabel">${t("{ok}/{n} 可用", { ok: provs.filter((p) => p.available).length, n: provs.length })}</div>
    ${Object.entries(byV).map(([v, ps]) => `<div style="margin-bottom:14px"><div class="muted" style="font-size:13px;margin:0 0 6px 2px">${esc(VEND[v] || v)}</div>
      ${accounts(ps)}<div class="prov">${ps.map(provCard).join("")}</div></div>`).join("")}
  </div>`;
  provs.forEach((p) => { if (p.login && p.login.signin && p.login.signin.running) watchSignin(p.id); });
}
// The page you are on after a key or source action: the sources page, or the org page's refresh button.
const rerender = () => (S.route.name === "sources" ? sources() : org());

// A card under a login bar needs no tag: the bar above says how it signs in. An API source is billed per call.
const provCard = (p) => `
  <div class="pv">${orb(p.vendor, 26, p.available ? "" : "off")}<div class="pvb">
    <div class="l">${esc(p.label)}${p.login ? "" : `<span class="ag">${p.agent ? t("智能体 CLI") : t("API · 按调用计费")}</span>`}${p.web ? `<span class="ag">${t("联网")}</span>` : ""}<span class="dot ${p.available ? "ok" : "bad"}" title="${p.available ? t("可用") : t("不可用")}"></span>${p.login ? agentTest(p) : ""}</div>
    <div class="s"><span class="mono">${esc(p.id)}</span> · ${esc(p.model || t("CLI 默认模型"))} · ${esc(provStatus(p))}</div>
    ${p.sandbox ? `<div class="sbx ${p.sandbox.ok ? "ok" : "bad"}" title="${p.sandbox.kind === "engineer" ? t("执行端的计算任务在这个沙盒里运行") : t("这个来源的命令在只读沙盒里运行")}">${p.sandbox.ok ? I.check : I.alert}<span>${esc(p.sandbox.detail)}</span></div>` : ""}
    ${p.key ? keyRow(p) : p.login ? agentRow(p) : !p.available && p.how_to_enable ? `<div class="how">${esc(p.how_to_enable)}</div>` : ""}</div></div>`;

// ---- The desk's own logins for Claude Code, Codex and Antigravity (desk/agents.py). Each CLI keeps its login in a
// folder of the desk's; the server only opens the CLI's login window, asks whether it is signed in and as whom, and runs
// its logout.
const sameLogin = (p) => ((S.org && S.org.providers) || []).filter((x) => x.kind === p.kind);
const WATCH = {}; // CLI kind -> polling timer while its sign-in window is open

// One bar per CLI, above its vendor's cards: every card of that CLI uses the same login.
function accounts(ps) {
  const seen = new Set();
  return ps.filter((p) => p.login && !seen.has(p.kind) && seen.add(p.kind)).map(accountBar).join("");
}

function accountBar(p) {
  const L = p.login, id = esc(p.id), cli = esc(L.cli), run = !!(L.signin && L.signin.running);
  const legacy = L.legacy, tail = legacy && legacy.tail ? ` · ${t("结尾")} <span class="mono">${esc(legacy.tail)}</span>` : "";
  const ok = L.signed_in || L.using === "legacy";
  const names = sameLogin(p).map((x) => esc(x.label)).join(SEP);
  let state = "", btns = "";
  if (!L.found) {
    state = `<span class="muted">${t("没有找到 {cli}", { cli })}</span>`;
  } else if (L.signed_in) {
    const who = [L.plan || L.method, L.email].filter(Boolean).map(esc).join(" · ");
    state = `<b class="okt">${t("已登录")}</b>${who ? ` · ${who}` : ""}`;
    btns = `<button class="btn xs" data-act="login" data-p="${id}" title="${t("在浏览器里换一个账户登录研究台")}">${t("切换账号")}</button>
      <button class="btn xs" data-act="logout" data-p="${id}">${t("退出登录")}</button>`;
  } else {
    state = L.using === "legacy" ? t("正在用旧的登录令牌（claude setup-token）") + tail : `<span class="muted">${t("研究台还没有登录")}</span>`;
    btns = `<button class="btn xs dark" data-act="login" data-p="${id}">${t("登录")}</button>`;
  }
  const cmd = L.command ? `<div class="cmd"><code>${esc(L.command)}</code><button class="btn xs" data-act="copy-login-cmd" data-p="${id}">${t("复制")}</button></div>` : "";
  const alt = !L.found || L.signed_in || !cmd ? ""
    : run ? `<div class="alt">${t("登录窗口没有出现？也可以在自己的 PowerShell 里运行这条命令，登录同样只保存在研究台的文件夹里；完成后点右上角「重新检测」。")}${cmd}</div>`
    : `<details class="alt"><summary>${t("也可以在自己的 PowerShell 里登录")}</summary>${t("运行这条命令，登录同样只保存在研究台的文件夹里；完成后点右上角「重新检测」。")}${cmd}</details>`;
  const saved = legacy && legacy.source === "saved";
  const delBtn = saved ? `<button class="btn xs" data-act="legacy-del" data-p="${id}">${t("删除旧令牌")}</button>` : "";
  const note = !legacy ? ""
    : L.signed_in ? `<div class="key note"><span>${saved ? t("还保存着旧的登录令牌{tail}，研究台已经不用它了。", { tail }) : t("环境变量 {env} 里还有旧令牌，研究台已经不用它了。", { env: '<span class="mono">CLAUDE_CODE_OAUTH_TOKEN</span>' })}</span><span class="grow"></span>${delBtn}</div>`
    : `<div class="key note"><span>${t("点「登录」改用研究台专用登录，旧令牌就不再使用，可以删掉。")}</span><span class="grow"></span>${delBtn}</div>`;
  const failed = L.signin && L.signin.ok === false && !L.signed_in;
  return `<div class="prov acct"><div class="pv">${orb(p.vendor, 26, ok ? "" : "off")}<div class="pvb">
    <div class="l">${t("{cli} 登录", { cli })}<span class="ag">${t("研究台专用")}</span><span class="dot ${ok ? "ok" : "bad"}" title="${ok ? t("已登录") : t("未登录")}"></span></div>
    <div class="s">${t("用你的 {account} 账户，{names} 都用这个登录。它只保存在研究台自己的文件夹里，你自己电脑上的 {cli} 不受影响。", { account: esc(L.account), names, cli })}</div>
    <div class="key"><span>${state}</span><span class="grow"></span>${run ? "" : btns}</div>
    ${run ? `<div class="kt wait">${esc(L.signin.message)}</div>` : failed ? `<div class="kt bad">${esc(L.signin.message)}</div>` : ""}
    ${L.error ? `<div class="kt bad">${esc(L.error)}</div>` : ""}
    ${alt}${note}
    ${!L.found ? `<div class="how">${esc(p.how_to_enable)}</div>` : ""}</div></div></div>`;
}

// On the title line of each card of a CLI, once the desk is signed in: a test of that model with the desk's login.
function agentTest(p) {
  const L = p.login;
  if (!L.signed_in && L.using !== "legacy") return "";
  const how = L.using === "legacy" ? t("（用旧的登录令牌）") : "";
  return `<span class="grow"></span><button class="btn xs" data-act="key-test" data-p="${esc(p.id)}" title="${t("让模型回复一个词，用掉极少的额度")}${how}">${t("测试")}</button>`;
}

// Under it: the last test, or why this model cannot run although the desk is signed in.
function agentRow(p) {
  const L = p.login, kt = KEYTEST[p.id];
  if (!L.signed_in && L.using !== "legacy") return "";
  return kt ? `<div class="kt ${kt.ok ? "ok" : "bad"}">${esc(kt.message)} · ${hm(kt.at)}</div>`
    : !p.available ? `<div class="kt bad">${esc(p.status)}</div>` : "";
}

// While a sign-in window is open, ask every 2 seconds how it is going (for up to 15 minutes; opening the page again
// carries on). When it closes, the page shows the new login.
function watchSignin(id) {
  const p = provById(id);
  if (!p || WATCH[p.kind]) return;
  const kind = p.kind, until = Date.now() + 15 * 60e3;
  const tick = async () => {
    let L;
    try { L = (await api(`/api/providers/${encodeURIComponent(id)}/login`)).provider.login; } catch { delete WATCH[kind]; return; }
    if (L.signin && L.signin.running) {
      if (Date.now() < until) WATCH[kind] = setTimeout(tick, 2000); else delete WATCH[kind];
      return;
    }
    delete WATCH[kind];
    if (L.signin) toast(L.signed_in ? t("研究台已登录 {cli}", { cli: L.cli }) + (L.email ? t("（{email}）", { email: L.email }) : "") : L.signin.message, !L.signed_in);
    sameLogin(p).forEach((x) => delete KEYTEST[x.id]);
    await syncSide();
    if (S.route.name === "sources") sources();
  };
  WATCH[kind] = setTimeout(tick, 2000);
}

ACT["login"] = async (el) => {
  const p = provById(el.dataset.p);
  if (!p || !p.login) return;
  el.disabled = true;
  try {
    await post(`/api/providers/${encodeURIComponent(p.id)}/login`);
  } catch (e) {
    el.disabled = false;
    if (e.status !== 401) toast(e.message, true);
    return;
  }
  toast(t("已打开 {cli} 的登录窗口：在浏览器里登录并授权", { cli: p.login.cli }));
  rerender();
};

ACT["logout"] = async (el) => {
  const p = provById(el.dataset.p);
  if (!p || !p.login) return;
  const L = p.login, group = sameLogin(p), names = group.map((x) => esc(x.label)).join(SEP);
  const busy = (S.working || []).filter((w) => group.some((x) => x.model === w.model && x.vendor === w.vendor)).length;
  const warn = busy ? t("{b}，退出后它们接下来的调用会失败。", { b: `<b>${t("有 {n} 项工作正在用它", { n: busy })}</b>` }) : "";
  const after = L.legacy ? t("退出后研究台会改用保存的旧令牌；不想再用它，就接着点「删除旧令牌」。") : t("退出后 {names} 不可用，直到重新登录。", { names });
  const ok = await confirmBox(t("退出研究台的 {cli} 登录？", { cli: L.cli }), `${warn}${after}${t("你自己电脑上的 {cli} 不受影响。", { cli: esc(L.cli) })}`, t("退出登录"), true);
  if (!ok) return;
  el.disabled = true;
  let r;
  try {
    r = await post(`/api/providers/${encodeURIComponent(p.id)}/logout`);
  } catch (e) {
    el.disabled = false;
    if (e.status !== 401) toast(e.message, true);
    return;
  }
  group.forEach((x) => delete KEYTEST[x.id]);
  toast(r.message, !r.ok);
  await syncSide();
  rerender();
};

ACT["legacy-del"] = async (el) => {
  const p = provById(el.dataset.p);
  if (!p || !p.login || !p.login.legacy) return;
  const L = p.login, group = sameLogin(p), names = group.map((x) => esc(x.label)).join(SEP);
  const text = L.signed_in ? t("研究台已经用自己的 {cli} 登录，旧令牌不再使用。删除后不能恢复。", { cli: esc(L.cli) })
    : t("删除后 {names} 不可用，直到研究台登录 {cli}。删除后不能恢复。", { names, cli: esc(L.cli) });
  if (!(await confirmBox(t("删除旧的登录令牌？"), text, t("删除"), true))) return;
  await del(`/api/providers/${encodeURIComponent(p.id)}/key`);
  group.forEach((x) => delete KEYTEST[x.id]);
  toast(t("已删除旧的登录令牌"));
  await syncSide();
  rerender();
};

ACT["copy-login-cmd"] = async (el) => {
  const p = provById(el.dataset.p);
  try { await navigator.clipboard.writeText(p.login.command); toast(t("命令已复制，粘贴到 PowerShell 里运行")); }
  catch { toast(t("复制失败，请手动选中命令复制"), true); }
};

// ---- API keys. The server never sends a key back: only whether one is set, where it comes from and its last 4 characters.
const KEYTEST = {}; // last test per source, shown under its card: { ok, message, at }
const provById = (id) => ((S.org && S.org.providers) || []).find((x) => x.id === id);
// Sources that read the same environment variable share one key (DeepSeek Flash and Pro, for example).
const keyPeers = (p) => ((S.org && S.org.providers) || []).filter((x) => x.id !== p.id && x.key && x.key.env === p.key.env);

function keyRow(p) {
  const k = p.key, kt = KEYTEST[p.id], id = esc(p.id);
  const where = k.source === "saved" ? t("密钥已保存") : t("密钥来自环境变量 {env}", { env: `<span class="mono">${esc(k.env)}</span>` });
  const row = k.set
    ? `<span>${where}${k.tail ? ` · ${t("结尾")} <span class="mono">${esc(k.tail)}</span>` : ""}</span><span class="grow"></span>
       <button class="btn xs" data-act="key-test" data-p="${id}">${t("测试")}</button>
       <button class="btn xs" data-act="key-set" data-p="${id}">${t("更换")}</button>
       ${k.source === "saved" ? `<button class="btn xs" data-act="key-del" data-p="${id}">${t("删除")}</button>` : ""}`
    : `<button class="btn xs dark" data-act="key-set" data-p="${id}">${t("填写密钥")}</button><span class="muted">${t("或设置环境变量 {env}", { env: `<span class="mono">${esc(k.env)}</span>` })}</span>`;
  // The server remembers a failed test (bad key, retired model) across reloads; this page remembers the latest result.
  const last = kt ? `<div class="kt ${kt.ok ? "ok" : "bad"}">${esc(kt.message)} · ${hm(kt.at)}</div>`
    : !p.available && k.set ? `<div class="kt bad">${esc(p.status)}</div>` : "";
  return `<div class="key">${row}</div>
    ${k.error ? `<div class="kt bad">${esc(k.error)}</div>` : ""}
    ${last}`;
}

async function keyTest(id) {
  try {
    const r = await post(`/api/providers/${encodeURIComponent(id)}/test`);
    KEYTEST[id] = { ok: !!r.ok, message: r.message || (r.ok ? t("测试通过") : t("测试没有通过")), at: new Date().toISOString() };
  } catch (e) {
    if (e.status === 401) throw e;
    KEYTEST[id] = { ok: false, message: e.message, at: new Date().toISOString() };
  }
}

ACT["key-set"] = (el) => {
  const p = provById(el.dataset.p);
  if (!p || !p.key) return;
  const peers = keyPeers(p);
  const share = peers.length ? t("{names} 也用这把密钥。", { names: peers.map((x) => esc(x.label)).join(SEP) }) : "";
  const keep = t("密钥只保存在这台电脑的研究台数据目录里（Windows 下用你的账户加密），保存后不再完整显示，也不会写进日志、事件或报告。");
  const d = dialog(`
    <h2>${p.key.set ? t("更换 {v} API 密钥", { v: esc(VEND[p.vendor] || p.label) }) : t("填写 {v} API 密钥", { v: esc(VEND[p.vendor] || p.label) })}</h2>
    <div class="sub">${keep}${share}</div>
    <form class="form" id="keyForm" autocomplete="off">
      <label class="full">${t("API 密钥")}<input id="keyIn" type="password" autocomplete="off" spellcheck="false" data-lpignore="true" data-1p-ignore placeholder="${p.vendor === "deepseek" ? "sk-…" : t("粘贴密钥")}"></label>
    </form>
    <div class="err" id="keyErr" hidden></div>
    <div class="acts"><button class="btn" data-act="dlg-close">${t("取消")}</button><button class="btn dark" data-act="key-save" data-p="${esc(p.id)}">${t("保存并测试")}</button></div>`, { kind: "key" });
  // The dialog keeps its markup after closing: do not leave a pasted key sitting in the page.
  d.addEventListener("close", () => { const i = $("#keyIn"); if (i) i.value = ""; }, { once: true });
  $("#keyForm").addEventListener("submit", (e) => { e.preventDefault(); $("[data-act=key-save]")?.click(); });
  setTimeout(() => $("#keyIn")?.focus(), 30);
};

ACT["key-save"] = async (el) => {
  const inp = $("#keyIn"), err = $("#keyErr");
  const show = (m) => { err.textContent = m; err.hidden = false; };
  const v = (inp && inp.value) || "";
  if (!v.trim()) return show(t("请先粘贴密钥。"));
  if (/^\s*rd_/.test(v)) return show(t("这是研究台的访问令牌（rd_ 开头），不是模型的 API 密钥。"));
  el.disabled = true;
  let r;
  try {
    r = await put(`/api/providers/${encodeURIComponent(el.dataset.p)}/key`, { key: v });
  } catch (e) {
    el.disabled = false;
    if (e.status !== 401) show(e.message);
    return;
  }
  inp.value = "";
  closeDialog();
  toast(t("密钥已保存，正在测试…"));
  // An API key test only lists models, so every source sharing the key is checked.
  await Promise.all([el.dataset.p, ...((r && r.shared) || [])].map(keyTest));
  await syncSide();
  rerender();
};

ACT["key-test"] = async (el) => {
  el.disabled = true;
  el.textContent = t("测试中…");
  await keyTest(el.dataset.p);
  await syncSide(); // a test can make sources usable or unusable, and a Claude test reports its limits
  rerender();
};

ACT["key-del"] = async (el) => {
  const p = provById(el.dataset.p);
  if (!p || !p.key) return;
  const all = [p, ...keyPeers(p)], names = all.map((x) => esc(x.label)).join(SEP);
  const after = t("删除后 {names} 改用环境变量 {env}，没有设置就不可用。", { names, env: `<span class="mono">${esc(p.key.env)}</span>` });
  const ok = await confirmBox(t("删除保存的密钥？"), `${after}${t("之后可以再填。")}`, t("删除"));
  if (!ok) return;
  await del(`/api/providers/${encodeURIComponent(p.id)}/key`);
  all.forEach((x) => delete KEYTEST[x.id]);
  toast(t("已删除保存的密钥"));
  await syncSide();
  rerender();
};

// When a source is down its status is usually the same sentence as how to enable it; say that once.
function provStatus(p) {
  const st = String(p.status || "").trim();
  if (!p.available && p.key && p.key.set) return t("未通过测试"); // a key is there, but its test failed (reason below)
  if (!p.available && p.login && p.login.found) return p.login.signed_in || p.login.using === "legacy" ? t("未通过测试") : t("未登录");
  if (!p.available && (!st || st === String(p.how_to_enable || "").trim())) return t("未接上");
  return st.slice(0, 140);
}

// The engineer post: who runs the code (Codex itself, or the desk for another model) and the sandbox it runs in.
function runnerLine(r) {
  if (!r) return "";
  const sb = r.sandbox;
  const cls = sb ? (sb.ok ? "ok" : "bad") : "";
  const note = sb ? sb.detail : t("第一次计算前会先检查沙盒，也可以点右上角“重新检测”。");
  return `<div class="runner ${cls}">${sb ? (sb.ok ? I.check : I.alert) : I.clock}<span>${esc(r.text)}<br><span class="rn">${esc(note)}</span></span></div>`;
}

// Effort (思考强度): set per position and named the way the holder's vendor names it (Claude: Low … Extra, Max; GPT:
// 轻度 … Ultra; DeepSeek: low, high, max). The holder runs at the nearest level it has; the post keeps its level when the
// holder changes.
const effortName = (p, l) => (p.effort_names || {})[l] || l;
function effortLine(p) {
  const levels = p.efforts || [];
  if (!levels.length) return `<div class="eff">${t("思考强度：")}<span class="muted">${t("{who} 不能调节，按它自己的默认", { who: esc(p.holder_label || t("这个模型")) })}</span></div>`;
  const used = p.effort_used || p.effort;
  const note = p.effort_used && p.effort_used !== p.effort
    ? `<span class="muted">${t("岗位设的是 {set}，{who} 没有这一档，按“{used}”运行", { set: esc(p.effort), who: esc(p.holder_label), used: esc(effortName(p, used)) })}</span>` : "";
  return `<div class="eff">${t("思考强度：")}<select data-act-change="effort" data-pos="${esc(p.id)}" title="${t("越高想得越深，也越慢、越耗额度")}">${levels.map((l) => `<option value="${esc(l)}" ${l === used ? "selected" : ""}>${esc(effortName(p, l))}</option>`).join("")}</select>${note}</div>`;
}

function posCard(p, provs) {
  if (!p) return "";
  const meta = pos(p.id);
  const name = p.name || meta.name, en = p.en || meta.en || "";
  const head = `<div class="ph">${orb(p.holder ? p.vendor : "other", 34, p.holder && p.available ? "" : "off")}<div><div class="pn">${esc(name)}</div>${en && en !== name ? `<div class="pe">${esc(en)}</div>` : ""}</div></div>
    <div class="pd">${esc(p.duty || meta.duty || "")}</div>
    <select data-act-change="holder" data-pos="${esc(p.id)}"><option value="" ${p.holder ? "" : "selected"}>${t("未安排")}</option>${providerGroups(provs, p.holder)}</select>`;
  if (!p.holder) return `<div class="pos-card unset">${head}<div class="ps"><span class="dot"></span>${t("还没有安排模型：在上面选一个")}</div></div>`;
  const sameV = provs.filter((x) => x.vendor === p.vendor && x.id !== p.holder);
  return `<div class="pos-card">${head}
    <div class="ps ${p.available ? "" : "bad"}"><span class="dot ${p.available ? "ok" : "bad"}"></span>${p.available ? t("可用") : esc(String(p.status || t("不可用")).slice(0, 80))}${p.default && p.default !== p.holder ? ` · ${t("默认 {id}", { id: esc(p.default) })}` : ""}</div>
    ${effortLine(p)}
    ${runnerLine(p.runner)}
    <div class="bk">${t("备选：")}${(p.backups || []).map((b) => `<span class="b">${esc((provs.find((x) => x.id === b) || {}).label || b)}<button data-act="bk-del" data-pos="${esc(p.id)}" data-b="${esc(b)}" title="${t("移除")}">×</button></span>`).join("") || `<span class="muted">${t("无")}</span>`}
      ${sameV.filter((x) => !(p.backups || []).includes(x.id)).length ? `<select data-act-change="bk-add" data-pos="${esc(p.id)}"><option value="">${t("＋ 同厂商备选")}</option>${sameV.filter((x) => !(p.backups || []).includes(x.id)).map((x) => `<option value="${esc(x.id)}">${esc(x.label)}${x.available ? "" : t("（不可用）")}</option>`).join("")}</select>` : ""}</div>
  </div>`;
}

document.addEventListener("change", async (e) => {
  const el = e.target.closest("[data-act-change]");
  if (!el) return;
  const p = (S.org && S.org.positions || []).find((x) => x.id === el.dataset.pos);
  if (!p) return;
  try {
    if (el.dataset.actChange === "holder") {
      const v = el.value;
      const keep = (p.backups || []).filter((b) => {
        const bp = (S.org.providers || []).find((x) => x.id === b);
        const np = (S.org.providers || []).find((x) => x.id === v);
        return bp && np && bp.vendor === np.vendor && b !== v;
      });
      await put(`/api/org/${p.id}`, { holder: v, backups: v ? keep : [] });
      toast(v ? t("{pos} 改由 {label} 担任", { pos: p.name, label: ((S.org.providers || []).find((x) => x.id === v) || {}).label || v }) : t("{pos} 现在没有安排模型", { pos: p.name }));
      loadSetup();
    } else if (el.dataset.actChange === "effort") {
      await put(`/api/org/${p.id}/effort`, { effort: el.value });
      toast(t("{pos} 的思考强度改为“{level}”", { pos: p.name, level: effortName(p, el.value) }));
    } else if (el.dataset.actChange === "bk-add" && el.value) {
      await put(`/api/org/${p.id}`, { holder: p.holder, backups: [...(p.backups || []), el.value] });
    }
    org();
  } catch (err) { toast(err.message, true); }
});
ACT["bk-del"] = async (el) => {
  const p = (S.org.positions || []).find((x) => x.id === el.dataset.pos);
  await put(`/api/org/${p.id}`, { holder: p.holder, backups: (p.backups || []).filter((b) => b !== el.dataset.b) });
  org();
};
ACT["prov-refresh"] = async () => {
  toast(t("重新检测各个模型来源…"));
  await tryApi("/api/providers/refresh", { method: "POST", body: {} });
  await syncSide();
  rerender();
};

// ======================================================================================== 开始使用
// What a new desk still needs (GET /api/setup, desk/onboarding.py): programs, logins, positions, a data check.
export async function loadSetup() {
  S.setup = await tryApi("/api/setup").catch(() => S.setup || null);
  updateSide();
  return S.setup;
}
function setupTodo(s) {
  const todo = [];
  if (!s.node.ok) todo.push(t("安装 Node.js"));
  if (!(s.clis || []).some((c) => c.signed_in)) todo.push(t("登录至少一家模型"));
  if (s.positions.unset.length) todo.push(t("给 {n} 个岗位安排模型", { n: s.positions.unset.length }));
  if (s.positions.unavailable.length) todo.push(t("{n} 个岗位的模型不可用", { n: s.positions.unavailable.length }));
  return t("还有准备工作没完成：{todo}。", { todo: todo.join(t("，")) || t("见开始使用页") });
}
export async function start() {
  setTop({ crumbs: [{ t: t("研究部") }, { t: t("开始使用") }], extra: `<button class="btn sm" data-act="setup-refresh">${I.refresh}${t("重新检测")}</button>` });
  const s = await api("/api/setup");
  S.setup = s;
  updateSide();
  const clis = s.clis || [];
  const signed = clis.filter((c) => c.signed_in);
  const ck = S.setupCheck;
  const step = (n, ok, title, tag, body) => `<div class="step ${ok === true ? "ok" : ok === false ? "todo" : ""}"><div class="n">${ok === true ? I.check : n}</div>
    <h3>${esc(title)}${tag ? `<span class="tag">${esc(tag)}</span>` : ""}</h3><div class="body">${body}</div></div>`;
  const row = (ok, main, sub = "") => `<div class="row"><span class="dot ${ok ? "ok" : "bad"}"></span><div><div>${main}</div>${sub ? `<div class="s">${sub}</div>` : ""}</div></div>`;
  const tools = s.node.ok && s.browser.ok;
  const posOk = !s.positions.unset.length && !s.positions.unavailable.length;
  const names = (ids) => ids.map((r) => esc(pos(r).name)).join(SEP);
  view().innerHTML = `<div class="page">
    <h1>${t("开始使用")}</h1>
    <p class="lede">${t("研究台在你自己的电脑上运行，用你已有的 Claude、ChatGPT 或 Google 订阅调用模型，不需要另外购买 API。按下面四步准备好，就可以开始第一项研究。")}</p>
    <div class="steps">
      ${step(1, tools, t("本机程序"), tools ? t("已就绪") : t("还缺"), `<div class="rows">
        ${row(true, `<b>Python</b> ${esc(s.python.version)}`)}
        ${row(s.node.ok, `<b>Node.js</b>${s.node.ok ? "" : " · " + t("没有找到")}`, s.node.ok ? t("估值、风险和组合计算用它运行。") : t("估值、风险和组合计算要用它。在 PowerShell 里运行 {cmd}，装好后关掉研究台窗口，再双击 start.bat。", { cmd: `<span class="cmd">${esc(s.node.install)}</span>` }))}
        ${row(s.browser.ok, `<b>${t("浏览器")}</b>${s.browser.ok ? "" : " · " + t("没有找到")}`, s.browser.ok ? t("生成 PDF 报告用：{path}", { path: esc(s.browser.path) }) : t("生成 PDF 报告要用 Microsoft Edge 或 Google Chrome（Windows 自带 Edge）。也可以在 config.toml 的 [paths] edge 写上浏览器的路径。"))}
      </div>`)}
      ${step(2, signed.length > 0, t("登录模型"), signed.length ? t("已登录 {n} 家", { n: signed.length }) : t("还没有登录"), `
        ${t("研究台通过各家的命令行工具（CLI）调用模型。它登录的是研究台自己的一份，不影响你在这台电脑上原有的登录。至少登录一家；想让复核独立，登录两家。")}
        <div class="rows">${clis.map((c) => row(c.signed_in, `<b>${esc(c.name)}</b> · ${t("{account} 账户", { account: esc(c.account) })} · ${c.signed_in ? t("已登录") : c.found ? t("已安装，还没有登录") : t("没有安装")}`,
          esc(c.what) + (c.found ? "" : "<br>" + t("安装：{cmd}，装好后点右上角“重新检测”。", { cmd: `<span class="cmd">${esc(c.install)}</span>` })))).join("")}</div>
        <div class="acts"><a class="btn sm dark" href="#/sources">${t("到「模型来源」页登录")}</a><span class="muted" style="font-size:13px">${t("DeepSeek 等模型也可以在那里填 API 密钥。")}</span></div>`)}
      ${step(3, posOk, t("安排岗位"), t("{set}/{total} 已安排", { set: s.positions.set, total: s.positions.total }), `
        ${t("研究部的每个岗位（研究总监、多空研究员、复核员、执行端等）由你选一个模型担任。可以一个个选，也可以在组织页把空着的岗位一次设成同一个模型。")}
        ${s.positions.unset.length ? `<div class="rows">${row(false, t("还没有安排：{names}", { names: names(s.positions.unset) }))}</div>` : ""}
        ${s.positions.unavailable.length ? `<div class="rows">${row(false, t("已安排但不可用：{names}", { names: names(s.positions.unavailable) }), t("多半是对应的模型还没有登录。"))}</div>` : ""}
        <div class="acts"><a class="btn sm dark" href="#/org">${t("打开组织")}</a></div>`)}
      ${step(4, ck ? ck.ok : null, t("检查取数和计算"), ck ? (ck.ok ? t("正常") : t("有问题")) : t("可选"), `
        ${t("从 Yahoo Finance 取一小段行情，再用内置的 TradingAgents 计算代码算一次风险指标，确认取数和计算都能用。只要几秒钟，不调用模型。")}
        <div class="acts"><button class="btn sm" data-act="setup-check">${ck ? t("再检查一次") : t("检查")}</button><span class="check-out ${ck ? (ck.ok ? "ok" : "bad") : ""}" id="checkOut">${ck ? esc(ck.detail) : ""}</span></div>`)}
    </div>
    <div class="toolbar" style="margin-top:22px"><button class="btn dark" data-act="new-research">${I.plus}${t("开始第一项研究")}</button>
      <span class="muted" style="font-size:13.5px">${s.ready ? t("都准备好了。") : t("上面还有没完成的步骤，研究可能会停在缺模型的岗位。")}</span></div>
  </div>`;
}
ACT["setup-check"] = async (el) => {
  el.disabled = true;
  const out = $("#checkOut");
  out.className = "check-out";
  out.textContent = t("正在取数和计算…");
  try { S.setupCheck = await post("/api/setup/check"); } catch (e) { S.setupCheck = { ok: false, detail: e.message }; }
  if (S.route.name === "start") start();
};
ACT["setup-refresh"] = async () => {
  toast(t("重新检测…"));
  await tryApi("/api/providers/refresh", { method: "POST", body: {} });
  await syncSide();
  if (S.route.name === "start") start();
};

// ======================================================================================== performance
const PERF = { days: 30, project: "" };
export async function performance() {
  setTop({ crumbs: [{ t: t("研究部") }, { t: t("绩效") }] });
  const q = new URLSearchParams({ days: PERF.days, ...(PERF.project ? { project: PERF.project } : {}) });
  const d = await tryApi(`/api/performance?${q}`);
  const projName = PERF.project ? ((S.projects || []).find((p) => p.id === PERF.project) || {}).name : t("全部覆盖");
  const ctl = `<div class="toolbar"><select class="select" id="perfProj"><option value="">${t("全部覆盖")}</option>${(S.projects || []).map((p) => `<option value="${esc(p.id)}" ${p.id === PERF.project ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>
    <select class="select" id="perfDays">${[30, 90, 365].map((n) => `<option value="${n}" ${n === PERF.days ? "selected" : ""}>${t("近 {n} 天", { n })}</option>`).join("")}</select></div>`;
  if (!d) {
    view().innerHTML = `<div class="page"><h1>${t("绩效")}</h1><div class="empty">${t("绩效接口不可用（请更新服务）。")}</div></div>`;
    return;
  }
  const STAND = { strong: t("优秀"), steady: t("稳定"), improve: t("需改进") };
  view().innerHTML = `<div class="page">
    <h1>${t("绩效")}</h1>
    <p class="lede">${t("看每个岗位做了多少事、一次通过复核的比例、被挑出的问题和你的反馈；再看过去的评级经不经得起市场检验。")}</p>
    ${ctl}
    <div class="seclabel">${t("团队目标")} · ${esc(projName)} · ${t("近 {n} 天", { n: d.window_days })}</div>
    <div class="cards${(d.objectives || []).length >= 3 ? "3" : "2"}">${(d.objectives || []).map((o) => `<div class="card"><h3>${esc(o.title)}</h3>${(o.items || []).map((it) => `
      <div class="prog"><span class="lbl">${esc(it.label)}${it.note ? `<small>${esc(it.note)}</small>` : ""}</span><span class="bar ${it.value === null ? "na" : ""}"><i style="width:${it.value === null ? 0 : Math.round(Math.max(0, Math.min(1, it.value)) * 100)}%"></i></span><span class="p">${it.value === null ? "—" : pct(it.value)}</span></div>`).join("")}</div>`).join("")}</div>
    <div class="seclabel">${t("岗位")} · ${esc(projName)} · ${t("近 {n} 天", { n: d.window_days })}</div>
    <table class="tbl"><tr><th>${t("岗位")}</th><th>${t("担任者")}</th><th>${t("级别")}</th><th>${t("完成")}</th><th>${t("一次通过<br>复核")}</th><th>${t("返工")}</th><th>${t("提前发现<br>问题")}</th><th>${t("你的<br>反馈")}</th><th>${t("评价")}</th></tr>
      ${(d.positions || []).map((p) => `<tr><td><div class="pos">${orb(p.vendor)}<span>${esc(p.name)}</span></div></td><td>${esc((p.holders || []).join(SEP) || "—")}</td>
        <td>${esc(p.level || "L1")}</td><td class="n">${p.done ?? 0}</td><td class="n">${p.first_pass === null || p.first_pass === undefined ? "—" : pct(p.first_pass)}</td>
        <td class="n">${p.reworked ?? 0}</td><td class="n">${p.flagged ?? 0}</td><td class="n">${p.feedback > 0 ? "+" : ""}${p.feedback ?? 0}</td>
        <td>${p.standing ? `<span class="stand ${esc(p.standing)}">${STAND[p.standing] || esc(p.standing)}</span>` : `<span class="stand none">—</span>`}</td></tr>`).join("")}</table>
    <div class="seclabel">${t("评级回测")}</div>
    ${(d.track_record || []).length ? `<table class="tbl"><tr><th>${t("项目")}</th><th>${t("日期")}</th><th>${t("评级")}</th><th>${t("研究时")}</th><th>${t("价值区间")}</th><th>${t("最新")}</th><th>${t("涨跌")}</th><th>${t("基准")}</th><th>${t("超额")}</th><th>${t("结果")}</th></tr>
      ${d.track_record.map((x) => `<tr class="clk" data-act="go" data-href="#/r/${esc(x.run)}"><td>${esc(x.name || "")}</td><td class="n">${esc(md_(x.date))}</td><td>${ratingPill(x.rating, x.rating_en)}</td>
        <td class="n">${num(x.price)}</td><td class="n">${x.fair_low ? `${num(x.fair_low)}–${num(x.fair_high)}` : "—"}</td><td class="n">${num(x.now)}${x.now_date ? `<span class="muted" style="font-size:12px"> ${esc(md_(x.now_date))}</span>` : ""}</td>
        <td class="n">${pct(x.ret, 1)}</td><td class="n">${pct(x.bench_ret, 1)}</td><td class="n">${pct(x.excess, 1)}</td>
        <td>${x.verdict === "hit" ? `<span class="stand strong">${t("命中")}</span>` : x.verdict === "miss" ? `<span class="stand improve">${t("未中")}</span>` : `<span class="stand none">${t("还早（{n} 个交易日）", { n: x.days ?? 0 })}</span>`}</td></tr>`).join("")}</table>`
      : `<div class="empty">${t("还没有完成的评级可以回测。")}</div>`}
    ${(d.recognition || []).length ? `<div class="seclabel">${t("表彰")}</div><div class="card">${d.recognition.map((r) => `<div style="display:flex;gap:12px;padding:8px 0;border-top:1px solid var(--line-soft)">${orb(vendorOf(r.vendor || r.role), 22)}<div><b>${esc(r.name)}</b> <span class="muted">${esc(r.project_name || "")} · ${esc(r.fid || "")}</span><div style="font-family:var(--serif);font-size:14.5px;line-height:1.7">${inl(r.text)}</div></div></div>`).join("")}</div>` : ""}
  </div>`;
  $("#perfProj").onchange = (e) => { PERF.project = e.target.value; performance(); };
  $("#perfDays").onchange = (e) => { PERF.days = Number(e.target.value); performance(); };
}

// ======================================================================================== repository
const REPO = { q: "", tab: "reports" };
export async function repository() {
  setTop({ crumbs: [{ t: t("研究部") }, { t: t("资料库") }] });
  const d = await tryApi(`/api/repository?${new URLSearchParams({ q: REPO.q })}`);
  if (!d) {
    view().innerHTML = `<div class="page"><h1>${t("资料库")}</h1><div class="empty">${t("资料库接口不可用（请更新服务）。")}</div></div>`;
    return;
  }
  view().innerHTML = `<div class="page">
    <h1>${t("资料库")}</h1>
    <p class="lede">${t("所有覆盖项目的报告和来源：行情和财务数据、公告、网络检索到的事实、执行端算出的结果。")}</p>
    <div class="toolbar"><div class="search">${I.search}<input id="repoQ" placeholder="${t("搜标题或正文，例如 净息差、股息、10 年期国债")}" value="${esc(REPO.q)}"></div>
      <div class="seg"><button class="${REPO.tab === "reports" ? "on" : ""}" data-act="repo-tab" data-t="reports">${t("报告")} ${(d.reports || []).length}</button><button class="${REPO.tab === "sources" ? "on" : ""}" data-act="repo-tab" data-t="sources">${t("来源")} ${d.total_sources ?? (d.sources || []).length}</button></div></div>
    ${REPO.tab === "reports"
      ? ((d.reports || []).length ? `<div class="cards3">${d.reports.map((r) => `<div class="card pcard" data-act="go" data-href="#/r/${esc(r.run)}/report">
          <div class="pn" style="font-size:21px">${esc(r.name || r.symbol)}</div><div class="ps">${esc(r.symbol || "")} · ${esc(md_(r.date))} · ${esc(r.project_name || "")}</div>
          ${r.snippet ? `<div class="snip">${hl(r.snippet, REPO.q)}</div>` : ""}
          <div class="pr">${ratingPill(r.rating, r.rating_en)}<span class="muted">${esc(fairIn(r.fair_value, r.symbol))}</span></div></div>`).join("")}</div>` : `<div class="empty">${t("没有匹配的报告。")}</div>`)
      : ((d.sources || []).length ? `<table class="tbl"><tr><th>${t("来源")}</th><th>${t("类型")}</th><th>${t("日期")}</th><th>${t("项目")}</th></tr>${d.sources.map((s) => `<tr class="clk" data-act="go" data-href="#/r/${esc(s.run)}/sources"><td><span class="mono muted">${esc(s.sid)}</span> ${esc(srcTitle(s.title))}${webUrl(s.url) ? ` <a href="${esc(webUrl(s.url))}" target="_blank" rel="noopener noreferrer" style="color:var(--blue)" data-stop="1">↗</a>` : ""}</td><td>${esc(tv("src", s.kind || ""))}</td><td class="n">${esc(s.as_of || "")}</td><td>${esc(s.project_name || s.project || "")}</td></tr>`).join("")}</table>` : `<div class="empty">${t("没有匹配的来源。")}</div>`)}
  </div>`;
  const qi = $("#repoQ");
  let timer = null;
  qi.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { REPO.q = qi.value.trim(); repository().then(() => { const i = $("#repoQ"); i.focus(); i.selectionStart = i.selectionEnd = i.value.length; }); }, 350); });
}
ACT["repo-tab"] = (el) => { REPO.tab = el.dataset.t; repository(); };
// The matched words in a search snippet, escaped and marked.
function hl(text, q) {
  const s = String(text || ""), n = String(q || "").trim();
  const i = n ? s.toLowerCase().indexOf(n.toLowerCase()) : -1;
  return i < 0 ? esc(s) : `${esc(s.slice(0, i))}<mark>${esc(s.slice(i, i + n.length))}</mark>${esc(s.slice(i + n.length))}`;
}

// ======================================================================================== new research
ACT["new-research"] = async (el) => {
  const projects = S.projects || [];
  const pre = el && el.dataset ? el.dataset : {};
  // The horizon goes to the models as written, so its value stays Chinese whatever the interface shows.
  const horizons = ["6–12 个月", "3–6 个月", "1–3 年"].map((h) => `<option value="${h}">${t(h)}</option>`).join("");
  dialog(`<h2>${t("新研究")}</h2><div class="sub">${t("研究总监先立题（规格卡），网络研究员和数据脚本取证，四位专家分析，多空和风控辩论，组合经理定评级，最后由另一家模型独立复核。")}</div>
    <div class="form">
      <label>${t("代码")}<input id="nrSym" placeholder="600036.SS${SEP}0700.HK${SEP}AAPL" value="${esc(pre.symbol || "")}"></label>
      <label>${t("覆盖项目")}<select id="nrProj"><option value="">${t("按代码自动归入")}</option>${projects.map((p) => `<option value="${esc(p.id)}" ${p.id === pre.project ? "selected" : ""}>${esc(p.name)}${p.kind === "沙盒" ? t("（沙盒）") : ""}</option>`).join("")}</select></label>
      <label class="full">${t("你最关心的问题")}<input id="nrQ" placeholder="${t("例如：现在值得增持吗？")}"></label>
      <label>${t("你的持仓（可选）")}<input id="nrPos" placeholder="${t("例如：标准配置的 90%")}"></label>
      <label>${t("期限")}<select id="nrH">${horizons}</select></label>
      <label>${t("节奏")}<select id="nrMode"><option value="gated">${t("逐阶段确认（每阶段停下等你批准）")}</option><option value="auto">${t("自动跑完")}</option></select></label>
      <label>${t("无风险利率 %（可选）")}<input id="nrRf" placeholder="${t("不填则由网络研究员检索")}"></label>
      <label class="full">${t("同业（可选，逗号分隔）")}<input id="nrPeers" placeholder="601166.SS, 600000.SS"></label>
      <label>${t("多空辩论轮数")}<select id="nrDr"><option>1</option><option selected>2</option><option>3</option></select></label>
      <label>${t("风控辩论轮数")}<select id="nrRr"><option>1</option><option selected>2</option><option>3</option></select></label>
    </div>
    <div class="acts"><button class="btn" data-act="dlg-close">${t("取消")}</button><button class="btn dark" data-act="nr-go">${t("开始研究")}</button></div>`, { wide: true });
  setTimeout(() => $("#nrSym")?.focus(), 30);
};
ACT["nr-go"] = async () => {
  const symbol = $("#nrSym").value.trim();
  if (!symbol) return toast(t("填上代码"), true);
  const body = {
    symbol, mode: $("#nrMode").value, horizon: $("#nrH").value, client: "ui",
    question: $("#nrQ").value.trim() || null, position: $("#nrPos").value.trim() || null,
    debate_rounds: Number($("#nrDr").value), risk_rounds: Number($("#nrRr").value),
  };
  const proj = $("#nrProj").value;
  if (proj) body.project = proj;
  const rf = $("#nrRf").value.trim();
  if (rf) body.rf = Number(rf);
  const peers = $("#nrPeers").value.trim();
  if (peers) body.peers = peers.split(/[,，、\s]+/).filter(Boolean);
  const r = await post("/api/runs", body);
  closeDialog();
  toast(t("研究已开始"));
  await pollGlobal();
  location.hash = `#/r/${r.id}`;
};
