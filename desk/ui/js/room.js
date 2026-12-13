// room.js — one research run: team room (channels, feed, composer), tasks board, claims, report, sources,
// and the right panel (vendor chips, stage cards, spec card, claims and objections, team structure).
import {
  S, $, $$, esc, md, inl, plain, I, orb, ACT, api, tryApi, post, toast, hm, dt, md_, pct, num, base, pos, vendorOf,
  dialog, closeDialog, confirmBox, streamEvents, popover, ratingCls, fairText, STATUS_ZH, VEND, webUrl, srcTitle,
} from "./core.js";
import { setTop, updateSide } from "./shell.js";

const FALLBACK_STAGES = [
  { id: "frame", name: "Frame", zh: "立题", desc: "问题、标的、同业和方法" },
  { id: "ground", name: "Ground", zh: "取证", desc: "行情、财报、公告和外部事实" },
  { id: "ideas", name: "Ideas", zh: "专家", desc: "估值设定，四位专家分析" },
  { id: "plan", name: "Plan", zh: "决策", desc: "多空辩论、研究经理裁决、交易方案" },
  { id: "build", name: "Build", zh: "成稿", desc: "风控辩论、论点检验、组合经理决策" },
  { id: "verify", name: "Verify", zh: "核验", desc: "机器核对、独立复核、异议裁决、定稿" },
];
const FALLBACK_CHANNELS = [
  { id: "all", name: "全员" }, { id: "research", name: "研究" }, { id: "debate", name: "多空", pair: ["bull", "bear"] },
  { id: "committee", name: "投委" }, { id: "verify", name: "复核" },
];
const MSG_KINDS = new Set(["post", "chat", "user_msg"]);
const REFRESH_KINDS = new Set(["stage", "post", "chat", "objections", "objection", "finding", "checks", "report", "done", "spec",
  "gate", "error", "working", "warning", "cancelled", "stopped", "interrupted", "blocked", "task", "decision", "resume"]);

export const R = {
  id: null, st: null, events: [], tasks: [], findings: null, claims: null, sources: null,
  tab: "room", chan: "all", mode: "brief", ctl: null, typing: new Map(), expanded: new Set(),
  acc: { spec: false, findings: true, team: false }, fFilter: "open", stagesMore: false,
  taskFilter: null, claimFilter: "all", srcSel: null, srcQuery: "", report: null, fb: {}, mention: null,
};

const stages = () => (S.meta && S.meta.stages) || FALLBACK_STAGES;
const channels = () => (S.meta && S.meta.channels) || FALLBACK_CHANNELS;
const stageOf = (id) => stages().find((s) => s.id === id) || { id, name: id, zh: "", desc: "" };
const stageLabel = (id) => { const s = stageOf(id); return `${s.name} ${s.zh || ""}`.trim(); };

function evChannel(ev) {
  if (ev.channel) return ev.channel;
  if (ev.kind === "user_msg") return "all";
  if (/~(resp|ruling)/.test(ev.who || "")) return "verify";
  const b = base(ev.who);
  if (b === "system" || b === "user" || b === "ground") return "all";
  return pos(b).channel || "all";
}
// A "working" event can arrive before the holder is resolved; fall back to the position's current holder.
const evVendor = (ev) => ev.vendor || (ev.model ? vendorOf(ev.model)
  : (((R.st && R.st.holders) || {})[base(ev.who)] || {}).vendor || "other");

// ======================================================================================== open / close / data
export async function openRun(id, tab) {
  if (R.id !== id) {
    closeRun();
    Object.assign(R, {
      id, st: null, events: [], tasks: [], findings: null, claims: null, sources: null, chan: "all",
      typing: new Map(), expanded: new Set(), srcSel: null, report: null, taskFilter: null,
    });
    $("#view").innerHTML = `<div class="runv ${S.rightOpen ? "" : "no-right"}" id="runv">
      <section class="center" id="center"></section><aside class="rpanel" id="rpanel"></aside></div>`;
    try {
      await refresh();
    } catch (e) {
      if (R.id === id) $("#center").innerHTML = `<div class="pad"><div class="empty">打不开这项研究：${esc(e.message)}</div></div>`;
      return;
    }
    if (R.id !== id) return;
    startStream();
  }
  R.tab = tab || "room";
  renderTop();
  renderCenter();
  renderRight();
}

export function closeRun() {
  if (R.ctl) R.ctl.abort();
  R.ctl = null;
  R.id = null;
}

async function refresh() {
  const id = R.id;
  const [st, tasks, findings] = await Promise.all([
    api(`/api/runs/${id}`),
    tryApi(`/api/runs/${id}/tasks`).catch(() => null),
    tryApi(`/api/runs/${id}/findings`).catch(() => null),
  ]);
  if (id !== R.id) return;
  R.st = st;
  S.currentProject = st.project || null;
  R.tasks = (tasks && tasks.tasks) || [];
  R.findings = findings ? findings : null;
  if (!findings || R.tab === "claims") {
    const claims = (await api(`/api/runs/${id}/claims`)).claims;
    if (id !== R.id) return;
    R.claims = claims;
  }
  if (R.tab === "sources" && !R.sources) {
    const sources = await loadSources(id);
    if (id === R.id) R.sources = sources;
  }
}

const loadSources = async (id) => (await api(`/api/runs/${id}/sources`)).sources.map((s) => ({ ...s, title: srcTitle(s.title) }));

let softTimer = null;
function softRefresh(full = false) {
  clearTimeout(softTimer);
  softTimer = setTimeout(async () => {
    const id = R.id;
    if (!id) return;
    try {
      await refresh();
      if (R.id !== id) return; // you opened another run while this one was loading
      renderTop();
      renderRight();
      renderBanners();
      if (R.tab === "tasks" || R.tab === "claims" || full) renderCenter();
      if (R.tab === "report" && R.st.report && R.report && R.report.key !== reportKey()) renderCenter();
      updateSide();
    } catch (e) { console.error(e); }
  }, 500);
}
window.addEventListener("rd:refresh", () => softRefresh(true));

function startStream() {
  const id = R.id;
  const ctl = new AbortController();
  R.ctl = ctl;
  const last = () => (R.events.length ? R.events[R.events.length - 1].seq : 0);
  const go = () => streamEvents(`/api/runs/${id}/stream?after=${last()}`, onEvent, ctl.signal)
    .catch((e) => { if (e.name !== "AbortError" && R.id === id) setTimeout(go, 3000); });
  go();
}

function onEvent(ev) {
  if (R.events.length && ev.seq <= R.events[R.events.length - 1].seq) return;
  R.events.push(ev);
  trackTyping(ev);
  if (R.tab === "room") {
    if (chanMatches(ev)) appendFeed(ev);
    renderTyping();
    renderChannelCounts();
  }
  if (REFRESH_KINDS.has(ev.kind)) softRefresh();
}

function trackTyping(ev) {
  if (ev.kind === "working") R.typing.set(ev.who, ev);
  else if (["post", "chat", "error"].includes(ev.kind)) R.typing.delete(ev.who);
  else if (["done", "stopped", "cancelled", "interrupted", "failed", "blocked"].includes(ev.kind)) R.typing.clear();
}

// ======================================================================================== top bar
function renderTop() {
  const st = R.st;
  if (!st) return;
  const proj = (S.projects || []).find((p) => p.id === st.project);
  const pname = (proj && proj.name) || st.spec.name || st.spec.symbol;
  const nTasks = R.tasks.filter((t) => t.origin !== "pipeline").length;
  const nClaims = R.claims ? R.claims.length : null;
  const tabs = [
    ["room", "团队房间", "#4C7BE0"], ["tasks", "任务", "#2E9E5E", nTasks || ""], ["claims", "结论", null, nClaims ?? ""],
    ["report", "报告", null, ""], ["sources", "来源", null, ""],
  ].map(([k, t, c, n]) => `<a href="#/r/${esc(R.id)}/${k}" class="${R.tab === k ? "on" : ""}">${c ? `<span class="sq" style="background:${c}"></span>` : ""}${t}${n !== "" && n != null ? ` <span class="n">${n}</span>` : ""}</a>`).join("");
  const working = [...R.typing.values()].length;
  let status;
  switch (st.status) {
    case "running": status = `<span class="pill"><span class="dot ok pulse"></span>${working ? `${working} 位在工作` : "进行中"} · ${esc(stageLabel(st.stage))}</span>`; break;
    case "queued": status = `<span class="pill"><span class="dot warn"></span>排队中</span>`; break;
    case "paused": status = `<span class="pill gold">等你批准</span>`; break;
    case "blocked": status = `<span class="pill amber">被卡住</span>`; break;
    case "failed": status = `<span class="pill red">失败</span>`; break;
    case "done": status = working ? `<span class="pill"><span class="dot ok pulse"></span>${working} 位在回答</span>` : `<span class="pill ghost">团队空闲</span>`; break;
    default: status = `<span class="pill ghost">${esc(STATUS_ZH[st.status] || st.status)}</span>`;
  }
  const sample = st.sample || (proj && proj.sample) ? `<span class="pill ghost">样例数据</span>` : "";
  const runBtn = ["running", "queued", "paused"].includes(st.status)
    ? `<button class="iconbtn" data-act="run-stop" title="停止这项研究">${I.stop}</button>`
    : ["blocked", "failed", "stopped", "cancelled", "interrupted"].includes(st.status)
      ? `<button class="iconbtn" data-act="run-resume" title="从断点继续">${I.play}</button>` : "";
  setTop({
    crumbs: [{ t: pname, href: st.project ? `#/p/${st.project}` : "#/" }, { t: `${md_(st.created)} 版本` }],
    tabs, status: sample + status,
    extra: runBtn + `<button class="iconbtn ${S.rightOpen ? "on" : ""}" data-act="toggle-right" title="右侧面板">${I.panel}</button>`,
  });
}

// ======================================================================================== center
function renderCenter() {
  const c = $("#center");
  if (!c || !R.st) return;
  if (R.tab === "room") return renderRoom(c);
  if (R.tab === "tasks") return renderTasks(c);
  if (R.tab === "claims") return renderClaims(c);
  if (R.tab === "report") return renderReport(c);
  if (R.tab === "sources") return renderSources(c);
}

// ---------------------------------------------------------------------------------------- banners
function renderBanners() {
  const el = $("#banners");
  if (!el || !R.st) return;
  const st = R.st;
  const out = [];
  if (st.status === "blocked") {
    const roles = (st.blocked && st.blocked.roles) || [];
    out.push(`<div class="banner amber">${I.alert}<div><b>有岗位没有可用的模型，研究停在这里。</b><br>${roles.map((r) => `${esc(pos(r.role).name)}（${r.provider ? `${esc(r.provider)}：${esc(String(r.reason || "").slice(0, 90))}` : "还没有安排模型"}）`).join("；") || "见组织页"}<br>在组织页给这些岗位安排或更换模型（或者登录对应的模型），然后点继续。</div>
      <div class="acts"><a class="btn sm" href="#/org">打开组织</a><button class="btn sm dark" data-act="run-resume">继续</button></div></div>`);
  } else if (st.status === "paused") {
    out.push(`<div class="banner gold">${I.flag}<div><b>${esc(stageLabel(st.waiting_after))} 已完成，等你批准。</b> 可以先在右侧规格卡里改同业、无风险利率或问题。</div>
      <div class="acts"><button class="btn sm" data-act="open-spec">看规格卡</button><button class="btn sm dark" data-act="approve">批准继续</button></div></div>`);
  } else if (st.status === "failed") {
    out.push(`<div class="banner red">${I.alert}<div><b>运行失败。</b> ${esc(String(st.error || "").slice(0, 300))}</div><div class="acts"><button class="btn sm dark" data-act="run-resume">从断点继续</button></div></div>`);
  } else if (["stopped", "cancelled", "interrupted"].includes(st.status)) {
    out.push(`<div class="banner amber">${I.stop}<div>${st.status === "interrupted" ? "服务重启时这项研究被中断了。" : "这项研究已停止。"} 已完成的岗位不会重做。</div><div class="acts"><button class="btn sm dark" data-act="run-resume">从断点继续</button></div></div>`);
  }
  const warns = (st.warnings || []).filter((w) => !/没有无风险利率/.test(w) || st.status !== "done");
  if (warns.length) out.push(`<div class="banner amber" style="padding:9px 14px">${I.alert}<div>${warns.slice(-2).map(esc).join("<br>")}</div></div>`);
  el.innerHTML = out.join("");
}

// ---------------------------------------------------------------------------------------- room
function chanMatches(ev) {
  if (R.chan === "all") return true;
  return evChannel(ev) === R.chan;
}

function channelCounts() {
  const n = {};
  for (const ev of R.events) {
    if (!MSG_KINDS.has(ev.kind)) continue;
    const c = evChannel(ev);
    n[c] = (n[c] || 0) + 1;
    n.all = (n.all || 0) + (c === "all" ? 0 : 1);
  }
  n.all = R.events.filter((e) => MSG_KINDS.has(e.kind)).length;
  return n;
}

function renderChannelCounts() {
  const n = channelCounts();
  $$(".chan").forEach((b) => { const s = b.querySelector(".n"); if (s) s.textContent = n[b.dataset.c] || ""; });
}

function renderRoom(c) {
  const n = channelCounts();
  const chans = channels().map((ch) => {
    const pair = ch.pair ? ` · ${ch.pair.map((p) => pos(p).name.replace("分析师", "")).join("↔")}` : "";
    return `<button class="chan ${R.chan === ch.id ? "on" : ""}" data-act="chan" data-c="${esc(ch.id)}"><span class="h">#</span>${esc(ch.name)}${esc(pair)}<span class="n">${n[ch.id] || ""}</span></button>`;
  }).join("");
  const chName = (channels().find((x) => x.id === R.chan) || {}).name || "全员";
  c.innerHTML = `<div id="banners"></div>
    <div class="chans">${chans}</div>
    <div class="feed" id="feed"><div class="feed-inner" id="feedIn"></div></div>
    <div class="typing" id="typing"></div>
    <div class="composer-wrap"><div class="composer" id="composer">
      <div class="mention-menu hidden" id="mention"></div>
      <textarea id="say" rows="2" placeholder="${R.chan === "all" ? "对全队说点什么…（输入 @ 单独问某个岗位）" : `在 #${esc(chName)} 里说…（输入 @ 点名）`}"></textarea>
      <div class="bar">
        <button class="iconbtn" data-act="mention-open" title="点名某个岗位">${I.at}</button>
        <span class="to" id="toHint"></span>
        <div class="grow"></div>
        <div class="seg"><button class="${R.mode === "brief" ? "on" : ""}" data-act="mode" data-m="brief">日常</button><button class="${R.mode === "deep" ? "on" : ""}" data-act="mode" data-m="deep">深入讨论</button></div>
        <button class="btn dark sm" data-act="to-tasks" title="让频道牵头人把最近的讨论整理成待批准的任务">讨论转任务</button>
        <button class="send" data-act="send" id="sendBtn" title="发送（Enter）">${I.send}</button>
      </div></div></div>`;
  renderBanners();
  const fi = $("#feedIn");
  const html = [];
  for (const ev of R.events) if (chanMatches(ev)) html.push(renderEvent(ev));
  fi.innerHTML = html.join("") || `<div class="empty" style="margin-top:30px">这个频道还没有消息。</div>`;
  renderTyping();
  const f = $("#feed");
  f.scrollTop = f.scrollHeight;
  wireComposer();
}

function appendFeed(ev) {
  const fi = $("#feedIn");
  if (!fi) return;
  const f = $("#feed");
  const near = f.scrollHeight - f.scrollTop - f.clientHeight < 160;
  const h = renderEvent(ev);
  if (!h) return;
  const empty = fi.querySelector(".empty");
  if (empty) empty.remove();
  fi.insertAdjacentHTML("beforeend", h);
  if (near) f.scrollTop = f.scrollHeight;
}

function renderTyping() {
  const el = $("#typing");
  if (!el) return;
  const fresh = [...R.typing.values()].filter((ev) => {
    const age = (Date.now() - new Date(ev.t).getTime()) / 60000;
    return ["running", "queued"].includes(R.st && R.st.status) || age < 15;
  }).filter((ev) => R.chan === "all" || evChannel(ev) === R.chan);
  el.innerHTML = fresh.length ? `<div class="tw">${fresh.map((ev) => `<span class="t">${orb(evVendor(ev), 18, "thinking")}${esc(pos(ev.who).name)} 正在写<span class="dots"><i></i><i></i><i></i></span></span>`).join("")}</div>` : "";
}

// ---------------------------------------------------------------------------------------- events
function roundTag(who) {
  if (/~resp/.test(who)) return "回应异议";
  if (/~ruling/.test(who)) return "裁决";
  if (/~revision/.test(who)) return "修订决策";
  if (/~chat\d+s$/.test(who)) return "收束";
  if (/~chat\d+f$/.test(who)) return "补充";
  if (/~chat|~T-/.test(who)) return "";
  const m = String(who).match(/#(\d+)/);
  if (m) return `第 ${m[1]} 轮`;
  if (/#setup/.test(who)) return "估值设定";
  return "";
}

function agentMsg(ev, { lead, body, chat }) {
  const p = pos(ev.who);
  const key = String(ev.seq);
  const long = body && plain(body).length > 380;
  const open = R.expanded.has(key);
  const tag = roundTag(ev.who);
  const fb = R.fb[key] || 0;
  const tasks = (ev.suggested_tasks || []).map((t, i) => `<span class="stchip" data-act="suggest-task" data-seq="${key}" data-i="${i}">＋ 任务：${esc(t.title)}</span>`).join("");
  const claims = (ev.claims || []).map((cid) => `<span class="cchip" data-claim="${esc(cid)}">${esc(cid)}</span>`).join("");
  return `<div class="msg" data-seq="${key}">
    ${orb(evVendor(ev))}
    <div>
      <div class="hd"><span class="who">${esc(p.name)}</span>${tag ? `<span class="mdl">${tag}</span>` : ""}<span class="mdl">${esc(ev.model || "")}</span>${ev.task ? `<span class="tsk">${esc(ev.task)}</span>` : ""}<span class="tm">${hm(ev.t)}</span></div>
      ${chat && ev.reply_to ? `<div class="reply-to">回复你${ev.mode === "deep" ? " · 深入讨论" : ""}</div>` : ""}
      ${lead ? `<div class="lead">${inl(lead)}</div>` : ""}
      ${body ? `<div class="body ${long && !open ? "clamp" : ""}">${md(body)}</div>${long ? `<button class="more" data-act="expand" data-seq="${key}">${open ? "收起" : "展开全文"}</button>` : ""}` : ""}
      <div class="foot">${claims}${tasks}
        <span class="fb"><button class="${fb > 0 ? "on" : ""}" data-act="fb" data-v="1" data-seq="${key}" title="这条有帮助">${I.up}</button><button class="${fb < 0 ? "on neg" : ""}" data-act="fb" data-v="-1" data-seq="${key}" title="这条没帮助">${I.dn}</button></span></div>
    </div></div>`;
}

function sysline(ev, cls = "") {
  return `<div class="sysline ${cls}"><span>${inl(ev.text || "")}</span><span class="tm">${hm(ev.t)}</span></div>`;
}
const divider = (text) => `<div class="divider">${esc(text)}</div>`;

function renderEvent(ev) {
  switch (ev.kind) {
    case "post": {
      const lead = ev.text && !/ 完成$/.test(ev.text) ? ev.text : "";
      return agentMsg(ev, { lead: lead || (ev.body ? "" : ev.text), body: ev.body });
    }
    case "chat": return agentMsg(ev, { body: ev.text, chat: true });
    case "user_msg": {
      const to = (ev.to || []).length ? (ev.to[0] === "*" ? "→ 频道内所有人" : "→ " + ev.to.map((r) => "@" + pos(r).name).join(" ")) : "";
      const ch = ev.channel && ev.channel !== "all" ? `#${(channels().find((x) => x.id === ev.channel) || {}).name || ev.channel} ` : "";
      return `<div class="umsg"><div class="bub">${ch || to || ev.mode === "deep" ? `<div class="to">${esc(ch)}${esc(to)}${ev.mode === "deep" ? " · 深入讨论" : ""}</div>` : ""}${inl(ev.text)}</div></div>`;
    }
    case "working": return "";
    case "stage":
      if (ev.status === "running") return divider(`${stageLabel(ev.stage)} · 开始 · ${hm(ev.t)}`);
      if (ev.status === "done") return divider(`${stageLabel(ev.stage)} · 完成 · ${hm(ev.t)}`);
      if (ev.status === "paused") return "";
      return sysline(ev, ev.status === "failed" ? "err" : "");
    case "gate": {
      const live = R.st && R.st.status === "paused" && R.st.waiting_after === ev.stage;
      return `<div class="syscard gold"><div class="row">${I.flag}<b>${esc(stageLabel(ev.stage))} 完成，等你批准</b><span class="muted">${hm(ev.t)}</span>
        ${live ? `<span class="grow" style="flex:1"></span><button class="btn sm" data-act="open-spec">改规格卡</button><button class="btn sm dark" data-act="approve">批准继续</button>` : `<span class="muted">· 已放行</span>`}</div></div>`;
    }
    case "report":
      return `<div class="syscard"><div class="row">${I.doc}<b>${esc(ev.text)}</b><span class="muted">${hm(ev.t)}</span><span style="flex:1"></span>
        <a class="btn sm" href="#/r/${esc(R.id)}/report">查看报告</a><button class="btn sm" data-act="pdf">下载 PDF</button></div></div>`;
    case "checks": return `<div class="syscard"><div class="row">${I.check}<span>${inl(ev.text)}</span></div></div>`;
    case "done": return divider(`研究完成 · 报告已定稿 · ${hm(ev.t)}`);
    case "stopped": case "cancelled": return divider(`${ev.text || "已被你停止"} · ${hm(ev.t)}`);
    case "interrupted": return divider(`服务重启，运行中断 · ${hm(ev.t)}`);
    case "run_created": case "resume": return divider(`${ev.text} · ${dt(ev.t)}`);
    case "blocked": {
      const roles = (ev.blocked && ev.blocked.roles) || [];
      return `<div class="syscard amber"><div class="row">${I.alert}<b>${esc(ev.text || "岗位不可用，研究暂停")}</b></div>
        ${roles.length ? `<div class="row muted">${roles.map((r) => `${esc(pos(r.role).name)}：${esc(r.provider || "未安排")}`).join("　")}</div>` : ""}</div>`;
    }
    case "task": {
      const ids = ev.tasks || (ev.task ? [ev.task] : []);
      const list = ids.map((id) => R.tasks.find((t) => t.id === id)).filter(Boolean);
      const pending = list.filter((t) => t.status === "proposed");
      return `<div class="syscard"><div class="row">${I.bolt}<span>${inl(ev.text || "")}</span><span class="muted">${hm(ev.t)}</span>
        ${pending.length ? `<span style="flex:1"></span><a class="btn sm dark" href="#/r/${esc(R.id)}/tasks">去批准（${pending.length}）</a>` : ""}</div></div>`;
    }
    case "finding": {
      const by = ev.who === "user" ? "你" : pos(ev.who).name;
      const lv = ev.level === "blocking" ? "blocking" : "advisory";
      return `<div class="syscard fcard" data-act="fcard"><div class="row"><span class="lv ${lv}">${lv === "blocking" ? "阻断" : "建议"}</span><b class="mono">${esc(ev.fid || "")}</b>
        <span class="muted">${esc(by)}${ev.claim_id ? ` 对 <span class="cchip" data-claim="${esc(ev.claim_id)}">${esc(ev.claim_id)}</span>` : ""} 提出异议</span>
        <span class="muted" style="margin-left:auto">${hm(ev.t)}</span></div><div class="ft">${inl(ev.text || "")}</div></div>`;
    }
    case "decision":
      // Approving or rejecting a task also posts a task card with the same words; show that card only.
      if (/^已(批准|拒绝)：/.test(ev.text || "")) return "";
      return sysline({ ...ev, text: `${ev.decision ? ev.decision + " · " : ""}${ev.text || ""}` });
    case "error": {
      // A stop is the user's own action, not a failure: show it quietly and say whose reply was stopped.
      const who = S.meta && S.meta.positions && S.meta.positions[base(ev.who)] ? pos(ev.who).name : "";
      if (ev.text === "已被你停止") return sysline({ ...ev, text: `${who ? who + "的回答" : "这项工作"}已被你停止` });
      return sysline({ ...ev, text: who ? `${who}：${ev.text || ""}` : ev.text }, "err");
    }
    case "warning": return sysline(ev, "warn");
    case "spec": return `<div class="sysline"><span>${inl(ev.text || "规格卡已生成")} · <a href="#" data-act="open-spec" style="color:var(--blue)">看规格卡</a></span><span class="tm">${hm(ev.t)}</span></div>`;
    default: return ev.text ? sysline(ev) : "";
  }
}

// ---------------------------------------------------------------------------------------- composer
function mentionables() {
  const ch = channels().find((x) => x.id === R.chan);
  const members = ch && ch.members && R.chan !== "all" ? ch.members : Object.keys((S.meta && S.meta.positions) || {});
  const list = members.filter((id) => id !== "commander").map((id) => ({ id, name: pos(id).name, en: pos(id).en || "" }));
  return [{ id: "*", name: "全员", en: R.chan === "all" ? "每个岗位一句话" : "频道内所有人" }, ...list];
}

function parseMentions(text) {
  const out = [];
  const list = mentionables();
  for (const m of text.matchAll(/@([^\s@，,。:：]+)/g)) {
    const name = m[1];
    const hit = list.find((x) => x.name === name || x.id === name) || list.find((x) => name.startsWith(x.name));
    if (hit && !out.includes(hit.id)) out.push(hit.id);
  }
  return out.includes("*") ? ["*"] : out;
}

function wireComposer() {
  const ta = $("#say");
  if (!ta) return;
  const upd = () => {
    ta.style.height = "auto";
    ta.style.height = Math.min(220, ta.scrollHeight) + "px";
    const to = parseMentions(ta.value);
    const lead = (channels().find((x) => x.id === R.chan) || {}).lead;
    $("#toHint").textContent = to.length ? (to[0] === "*" ? "发给频道内所有人" : "发给 " + to.map((r) => pos(r).name).join("、"))
      : (lead ? `由${pos(lead).name}回答` : "");
    const m = ta.value.slice(0, ta.selectionStart).match(/@([^\s@]*)$/);
    if (m) showMention(m[1]); else hideMention();
  };
  ta.addEventListener("input", upd);
  ta.addEventListener("keydown", (e) => {
    const menu = $("#mention");
    if (menu && !menu.classList.contains("hidden")) {
      const items = $$(".mi", menu);
      let i = items.findIndex((x) => x.classList.contains("on"));
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        i = (i + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        items.forEach((x, k) => x.classList.toggle("on", k === i));
        items[i].scrollIntoView({ block: "nearest" });
        const head = items[i].previousElementSibling; // keep a unit's heading in view above its first row
        if (i === 0) menu.scrollTop = 0;
        else if (head && head.classList.contains("mh")) head.scrollIntoView({ block: "nearest" });
        return;
      }
      if ((e.key === "Enter" || e.key === "Tab") && i >= 0) { e.preventDefault(); pickMention(items[i].dataset.name); return; }
      if (e.key === "Escape") { hideMention(); return; }
    }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ACT.send(); }
  });
  // The pointer moves the highlight too, so Enter picks the row under it rather than an earlier one.
  const menu = $("#mention");
  menu.addEventListener("mousemove", (e) => {
    const it = e.target.closest(".mi");
    if (it && !it.classList.contains("on")) $$(".mi", menu).forEach((x) => x.classList.toggle("on", x === it));
  });
  upd();
}

function showMention(q) {
  const menu = $("#mention");
  const ql = q.toLowerCase();
  // Every matching position is listed (the menu scrolls), grouped under its unit as on the 组织 page.
  const list = mentionables().filter((x) => !q || x.name.includes(q) || x.id.includes(ql) || x.en.toLowerCase().includes(ql));
  if (!list.length) return hideMention();
  const holders = (R.st && R.st.holders) || {};
  const unit = {};
  for (const u of (S.meta && S.meta.units) || []) for (const p of u.positions) unit[p] = u.name;
  let group = null;
  menu.innerHTML = list.map((x, k) => {
    const h = holders[x.id] || {};
    const g = x.id === "*" ? group : unit[x.id] || "其他";
    const head = g !== group ? `<div class="mh">${esc(g)}</div>` : "";
    group = g;
    return `${head}<div class="mi ${k === 0 ? "on" : ""}" data-act="mention-pick" data-name="${esc(x.name)}">
    ${x.id === "*" ? orb("sun", 20) : orb(h.vendor || "other", 20)}<span>${esc(x.name)}</span><span class="m">${esc(x.id === "*" ? x.en : h.label || x.en)}</span></div>`;
  }).join("");
  menu.scrollTop = 0;
  menu.classList.remove("hidden");
}
function hideMention() { const m = $("#mention"); if (m) m.classList.add("hidden"); }
function pickMention(name) {
  const ta = $("#say");
  const pre = ta.value.slice(0, ta.selectionStart).replace(/@([^\s@]*)$/, `@${name} `);
  ta.value = pre + ta.value.slice(ta.selectionStart);
  ta.focus();
  ta.selectionStart = ta.selectionEnd = pre.length;
  hideMention();
  ta.dispatchEvent(new Event("input"));
}

// ======================================================================================== right panel
function renderRight() {
  const el = $("#rpanel");
  if (!el || !R.st) return;
  const scroll = el.scrollTop;
  // A refresh while the run waits at a gate keeps what you have typed into the spec card, and the cursor.
  const typed = {};
  $$("[data-spec][data-dirty]", el).forEach((x) => { typed[x.dataset.spec] = x.value; });
  const act = document.activeElement;
  const focus = act && el.contains(act) && act.dataset.spec ? [act.dataset.spec, act.selectionStart, act.selectionEnd] : null;
  el.innerHTML = vchips() + stagesHtml() + specAcc() + findingsAcc() + teamAcc();
  for (const [k, v] of Object.entries(typed)) {
    const x = el.querySelector(`[data-spec="${k}"]`);
    if (x) { x.value = v; x.dataset.dirty = "1"; }
  }
  if (focus) {
    const x = el.querySelector(`[data-spec="${focus[0]}"]`);
    if (x) { x.focus(); try { x.setSelectionRange(focus[1], focus[2]); } catch { /* not a text field */ } }
  }
  el.scrollTop = scroll;
}
document.addEventListener("input", (e) => { if (e.target.dataset && e.target.dataset.spec) e.target.dataset.dirty = "1"; });

function openFindings() {
  if (R.findings && R.findings.findings) return R.findings;
  // fallback for servers without /findings: flatten objections from the claims ledger
  const list = [];
  for (const c of R.claims || []) {
    for (const o of c.objections || []) {
      const level = o.level || (o.severity === "致命" || (o.severity === "重要" && c.importance === "决定性") ? "blocking" : "advisory");
      const status = o.ruling === "成立" ? "upheld" : o.ruling === "驳回" ? "dismissed" : o.status === "answered" ? "answered" : "open";
      list.push({ fid: o.fid || o.id, id: o.id, claim_id: c.id, claim_text: c.revised_text || c.text, claim_role: c.role, by: o.by, level,
        severity: o.severity, kind: o.kind, text: o.text, status, response: o.response, stance: o.stance, ruling: o.ruling, ruling_note: o.ruling_note, t: o.t });
    }
  }
  const open = { blocking: 0, advisory: 0 };
  list.forEach((f) => { if (f.status === "open" || f.status === "answered") open[f.level]++; });
  return { findings: list, open };
}

function vchips() {
  const counts = {};
  const src = R.tasks.length ? R.tasks.map((t) => t.vendor || vendorOf(t.model)) : Object.values(R.st.roster || {}).map((r) => vendorOf(r.family === "openai" ? "gpt" : r.family === "anthropic" ? "claude" : r.model));
  src.forEach((v) => { counts[v] = (counts[v] || 0) + 1; });
  const f = openFindings();
  return `<div class="vchips">${Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([v, n]) => `<span class="vchip" title="这项研究里由 ${esc(VEND[v] || v)} 完成的任务数"><i class="vcol-${esc(v)}"></i>${esc(VEND[v] || v)} ${n}</span>`).join("")}
    ${f.open.blocking ? `<span class="vchip blk">${f.open.blocking} 条阻断</span>` : ""}${f.open.advisory ? `<span class="vchip adv">${f.open.advisory} 条建议</span>` : ""}</div>`;
}

function stageSummary(stageId) {
  let last = null;
  for (const ev of R.events) {
    if (ev.kind !== "post") continue;
    if (pos(ev.who).stage === stageId && !/~/.test(ev.who)) last = ev;
  }
  return last && last.text && !/ 完成$/.test(last.text) ? plain(last.text) : null;
}

function stageVendors(stageId) {
  const vs = new Set();
  R.tasks.filter((t) => t.stage === stageId && t.origin === "pipeline").forEach((t) => vs.add(t.vendor || vendorOf(t.model)));
  if (!vs.size) {
    const holders = R.st.holders || {};
    Object.entries(holders).forEach(([role, h]) => { if (pos(role).stage === stageId) vs.add(h.vendor || "other"); });
  }
  return [...vs];
}

function stagesHtml() {
  const st = R.st;
  const list = stages();
  const status = (id) => (st.stages[id] && st.stages[id].status) || "pending";
  let curIdx = list.findIndex((s) => ["running", "paused", "failed"].includes(status(s.id)));
  if (curIdx < 0 && ["blocked", "stopped", "cancelled", "interrupted", "queued"].includes(st.status)) curIdx = list.findIndex((s) => status(s.id) !== "done");
  const cards = [];
  const later = [];
  list.forEach((s, i) => {
    const stt = status(s.id);
    const isCur = i === curIdx;
    if (curIdx >= 0 && i > curIdx && !R.stagesMore) { later.push(s); return; }
    const vend = stageVendors(s.id);
    const working = R.tasks.filter((t) => t.stage === s.id && t.status === "working").map((t) => t.title).filter(Boolean);
    let desc = s.desc;
    if (isCur && working.length) desc = working.join("；");
    else if (stt === "done") desc = stageSummary(s.id) || s.desc;
    let badge = "", cls = "pending";
    if (stt === "done") { cls = "done"; }
    if (isCur) {
      cls = "cur";
      if (st.status === "paused") badge = `<span class="st wait">等你批准</span>`;
      else if (st.status === "blocked") { badge = `<span class="st blk">被卡住</span>`; cls = "cur blocked"; }
      else if (stt === "failed" || st.status === "failed") { badge = `<span class="st fail">失败</span>`; cls = "failed"; }
      else if (["stopped", "cancelled", "interrupted"].includes(st.status)) badge = `<span class="st blk">${esc(STATUS_ZH[st.status])}</span>`;
      else badge = `<span class="st run">进行中</span>`;
    }
    const acts = isCur && st.status === "paused" ? `<div class="acts"><button class="btn sm dark" data-act="approve">批准继续</button><button class="btn sm" data-act="open-spec">改规格卡</button></div>`
      : isCur && st.status === "blocked" ? `<div class="acts"><a class="btn sm" href="#/org">打开组织</a><button class="btn sm dark" data-act="run-resume">继续</button></div>` : "";
    cards.push(`<div class="stg ${cls}">
      <div class="h"><span class="no">${stt === "done" && !isCur ? "✓" : i + 1}</span><span class="nm">${esc(s.name)}</span><span class="zh">${esc(s.zh || "")}</span>
        <span class="r">${badge}<span class="orbs">${vend.map((v) => orb(v)).join("")}</span></span></div>
      <div class="d">${esc(desc || "")}</div>${acts}</div>`);
  });
  let html = cards.join(`<div class="stg-arrow">${I.arrowD}</div>`);
  if (later.length) {
    html += `<div class="stg-arrow">${I.arrowD}</div><button class="stg-more" data-act="stages-more">${I.chevR}<span>${later.length} 个后续步骤</span><span class="ds">${later.map(() => "<i></i>").join("")}</span></button>`;
  } else if (R.stagesMore && curIdx >= 0) {
    html += `<div style="text-align:center;margin-top:6px"><button class="btn xs" data-act="stages-more">收起后续步骤</button></div>`;
  }
  return `<div class="stages">${html}</div>`;
}

function acc(key, title, count, body) {
  return `<div class="acc ${R.acc[key] ? "open" : ""}" data-acc="${key}">
    <button class="ah" data-act="acc" data-k="${key}"><span class="t">${title}</span><span class="c">${count}</span>${I.chevD}</button>
    <div class="ab">${body}</div></div>`;
}

const EDIT_FIELDS = [
  ["question", "你最关心的问题", "textarea"], ["horizon", "期限", "input"], ["peers", "同业（逗号分隔）", "list"],
  ["rf", "无风险利率 %", "input"], ["key_questions", "关键问题（一行一个）", "lines"], ["position", "你的持仓", "input"],
  ["debate_rounds", "多空辩论轮数", "input"], ["risk_rounds", "风控辩论轮数", "input"], ["notes", "备注", "textarea"],
];

function specAcc() {
  const s = R.st.spec || {};
  const editable = R.st.status === "paused";
  let body;
  if (editable) {
    body = `<div class="hint" style="margin-bottom:8px">研究停在闸门上，现在改的内容会用于后面的阶段。</div><div class="spec">` +
      EDIT_FIELDS.map(([k, label, kind]) => {
        let v = s[k];
        if (kind === "list") v = (v || []).join(", ");
        if (kind === "lines") v = (v || []).join("\n");
        const inp = kind === "textarea" || kind === "lines" ? `<textarea data-spec="${k}">${esc(v ?? "")}</textarea>` : `<input data-spec="${k}" value="${esc(v ?? "")}">`;
        return `<div class="f"><div class="k">${label}</div><div class="v">${inp}</div></div>`;
      }).join("") + `</div><div style="display:flex;gap:8px;margin-top:10px"><button class="btn sm dark" data-act="spec-save">保存并继续</button></div>`;
  } else {
    const rows = [
      ["问题", s.question], ["标的", [s.name, s.symbol, s.market_zh, s.currency].filter(Boolean).join(" · ")],
      ["期限", s.horizon], ["估值方法", s.valuation_method ? `${s.valuation_method}${s.method_reason ? `：${s.method_reason}` : ""}` : null],
      ["同业", (s.peers || []).join("、")], ["无风险利率", s.rf !== undefined && s.rf !== null ? `${s.rf}%${s.rf_source ? `[${s.rf_source}]` : ""}` : null],
      ["基准", s.benchmark_zh || s.benchmark], ["辩论轮数", s.debate_rounds ? `多空 ${s.debate_rounds} 轮 · 风控 ${s.risk_rounds || "—"} 轮` : null],
      ["你的持仓", s.position], ["备注", s.notes],
    ].filter(([, v]) => v);
    const kq = (s.key_questions || []).length ? `<div class="f"><div class="k">关键问题</div><div class="v"><ul>${s.key_questions.map((q) => `<li>${inl(q)}</li>`).join("")}</ul></div></div>` : "";
    body = rows.length ? `<div class="spec">${rows.map(([k, v]) => `<div class="f"><div class="k">${k}</div><div class="v">${inl(String(v))}</div></div>`).join("")}${kq}</div>`
      : `<div class="hint">研究总监立题时会在这里写下问题、标的、同业、方法和要查的外部事实。</div>`;
  }
  return acc("spec", "规格卡", editable ? "可编辑" : "", body);
}

function findingsAcc() {
  const f = openFindings();
  const all = f.findings || [];
  const list = R.fFilter === "open" ? all.filter((x) => x.status === "open" || x.status === "answered") : all;
  const STZ = { open: "未回应", answered: "待裁决", upheld: "成立", dismissed: "驳回" };
  const items = list.slice().reverse().map((x) => `
    <div class="fd" data-act="fd-toggle">
      <div class="fh"><span class="lv ${esc(x.level)}">${x.level === "blocking" ? "阻断" : "建议"}</span><span class="fid">${esc(x.fid || "")}</span><span class="fst ${esc(x.status)}">${STZ[x.status] || x.status}</span></div>
      <div class="ft">${inl(x.text || "")}</div>
      <div class="fb2">${esc(x.by || "")} → <span class="cchip" data-claim="${esc(x.claim_id)}">${esc(x.claim_id)}</span></div>
      <div class="fx"><div class="l">针对的结论</div><div>${inl(x.claim_text || "")}</div>
        ${x.response ? `<div class="l">作者回应（${esc(x.stance || "")}）</div><div>${inl(x.response)}</div>` : ""}
        ${x.ruling ? `<div class="l">${/^投委会主席/.test(x.ruling_note || "") ? "你的裁决" : "复核员裁决"}：${esc(x.ruling)}</div><div>${inl(x.ruling_note || "")}</div>` : ruleButtons(x)}</div>
    </div>`).join("");
  const openN = (f.open.blocking || 0) + (f.open.advisory || 0);
  const body = `<div class="ftabs"><button class="${R.fFilter === "open" ? "on" : ""}" data-act="ffilter" data-f="open">未解决 ${openN}</button><button class="${R.fFilter === "all" ? "on" : ""}" data-act="ffilter" data-f="all">全部 ${all.length}</button>
      <span style="flex:1"></span><a class="btn xs" href="#/r/${esc(R.id)}/claims">全部结论</a></div>
    ${items || `<div class="hint">${R.fFilter === "open" ? "没有未解决的异议。" : "还没有异议。复核员和挑战者在 Verify 阶段提出；你也可以在“结论”里对任何一条提异议。"}</div>`}`;
  return acc("findings", "结论与异议", openN ? `${openN} 条未解决` : `${all.length} 条`, body);
}

function teamAcc() {
  const holders = R.st.holders || {};
  const units = (S.meta && S.meta.units) || [];
  const roster = R.st.roster || {};
  const body = units.map((u) => `<div class="u">${esc(u.name)}</div>` + u.positions.map((id) => {
    const h = holders[id];
    const used = Object.values(roster).find((r) => r.role === id);
    const label = h ? h.label : used ? used.model : "—";
    const vendor = h ? h.vendor : used ? vendorOf(used.model) : "other";
    const unset = h && !h.provider;  // no model chosen for the position yet
    const bad = h && !unset && h.available === false;
    return `<div class="p">${orb(vendor, 20, bad || unset ? "off" : "")}<span>${esc(pos(id).name)}</span><span class="l ${bad || unset ? "bad" : ""}">${esc(unset ? "未安排" : label)}${bad ? " · 不可用" : ""}</span></div>`;
  }).join("")).join("") || `<div class="hint">组织信息还没加载。</div>`;
  return acc("team", "团队结构", Object.keys(holders).length ? `${Object.keys(holders).length} 个岗位` : "", `<div class="team">${body}</div><div style="margin-top:10px"><a class="btn xs" href="#/org">在组织页换人</a></div>`);
}

// ======================================================================================== tasks board
function renderTasks(c) {
  const chatTasks = R.tasks.filter((t) => t.origin !== "pipeline");
  const pipe = R.tasks.filter((t) => t.origin === "pipeline");
  const filt = R.taskFilter || (chatTasks.length ? "chat" : "pipeline");
  const list = filt === "all" ? R.tasks : filt === "chat" ? chatTasks : pipe;
  const cols = [
    ["proposed", "待你批准", (t) => t.status === "proposed"],
    ["running", "进行中", (t) => ["queued", "working"].includes(t.status)],
    ["done", "已完成", (t) => t.status === "done"],
    ["other", "失败 · 停止 · 拒绝", (t) => ["failed", "stopped", "rejected"].includes(t.status)],
  ];
  const doneChat = chatTasks.filter((t) => t.status === "done" && t.kind !== "review");
  c.innerHTML = `<div class="pad cq">
    <div class="toolbar">
      <div class="seg"><button class="${filt === "chat" ? "on" : ""}" data-act="tfilter" data-f="chat">讨论任务 ${chatTasks.length}</button><button class="${filt === "pipeline" ? "on" : ""}" data-act="tfilter" data-f="pipeline">流水线 ${pipe.length}</button><button class="${filt === "all" ? "on" : ""}" data-act="tfilter" data-f="all">全部</button></div>
      <div class="grow"></div>
      <button class="btn sm" data-act="task-new">${I.plus}派任务</button>
      <button class="btn sm dark" data-act="revise" ${doneChat.length ? "" : "disabled"} title="让组合经理吸收已完成、已复核的讨论任务，修订决策并重建报告">并入报告</button>
    </div>
    ${R.tasks.length ? `<div class="board">${cols.map(([k, name, fn]) => {
      const items = list.filter(fn);
      return `<div class="col"><div class="ch"><span>${name}</span><span class="n">${items.length}</span></div>${items.map(taskCard).join("")}</div>`;
    }).join("")}</div>` : `<div class="empty">这项研究还没有任务记录。${R.st.status === "done" ? "在团队房间里讨论，然后点“讨论转任务”，或者直接派任务。" : ""}</div>`}
  </div>`;
}

function taskCard(t) {
  const p = pos(t.owner);
  const KIND = { pipeline: "流水线", analysis: "分析", compute: "计算", review: "复核" };
  const RVZ = { passed: "复核通过", objected: "有异议", pending: "待复核", failed: "复核失败", stopped: "复核已停止" };
  const open = R.expanded.has("t:" + t.id);
  return `<div class="tcard">
    <div class="th"><span class="tid">${esc(t.id)}</span><span class="kind ${esc(t.kind)}">${KIND[t.kind] || esc(t.kind)}</span>
      ${t.review && RVZ[t.review.status] ? `<span class="rv ${esc(t.review.status)}">${RVZ[t.review.status]}</span>` : ""}</div>
    <div class="tt">${esc(t.title || p.name)}</div>
    <div class="tm2">${orb(t.vendor || vendorOf(t.model), 16)}<span>${esc(p.name)}</span>${t.model ? `<span>· ${esc(t.model)}</span>` : ""}${t.seconds ? `<span>· ${t.seconds}s</span>` : ""}${(t.claims || []).length ? `<span>· ${(t.claims || []).length} 条结论</span>` : ""}</div>
    ${t.status === "proposed" ? `<div class="ta"><button class="btn xs dark" data-act="task-approve" data-id="${esc(t.id)}">批准</button><button class="btn xs" data-act="task-reject" data-id="${esc(t.id)}">不做</button></div>` : ""}
    ${t.status === "failed" && t.error ? `<div class="tm2" style="color:var(--red)">${esc(String(t.error).slice(0, 160))}</div>` : ""}
    ${t.status === "done" && t.review && ["failed", "stopped"].includes(t.review.status) ? `<div class="ta"><button class="btn xs" data-act="task-rereview" data-id="${esc(t.id)}">重新复核</button></div>` : ""}
    ${t.result_md || t.detail ? `<div class="ta"><button class="btn xs" data-act="task-open" data-id="${esc(t.id)}">${open ? "收起" : t.result_md ? "看结果" : "看说明"}</button></div>` : ""}
    ${open ? `<div class="res">${t.detail ? `<div class="muted" style="font-size:12.5px">任务说明</div>${md(t.detail)}` : ""}${t.result_md ? `<div class="muted" style="font-size:12.5px;margin-top:6px">结果</div>${md(t.result_md)}` : ""}</div>` : ""}
  </div>`;
}

// ======================================================================================== claims
const CLAIM_ST = { open: "未受质疑", challenged: "受质疑", defended: "已辩护", upheld: "异议成立", revised: "已修订", superseded: "已被取代" };
const CF = [["all", "全部"], ["decisive", "决定性"], ["contested", "有异议"], ["failed", "检查未过"], ["revised", "已修订/成立"]];

/** A finished run whose report waits for rulings on blocking objections. Counts come from the live findings. */
function holdBanner() {
  const st = R.st || {};
  if (st.status !== "done" || !st.report_hold) return "";
  const left = (openFindings().findings || []).filter((x) => x.level === "blocking" && (x.status === "open" || x.status === "answered")).map((x) => x.fid || x.id);
  const text = left.length
    ? `${left.length} 条阻断异议还没有裁决（${esc(left.slice(0, 6).join("、"))}${left.length > 6 ? "…" : ""}）。在结论里逐条裁决后定稿，或让复核员重新复核。`
    : "阻断异议都已裁决，可以定稿了。定稿只重新生成报告，不调用模型。";
  return `<div class="hold"><div class="ht"><b>报告停在初稿</b>：${text}</div><div class="ha">
    ${R.tab !== "claims" && left.length ? `<a class="btn sm" href="#/r/${esc(R.id)}/claims">去裁决</a>` : ""}
    ${left.length ? `<button class="btn sm" data-act="reverify">重新复核</button>` : ""}
    <button class="btn sm dark" data-act="finalize" ${left.length ? 'disabled title="先裁决全部阻断异议"' : ""}>定稿</button></div></div>`;
}

/** 成立 / 驳回 buttons for an objection nobody has ruled on, once the run has finished. */
function ruleButtons(o) {
  if (!R.st || R.st.status !== "done" || o.ruling) return "";
  const id = esc(o.fid || o.id);
  return `<div class="rule"><span class="muted">你来裁决：</span><button class="btn xs" data-act="rule" data-oid="${id}" data-r="成立">成立</button><button class="btn xs" data-act="rule" data-oid="${id}" data-r="驳回">驳回</button></div>`;
}

async function renderClaims(c) {
  if (!R.claims) {
    c.innerHTML = `<div class="pad"><div class="empty">读取中…</div></div>`;
    const id = R.id;
    const claims = (await api(`/api/runs/${id}/claims`)).claims;
    if (R.id !== id) return;
    R.claims = claims;
    if (R.tab !== "claims") return; // you moved to another tab meanwhile
  }
  const f = R.claimFilter;
  const list = R.claims.filter((x) => f === "all" || (f === "decisive" && x.importance === "决定性") || (f === "contested" && (x.objections || []).length)
    || (f === "failed" && (x.checks || []).some((k) => !k.ok)) || (f === "revised" && ["upheld", "revised"].includes(x.status)));
  c.innerHTML = `<div class="pad">${holdBanner()}
    <div class="toolbar"><div class="seg">${CF.map(([k, t]) => `<button class="${f === k ? "on" : ""}" data-act="cfilter" data-f="${k}">${t}</button>`).join("")}</div>
      <div class="grow"></div><span class="muted">${list.length} / ${R.claims.length} 条</span></div>
    ${list.map(claimHtml).join("") || `<div class="empty">没有符合条件的结论。</div>`}</div>`;
}

function claimHtml(x) {
  const checks = (x.checks || []).map((k) => `<div><span class="${k.ok ? "ok" : "no"}">${k.ok ? "✓" : "✗"}</span> ${esc(k.detail)}</div>`).join("");
  const objs = (x.objections || []).map((o) => `<div class="obj"><b>${esc(o.fid || o.id)}</b> ${esc(o.by)}（${esc(o.severity)}${o.level ? " · " + (o.level === "blocking" ? "阻断" : "建议") : ""}）：${inl(o.text)}
    ${o.response ? `<div class="muted" style="margin-top:4px">回应（${esc(o.stance || "")}）：${inl(o.response)}</div>` : ""}
    ${o.ruling ? `<div class="muted">裁决：${esc(o.ruling)} ${inl(o.ruling_note || "")}</div>` : ruleButtons(o)}</div>`).join("");
  return `<div class="claim" id="claim-${esc(x.id)}">
    <div class="chd"><span class="mono">${esc(x.id)}</span><span>${esc(pos(x.role).name)}</span><span class="tagx">${esc(x.tag)}</span><span class="tagx k-${esc(x.importance)}">${esc(x.importance)}</span>
      <span class="cst">${esc(CLAIM_ST[x.status] || x.status)}</span><span style="flex:1"></span><button class="btn xs" data-act="object" data-id="${esc(x.id)}">提异议</button></div>
    <div class="ctx">${inl(x.revised_text ? `${x.revised_text}` : x.text)}${x.revised_text ? `<div class="muted" style="font-size:13px;margin-top:4px">原结论：${inl(x.text)}</div>` : ""}</div>
    ${checks ? `<div class="chk">${checks}</div>` : ""}${objs}</div>`;
}

// ======================================================================================== report
const reportKey = () => JSON.stringify((R.st && R.st.report) || {});

async function renderReport(c) {
  const st = R.st;
  if (!st.report || !st.report.html) {
    c.innerHTML = `<div class="pad"><div class="empty">报告还没生成。Build 阶段结束时会出初稿，Verify 之后定稿。</div></div>`;
    return;
  }
  const ck = st.checks || {};
  const cov = st.coverage || {};
  const ob = (st.result && st.result.objections) || {};
  const rating = st.result && st.result.rating;
  c.innerHTML = `<div class="pad">${holdBanner()}
    <div class="toolbar">
      ${rating ? `<span class="rating">${esc(rating)}<small>${esc(st.result.rating_en || "")}</small></span><span class="muted">${esc(fairText(st.result.fair_value, " 元"))}</span>` : ""}
      <span class="muted">${st.report.final ? "定稿" : st.report_hold ? "初稿 · 等待裁决" : "初稿"}${st.report.pages ? ` · ${st.report.pages} 页` : ""}</span>
      <div class="grow"></div>
      <button class="btn sm" data-act="report-window">${I.ext}新窗口打开</button><button class="btn sm dark" data-act="pdf">${I.pdf}下载 PDF</button>
    </div>
    <div class="stats">
      <div class="stat"><div class="v">${ck.numbers ? `${ck.numbers_found}/${ck.numbers}` : "—"}</div><div class="k">引用的数字在来源中找到</div></div>
      <div class="stat"><div class="v">${ck.calcs ? `${ck.calcs_ok}/${ck.calcs}` : "—"}</div><div class="k">算式复算一致</div></div>
      <div class="stat"><div class="v">${cov.share !== undefined ? pct(cov.share) : "—"}</div><div class="k">正文数字带来源标记</div></div>
      <div class="stat"><div class="v">${ob.total ?? "—"}</div><div class="k">异议 · 成立 ${ob.upheld ?? 0} · 驳回 ${ob.dismissed ?? 0}${st.independent_review === false ? " · 复核不独立" : ""}</div></div>
    </div>
    <iframe class="report-frame" id="repFrame" title="研究报告" sandbox="allow-popups allow-popups-to-escape-sandbox"></iframe></div>`;
  const key = reportKey();
  if (!R.report || R.report.key !== key) {
    const id = R.id;
    const html = await (await api(`/api/runs/${id}/report.html`)).text();
    if (R.id !== id) return;
    R.report = { key, html };
  }
  const fr = $("#repFrame");
  if (fr) fr.srcdoc = R.report.html;
}

// ======================================================================================== sources
async function renderSources(c) {
  if (!R.sources) {
    c.innerHTML = `<div class="pad"><div class="empty">读取中…</div></div>`;
    const id = R.id;
    const sources = await loadSources(id);
    if (R.id !== id) return;
    R.sources = sources;
    if (R.tab !== "sources") return;
  }
  const q = R.srcQuery.toLowerCase();
  const list = R.sources.filter((s) => !q || `${s.id} ${s.title} ${s.origin} ${s.kind}`.toLowerCase().includes(q));
  c.innerHTML = `<div class="pad">
    <div class="toolbar"><div class="search">${I.search}<input id="srcQ" placeholder="搜索来源标题" value="${esc(R.srcQuery)}"></div><div class="grow"></div><span class="muted">${R.sources.length} 份来源 · 数据 ${R.sources.filter((s) => s.kind === "数据").length} · 计算 ${R.sources.filter((s) => s.kind === "计算").length} · 网络 ${R.sources.filter((s) => s.kind === "网络").length}</span></div>
    <div class="srcs"><div class="srclist">${list.map((s) => `<div class="s ${R.srcSel === s.id ? "on" : ""}" data-act="src" data-id="${esc(s.id)}"><span class="sid">${esc(s.id)}</span><div><div>${esc(s.title)}</div><div class="o">${esc(s.kind)} · ${esc(s.origin || "")} · ${esc(s.as_of || "")}</div></div></div>`).join("")}</div>
      <div class="srcview" id="srcView"><div class="muted">选一份来源查看原文。正文里的 <sup class="mk src"><span>S3</span></sup> 也可以直接点。</div></div></div></div>`;
  $("#srcQ").addEventListener("input", (e) => {
    R.srcQuery = e.target.value;
    const pos0 = e.target.selectionStart;
    renderSources(c).then(() => { const i = $("#srcQ"); i.focus(); i.selectionStart = i.selectionEnd = pos0; });
  });
  if (R.srcSel) showSource(R.srcSel);
}

async function showSource(sid) {
  R.srcSel = sid;
  $$(".srclist .s").forEach((x) => x.classList.toggle("on", x.dataset.id === sid));
  const v = $("#srcView");
  if (!v) return;
  v.innerHTML = `<div class="muted">读取中…</div>`;
  const s = await api(`/api/runs/${R.id}/sources/${sid}`);
  v.innerHTML = `<div style="display:flex;gap:10px;align-items:baseline"><span class="mono">${esc(s.id)}</span><b>${esc(srcTitle(s.title))}</b></div>
    <div class="muted" style="font-size:13px;margin-top:4px">${esc(s.kind)} · ${esc(s.origin || "")} · ${esc(s.as_of || "")}${webUrl(s.url) ? ` · <a href="${esc(webUrl(s.url))}" target="_blank" rel="noopener noreferrer" style="color:var(--blue)">原文链接</a>` : s.url ? ` · <span class="mono">${esc(String(s.url).slice(0, 80))}</span>` : ""}</div>
    <pre>${esc(s.text || "（没有正文）")}</pre>`;
}

// ======================================================================================== actions
ACT.chan = (el) => { R.chan = el.dataset.c; renderRoom($("#center")); };
ACT.mode = (el) => { R.mode = el.dataset.m; $$(".composer .seg button").forEach((b) => b.classList.toggle("on", b.dataset.m === R.mode)); };
ACT["mention-open"] = () => { const ta = $("#say"); ta.focus(); const p = ta.selectionStart; ta.value = ta.value.slice(0, p) + "@" + ta.value.slice(p); ta.selectionStart = ta.selectionEnd = p + 1; ta.dispatchEvent(new Event("input")); };
ACT["mention-pick"] = (el) => pickMention(el.dataset.name);
ACT.send = async () => {
  const ta = $("#say");
  const text = (ta && ta.value || "").trim();
  if (!text || !R.id) return;
  const to = parseMentions(text);
  $("#sendBtn").disabled = true;
  try {
    const r = await tryApi(`/api/runs/${R.id}/chat`, { method: "POST", body: { text, channel: R.chan, to, mode: R.mode } });
    if (!r) { toast("房间对话后端不支持（请更新服务）", true); return; }
    ta.value = "";
    ta.dispatchEvent(new Event("input"));
  } finally { const b = $("#sendBtn"); if (b) b.disabled = false; }
};
ACT["to-tasks"] = async () => {
  const r = await tryApi(`/api/runs/${R.id}/chat/to-tasks`, { method: "POST", body: { channel: R.chan } });
  if (!r) return toast("讨论转任务后端不支持（请更新服务）", true);
  const lead = (channels().find((x) => x.id === R.chan) || {}).lead;
  toast(`已请${lead ? pos(lead).name : "牵头人"}把讨论整理成任务，整理好后在“任务”里批准`);
};
ACT.fcard = (el) => el.classList.toggle("open");
ACT.expand = (el) => {
  const k = el.dataset.seq;
  if (R.expanded.has(k)) R.expanded.delete(k); else R.expanded.add(k);
  const ev = R.events.find((e) => String(e.seq) === k);
  const node = document.querySelector(`.msg[data-seq="${k}"]`);
  if (ev && node) node.outerHTML = renderEvent(ev);
};
ACT.fb = async (el) => {
  const k = el.dataset.seq, v = Number(el.dataset.v);
  const ev = R.events.find((e) => String(e.seq) === k);
  const r = await tryApi(`/api/runs/${R.id}/feedback`, { method: "POST", body: { seq: Number(k), role: ev ? base(ev.who) : null, value: v } });
  if (!r) return toast("反馈后端不支持（请更新服务）", true);
  R.fb[k] = v;
  const node = document.querySelector(`.msg[data-seq="${k}"]`);
  if (ev && node) node.outerHTML = renderEvent(ev);
  toast(v > 0 ? "已记下：有帮助（计入绩效）" : "已记下：没帮助（计入绩效）");
};
ACT["suggest-task"] = async (el) => {
  const ev = R.events.find((e) => String(e.seq) === el.dataset.seq);
  const t = ev && (ev.suggested_tasks || [])[Number(el.dataset.i)];
  if (!t) return;
  const r = await tryApi(`/api/runs/${R.id}/tasks`, { method: "POST", body: { title: t.title, owner: t.owner || base(ev.who), kind: t.kind || "analysis", detail: t.detail || "", approve: false } });
  if (!r) return toast("任务后端不支持（请更新服务）", true);
  toast(`已加入任务 ${r.id || ""}，等你批准`);
  softRefresh(true);
};
// Name the gate this page shows: if the run has moved on, the server refuses rather than approve the next gate.
async function advance(body) {
  try {
    await post(`/api/runs/${R.id}/advance`, { ...body, stage: (R.st && R.st.waiting_after) || null });
    return true;
  } catch (e) {
    if (e.status !== 409) throw e;
    toast(e.message, true);
    softRefresh(true);
    return false;
  }
}
ACT.approve = async () => {
  if (!(await advance({}))) return;
  toast("已批准，继续下一阶段");
  softRefresh(true);
};
ACT["open-spec"] = () => {
  R.acc.spec = true;
  if (!S.rightOpen) { S.rightOpen = true; localStorage.setItem("rd_right", "1"); $("#runv").classList.remove("no-right"); }
  renderRight();
  const el = document.querySelector('[data-acc="spec"]');
  if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
};
ACT["spec-save"] = async () => {
  const patch = {};
  $$("[data-spec]").forEach((el) => {
    const k = el.dataset.spec;
    let v = el.value.trim();
    const kind = (EDIT_FIELDS.find((f) => f[0] === k) || [])[2];
    if (kind === "list") v = v ? v.split(/[,，、\s]+/).filter(Boolean) : [];
    else if (kind === "lines") v = v ? v.split("\n").map((x) => x.trim()).filter(Boolean) : [];
    else if (["rf", "debate_rounds", "risk_rounds"].includes(k)) v = v === "" ? null : Number(v);
    const cur = R.st.spec[k];
    if (JSON.stringify(cur ?? (Array.isArray(v) ? [] : "")) !== JSON.stringify(v ?? (Array.isArray(v) ? [] : ""))) patch[k] = v;
  });
  if (!(await advance({ spec_patch: patch }))) return;
  toast(Object.keys(patch).length ? `规格卡已更新（${Object.keys(patch).length} 项），继续下一阶段` : "已批准，继续下一阶段");
  softRefresh(true);
};
ACT.acc = (el) => { const k = el.dataset.k; R.acc[k] = !R.acc[k]; el.closest(".acc").classList.toggle("open", R.acc[k]); };
ACT["stages-more"] = () => { R.stagesMore = !R.stagesMore; renderRight(); };
ACT.ffilter = (el) => { R.fFilter = el.dataset.f; renderRight(); };
ACT["fd-toggle"] = (el, e) => { if (e.target.closest("[data-claim]")) return; el.classList.toggle("open"); };
ACT["toggle-right"] = () => {
  S.rightOpen = !S.rightOpen;
  localStorage.setItem("rd_right", S.rightOpen ? "1" : "0");
  $("#runv").classList.toggle("no-right", !S.rightOpen);
  renderTop();
};
ACT["run-stop"] = async () => {
  if (!(await confirmBox("停止这项研究？", "正在运行的模型进程会被结束。已完成的岗位不会丢，之后可以从断点继续。", "停止", true))) return;
  const r = await tryApi(`/api/runs/${R.id}/stop`, { method: "POST", body: {} });
  if (!r) await post(`/api/runs/${R.id}/cancel`, {});
  toast("已停止");
  softRefresh(true);
};
ACT["run-resume"] = async () => {
  await post(`/api/runs/${R.id}/resume`, {});
  toast("从断点继续");
  softRefresh(true);
};
ACT.tfilter = (el) => { R.taskFilter = el.dataset.f; renderTasks($("#center")); };
ACT["task-open"] = (el) => { const k = "t:" + el.dataset.id; if (R.expanded.has(k)) R.expanded.delete(k); else R.expanded.add(k); renderTasks($("#center")); };
ACT["task-approve"] = async (el) => {
  const r = await tryApi(`/api/runs/${R.id}/tasks/${el.dataset.id}/approve`, { method: "POST", body: {} });
  if (!r) return toast("任务执行后端不支持（请更新服务）", true);
  toast(`${el.dataset.id} 已批准，开始执行`);
  softRefresh(true);
};
ACT["task-rereview"] = async (el) => {
  await post(`/api/runs/${R.id}/tasks/${el.dataset.id}/review`, {});
  toast(`${el.dataset.id} 已重新交给复核员`);
  softRefresh(true);
};
ACT["task-reject"] = async (el) => {
  const r = await tryApi(`/api/runs/${R.id}/tasks/${el.dataset.id}/reject`, { method: "POST", body: {} });
  if (!r) return toast("后端还不支持", true);
  softRefresh(true);
};
ACT["task-new"] = () => {
  const ids = Object.keys((S.meta && S.meta.positions) || {}).filter((x) => !["commander", "engineer", "reviewer", "challenger"].includes(x));
  dialog(`<h2>派一个任务</h2><div class="sub">任务做完会自动交给复核员审阅。“计算”类任务由执行端（Codex）写代码算，再由负责岗位解读。</div>
    <div class="form">
      <label class="full">任务<input id="tkTitle" placeholder="例如：用 11% 股权成本重算剩余收益估值"></label>
      <label>负责岗位<select id="tkOwner">${ids.map((id) => `<option value="${id}" ${id === "equity" ? "selected" : ""}>${esc(pos(id).name)}</option>`).join("")}</select></label>
      <label>类型<select id="tkKind"><option value="analysis">分析</option><option value="compute">计算（执行端写代码）</option></select></label>
      <label class="full">说明<textarea id="tkDetail" placeholder="要回答什么、用哪些数据、交付什么"></textarea></label>
      <label class="full" style="flex-direction:row;align-items:center;gap:8px"><input type="checkbox" id="tkNow" checked> 直接开始（不进“待批准”）</label>
    </div>
    <div class="acts"><button class="btn" data-act="dlg-close">取消</button><button class="btn dark" data-act="task-create">派出</button></div>`);
};
ACT["task-create"] = async () => {
  const title = $("#tkTitle").value.trim();
  if (!title) return toast("先写任务", true);
  const r = await tryApi(`/api/runs/${R.id}/tasks`, { method: "POST", body: { title, owner: $("#tkOwner").value, kind: $("#tkKind").value, detail: $("#tkDetail").value.trim(), approve: $("#tkNow").checked } });
  closeDialog();
  if (!r) return toast("任务后端不支持（请更新服务）", true);
  toast(`已派出 ${r.id || "任务"}`);
  softRefresh(true);
};
ACT.revise = async () => {
  if (!(await confirmBox("并入报告？", "组合经理会阅读已完成、已复核的讨论任务和未解决的异议，修订最终决策，然后重建报告。这会花几分钟。", "开始修订"))) return;
  const r = await tryApi(`/api/runs/${R.id}/revise`, { method: "POST", body: {} });
  if (!r) return toast("并入报告后端不支持（请更新服务）", true);
  toast("组合经理开始修订");
  softRefresh(true);
};
ACT.cfilter = (el) => { R.claimFilter = el.dataset.f; renderClaims($("#center")); };
ACT.object = (el) => {
  const c = (R.claims || []).find((x) => x.id === el.dataset.id);
  dialog(`<h2>对 ${esc(el.dataset.id)} 提异议</h2><div class="sub">${inl(c ? c.text : "")}</div>
    <div class="form">
      <label class="full">你的异议<textarea id="obText" placeholder="哪里不对、为什么、证据是什么"></textarea></label>
      <label>级别<select id="obLevel"><option value="blocking">阻断：不改就不能定稿</option><option value="advisory" selected>建议：记下，供作者参考</option></select></label>
      <label style="flex-direction:row;align-items:center;gap:8px;margin-top:20px"><input type="checkbox" id="obNow" checked> 已完成的研究：立即让作者回应、复核员裁决</label>
    </div>
    <div class="acts"><button class="btn" data-act="dlg-close">取消</button><button class="btn dark" data-act="object-send" data-id="${esc(el.dataset.id)}">提交异议</button></div>`);
};
ACT["object-send"] = async (el) => {
  const text = $("#obText").value.trim();
  if (!text) return toast("写下异议内容", true);
  const level = $("#obLevel").value;
  await post(`/api/runs/${R.id}/objections`, { claim_id: el.dataset.id, text, severity: level === "blocking" ? "重要" : "次要", level, process_now: $("#obNow").checked });
  closeDialog();
  toast("异议已提交");
  R.claims = null;
  softRefresh(true);
};
ACT.rule = (el) => {
  const oid = el.dataset.oid, r = el.dataset.r;
  dialog(`<h2>裁决 ${esc(oid)}：${esc(r)}</h2>
    <div class="sub">${r === "成立" ? "异议成立：这条结论按异议看待。如果因此要改评级或交易方案，定稿前可以先让组合经理修订。" : "驳回：结论维持原样。"}</div>
    <div class="form"><label class="full">理由（可选，写进报告的核验记录）<textarea id="ruleNote" maxlength="600"></textarea></label></div>
    <div class="acts"><button class="btn" data-act="dlg-close">取消</button><button class="btn dark" data-act="rule-send" data-oid="${esc(oid)}" data-r="${esc(r)}">确认裁决</button></div>`);
};
ACT["rule-send"] = async (el) => {
  const d = await post(`/api/runs/${R.id}/objections/${encodeURIComponent(el.dataset.oid)}/ruling`, { ruling: el.dataset.r, note: $("#ruleNote").value.trim() });
  closeDialog();
  const left = (d.blocking_left || []).length;
  toast(left ? `已裁决，还有 ${left} 条阻断异议` : R.st.report_hold ? "已裁决。阻断异议都处理完了，可以定稿" : "已裁决");
  R.claims = null;
  softRefresh(true);
};
ACT.finalize = async () => {
  await post(`/api/runs/${R.id}/finalize`, {});
  toast("正在生成定稿（不调用模型）");
  softRefresh(true);
};
ACT.reverify = async () => {
  await post(`/api/runs/${R.id}/reverify`, {});
  toast("已开始重新复核：作者回应、复核员裁决");
  softRefresh(true);
};
ACT.src = (el) => showSource(el.dataset.id);
ACT.pdf = async () => {
  const r = await api(`/api/runs/${R.id}/report.pdf`);
  const blob = await r.blob();
  const name = decodeURIComponent((r.headers.get("content-disposition") || "").match(/filename\*?=(?:UTF-8'')?"?([^";]+)/i)?.[1] || "report.pdf");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
};
ACT["report-window"] = async () => {
  const html = R.report ? R.report.html : await (await api(`/api/runs/${R.id}/report.html`)).text();
  const url = URL.createObjectURL(new Blob([html], { type: "text/html" }));
  window.open(url, "_blank", "noopener");
};

// evidence marks and claim chips anywhere in the run view open a popover
document.addEventListener("click", async (e) => {
  const s = e.target.closest("[data-src]");
  const c = e.target.closest("[data-claim]");
  if (!R.id || (!s && !c)) return;
  e.preventDefault();
  if (s) {
    const sid = s.dataset.src;
    const src = await api(`/api/runs/${R.id}/sources/${sid}`).catch(() => null);
    if (!src) return;
    popover(`<div style="display:flex;gap:8px;align-items:baseline"><span class="mono">${esc(src.id)}</span><b>${esc(srcTitle(src.title))}</b></div>
      <div class="muted" style="font-size:12.5px">${esc(src.kind)} · ${esc(src.origin || "")} · ${esc(src.as_of || "")}</div>
      <pre style="white-space:pre-wrap;font:12px/1.55 var(--mono);margin:8px 0 0;max-height:300px;overflow:auto">${esc(String(src.text || "").slice(0, 2400))}</pre>
      <div style="margin-top:8px"><a class="btn xs" href="#/r/${esc(R.id)}/sources" data-act="src-goto" data-id="${esc(sid)}">在来源页打开</a></div>`, s);
  } else {
    if (!R.claims) {
      const id = R.id;
      const claims = (await api(`/api/runs/${id}/claims`)).claims;
      if (R.id !== id) return;
      R.claims = claims;
    }
    const x = R.claims.find((k) => k.id === c.dataset.claim);
    if (!x) return;
    popover(claimHtml(x).replace('class="claim"', 'class="claim" style="border:0;padding:0;margin:0"'), c);
  }
});
ACT["src-goto"] = (el) => { R.srcSel = el.dataset.id; location.hash = `#/r/${R.id}/sources`; };
