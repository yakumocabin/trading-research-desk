// core.js — shared state, API client, formatting, markdown with evidence marks, icons, orbs, dialogs, actions.
import { t, tv, LANG } from "./i18n.js";
export { t, tv, LANG, LANGS, setLang, moneyUnit, currencyOf, SEP, COLON } from "./i18n.js";

export const S = {
  token: localStorage.getItem("rd_token") || "",
  meta: null, hub: null, projects: [], working: [], inbox: { count: 0, items: [] }, quota: null, org: null,
  quotaOpen: localStorage.getItem("rd_quota") === "1",
  rightOpen: localStorage.getItem("rd_right") !== "0",
  route: { name: "", args: [] },
};

export const $ = (s, el = document) => el.querySelector(s);
export const $$ = (s, el = document) => [...el.querySelectorAll(s)];
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// A source's address becomes a link only if it is a web address: never javascript:, data: or file:.
export const webUrl = (u) => (/^https?:\/\//i.test(String(u || "").trim()) ? String(u).trim() : "");
// Older web sources carry the searcher's own numbering ("[S11]") in the title; it is not the run's S#.
export const srcTitle = (t) => String(t || "").replace(/\s*\[S\d+(?:\s*[,，、]\s*S\d+)*\]\s*/g, "").trim();

// ---------------------------------------------------------------------------------------- API
export class ApiError extends Error {
  constructor(status, msg) { super(msg); this.status = status; }
}

export async function api(path, opts = {}) {
  const o = { ...opts, headers: { ...(opts.headers || {}), Authorization: "Bearer " + S.token, "X-Desk-Lang": LANG } };
  if (o.body !== undefined && typeof o.body !== "string") {
    o.body = JSON.stringify(o.body);
    o.headers["Content-Type"] = "application/json";
  }
  const r = await fetch(path, o);
  if (r.status === 401) { askToken(); throw new ApiError(401, t("需要 API 令牌")); }
  if (!r.ok) {
    let d = "";
    try { const j = await r.json(); d = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* not json */ }
    throw new ApiError(r.status, d || r.statusText);
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r;
}
export const post = (p, body = {}) => api(p, { method: "POST", body });
export const put = (p, body = {}) => api(p, { method: "PUT", body });
export const patch = (p, body = {}) => api(p, { method: "PATCH", body });
export const del = (p) => api(p, { method: "DELETE" });

/** Like api(), but a route that does not exist yet (404/405) returns null instead of throwing. */
export async function tryApi(path, opts) {
  try { return await api(path, opts); } catch (e) {
    if (e.status === 404 || e.status === 405) return null;
    throw e;
  }
}

/** Read a server-sent-events endpoint with the bearer token (EventSource cannot send headers). */
export async function streamEvents(path, onEvent, signal) {
  const r = await fetch(path, { headers: { Authorization: "Bearer " + S.token, "X-Desk-Lang": LANG }, signal });
  if (!r.ok || !r.body) throw new ApiError(r.status, "stream failed");
  const rd = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await rd.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let k;
    while ((k = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, k);
      buf = buf.slice(k + 2);
      const line = chunk.split("\n").find((x) => x.startsWith("data: "));
      if (line) {
        try { onEvent(JSON.parse(line.slice(6))); } catch (e) { console.error(e); }
      }
    }
  }
}

export function askToken(why = "") {
  const d = $("#dlg");
  if (d.open && d.dataset.kind === "token") return;
  dialog(`
    <h2>${t("连接 Research Desk")}</h2>
    <div class="sub">${t("用 {bat} 启动研究台时，浏览器会自动连上，不用填这里。", { bat: '<span class="mono">start.bat</span>' })}<br>${t("也可以粘贴研究台自己的访问令牌（rd_ 开头）：它在研究台目录的 {file} 里，只保存在这个浏览器。", { file: '<span class="mono">data\\api_token.txt</span>' })}<br>${t("DeepSeek 等模型的 API 密钥不填在这里：连上以后到左侧「模型来源」页填。")}</div>
    <form class="form" id="tokForm" autocomplete="off">
      <label class="full">${t("访问令牌")}<input id="tokIn" type="password" autocomplete="off" spellcheck="false" data-lpignore="true" data-1p-ignore placeholder="rd_…"></label>
    </form>
    <div class="err" id="tokErr" ${why ? "" : "hidden"}>${esc(why)}</div>
    <div class="acts"><button class="btn dark" data-act="token-save">${t("连接")}</button></div>`, { kind: "token" });
  // Enter used to submit the form as method="dialog", which closed the dialog without saving anything.
  $("#tokForm").addEventListener("submit", (e) => { e.preventDefault(); $("[data-act=token-save]")?.click(); });
  setTimeout(() => $("#tokIn")?.focus(), 30);
}

// ---------------------------------------------------------------------------------------- formatting
export function hm(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? String(iso).slice(11, 16) : d.toTimeString().slice(0, 5);
}
export function md_(iso) { // "12-11"
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? String(iso).slice(5, 10) : `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
export function dt(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d)) return String(iso).slice(5, 16).replace("T", " ");
  const today = new Date().toDateString() === d.toDateString();
  return today ? hm(iso) : `${md_(iso)} ${hm(iso)}`;
}
export function pct(x, digits = 0) { return x === null || x === undefined || isNaN(x) ? "—" : (x * 100).toFixed(digits) + "%"; }
export function num(x, digits = 2) { return x === null || x === undefined || isNaN(x) ? "—" : Number(x).toFixed(digits); }
export function ratingCls(r) {
  r = String(r || "");
  if (/买入|增持|Buy|Overweight/i.test(r)) return "r-buy";
  if (/卖出|减持|Sell|Underweight/i.test(r)) return "r-sell";
  if (/持有|Hold/i.test(r)) return "r-hold";
  return "";
}
// A rating as shown: the model writes it in Chinese (增持) with its English beside it (Overweight).
export function ratingText(r, en) { return (LANG === "en" && en) || r || ""; }
export function fairText(fv, unit = "") {
  if (!fv) return "—";
  if (typeof fv === "object") {
    const lo = fv.low ?? fv.min, hi = fv.high ?? fv.max;
    if (lo !== undefined && hi !== undefined) return `${num(lo)}–${num(hi)}${unit}`;
  }
  return String(fv);
}
// The run statuses as shown (the name is older than the English interface).
export const STATUS_ZH = { queued: t("排队"), running: t("进行中"), paused: t("等你批准"), blocked: t("被卡住"), done: t("完成"),
  failed: t("失败"), stopped: t("已停止"), cancelled: t("已停止"), interrupted: t("已中断") };

// ---------------------------------------------------------------------------------------- roles, vendors
export const VEND = { claude: "Claude", gpt: "GPT", gemini: "Gemini", deepseek: "DeepSeek", qwen: t("通义千问"), kimi: "Kimi", glm: t("智谱"), other: t("其他") };
export const base = (who) => String(who || "").split(/[#~]/)[0];
export function pos(id) {
  const b = base(id);
  return (S.meta && S.meta.positions && S.meta.positions[b]) || { name: b === "user" ? t("你") : b, en: "", channel: "all", stage: "" };
}
export function vendorOf(x) {
  const s = String(x || "").toLowerCase();
  if (!s) return "other";
  if (VEND[s]) return s;
  if (s.includes("claude") || s.includes("anthropic")) return "claude";
  if (s.includes("gpt") || s.includes("codex") || s.includes("openai")) return "gpt";
  if (s.includes("gemini")) return "gemini";
  if (s.includes("deepseek")) return "deepseek";
  if (s.includes("qwen") || s.includes("通义")) return "qwen";
  if (s.includes("kimi") || s.includes("moonshot")) return "kimi";
  if (s.includes("glm") || s.includes("智谱") || s.includes("zhipu")) return "glm";
  return "other";
}
export function orb(vendor, size, cls = "") {
  return `<span class="orb v-${esc(vendor || "other")} ${cls}"${size ? ` style="--s:${size}px"` : ""}></span>`;
}

// ---------------------------------------------------------------------------------------- markdown with evidence marks
export function marks(h) {
  return h.replace(/\[(S\d+(?:\s*[,，、]\s*S\d+)*|计算|推断)\]/g, (_, t) => {
    if (t === "计算") return `<sup class="mk calc">${tv("mark", "计算")}</sup>`;
    if (t === "推断") return `<sup class="mk inf">${tv("mark", "推断")}</sup>`;
    return '<sup class="mk src">' + t.match(/S\d+/g).map((x) => `<span data-src="${x}">${x}</span>`).join(",") + "</sup>";
  });
}
export function inl(s) {
  return marks(esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>"));
}
export function md(src) {
  if (!src) return "";
  const lines = String(src).replace(/\r/g, "").split("\n");
  let out = "", list = null, para = [];
  const flushP = () => { if (para.length) { out += `<p>${inl(para.join(" "))}</p>`; para = []; } };
  const flushL = () => { if (list) { out += `</${list}>`; list = null; } };
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (/^\s*\|.*\|\s*$/.test(l)) {
      flushP(); flushL();
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(lines[i++]);
      i--;
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const body = rows.filter((r) => !/^\s*\|[\s:|-]+\|\s*$/.test(r));
      out += "<table>" + body.map((r, k) => "<tr>" + cells(r).map((c) => (k === 0 ? `<th>${inl(c)}</th>` : `<td>${inl(c)}</td>`)).join("") + "</tr>").join("") + "</table>";
      continue;
    }
    let m;
    if ((m = l.match(/^(#{1,4})\s+(.*)/))) { flushP(); flushL(); out += `<h3>${inl(m[2])}</h3>`; continue; }
    if ((m = l.match(/^\s*[-*•]\s+(.*)/))) { flushP(); if (list !== "ul") { flushL(); out += "<ul>"; list = "ul"; } out += `<li>${inl(m[1])}</li>`; continue; }
    if ((m = l.match(/^\s*\d+[.)、]\s+(.*)/))) { flushP(); if (list !== "ol") { flushL(); out += "<ol>"; list = "ol"; } out += `<li>${inl(m[1])}</li>`; continue; }
    if ((m = l.match(/^>\s?(.*)/))) { flushP(); flushL(); out += `<blockquote>${inl(m[1])}</blockquote>`; continue; }
    if (!l.trim()) { flushP(); flushL(); continue; }
    para.push(l.trim());
  }
  flushP(); flushL();
  return `<div class="md">${out}</div>`;
}
export const plain = (s) => String(s || "").replace(/\[(S\d+(?:\s*[,，、]\s*S\d+)*|计算|推断)\]/g, "").replace(/\*\*/g, "");

// ---------------------------------------------------------------------------------------- icons
const svg = (p) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${p}</svg>`;
export const I = {
  org: svg('<circle cx="6" cy="6" r="2.4"/><circle cx="18" cy="6" r="2.4"/><circle cx="12" cy="18.2" r="2.4"/><path d="M7.4 8.1l3.5 7.8M16.6 8.1l-3.5 7.8"/>'),
  check: svg('<path d="M5 12.5l4.2 4.2L19 7"/>'),
  doc: svg('<path d="M7 3.5h7l4.5 4.5v12.5H7z"/><path d="M14 3.5V8h4.5M9.8 12.5h6M9.8 16.2h6"/>'),
  plus: svg('<path d="M12 5v14M5 12h14"/>'),
  at: svg('<circle cx="12" cy="12" r="3.6"/><path d="M15.6 8.6v4.6a2.6 2.6 0 0 0 5.2 0V12a8.8 8.8 0 1 0-3.5 7"/>'),
  send: svg('<path d="M12 19V5.5M6 11l6-6 6 6"/>'),
  ext: svg('<path d="M14 4.5h5.5V10M19.5 4.5l-8.5 8.5M18 14v4.5a1 1 0 0 1-1 1H5.5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1H10"/>'),
  panel: svg('<rect x="3.5" y="4.5" width="17" height="15" rx="2.6"/><path d="M14.6 4.5v15"/>'),
  side: svg('<rect x="3.5" y="4.5" width="17" height="15" rx="2.6"/><path d="M9.4 4.5v15"/>'),
  chevR: svg('<path d="M9.5 6l6 6-6 6"/>'),
  chevD: svg('<path d="M6 9.5l6 6 6-6"/>'),
  arrowD: svg('<path d="M12 5v13M7 13.5l5 5 5-5"/>'),
  search: svg('<circle cx="11" cy="11" r="6.3"/><path d="M20 20l-4.3-4.3"/>'),
  refresh: svg('<path d="M19.5 11.2A7.6 7.6 0 1 0 17.3 17M19.8 5v6.2h-6.2"/>'),
  x: svg('<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>'),
  up: svg('<path d="M7.5 10.5v9H4.5v-9zM7.5 10.5l3.6-6.3a1.6 1.6 0 0 1 2.9 1.2l-.9 3.9h5.1a1.8 1.8 0 0 1 1.8 2.2l-1.4 6.4a2 2 0 0 1-2 1.6H7.5"/>'),
  dn: svg('<path d="M7.5 13.5v-9H4.5v9zM7.5 13.5l3.6 6.3a1.6 1.6 0 0 0 2.9-1.2l-.9-3.9h5.1a1.8 1.8 0 0 0 1.8-2.2l-1.4-6.4a2 2 0 0 0-2-1.6H7.5"/>'),
  play: svg('<path d="M8 5.8v12.4l10-6.2z"/>'),
  pdf: svg('<path d="M7 3.5h7l4.5 4.5v12.5H7z"/><path d="M14 3.5V8h4.5M12 11.5v6M9.5 15l2.5 2.5 2.5-2.5"/>'),
  plug: svg('<path d="M9 3.5V8M15 3.5V8"/><path d="M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0z"/><path d="M12 17v3.5"/>'),
  home: svg('<path d="M4.5 11L12 4.5l7.5 6.5v8.5h-15z"/><path d="M10 19.5v-5.5h4v5.5"/>'),
  flag: svg('<path d="M5.5 20.5v-16M5.5 4.5h11l-2.2 4 2.2 4h-11"/>'),
  bolt: svg('<path d="M13 3.5L5.5 13.5H12l-1 7 7.5-10H12z"/>'),
  clock: svg('<circle cx="12" cy="12" r="8"/><path d="M12 7.5V12l3 2"/>'),
  alert: svg('<path d="M12 4l9 16H3z"/><path d="M12 10v4.5M12 17.4v.1"/>'),
  stop: svg('<rect x="6.5" y="6.5" width="11" height="11" rx="2"/>'),
};

// ---------------------------------------------------------------------------------------- dialogs, toasts, popovers
export function dialog(html, { wide = false, kind = "" } = {}) {
  const d = $("#dlg");
  d.innerHTML = `<div class="dlg">${html}</div>`;
  d.style.width = wide ? "min(860px, calc(100vw - 40px))" : "";
  d.dataset.kind = kind;
  if (!d.open) d.showModal();
  return d;
}
export function closeDialog() { const d = $("#dlg"); if (d.open) d.close(); }

export function confirmBox(title, text, ok = t("确定"), danger = false) {
  return new Promise((resolve) => {
    dialog(`<h2>${esc(title)}</h2><div class="sub">${text}</div>
      <div class="acts"><button class="btn" data-act="cb-no">${t("取消")}</button><button class="btn ${danger ? "dark" : "dark"}" data-act="cb-yes">${esc(ok)}</button></div>`);
    S._confirm = (v) => { closeDialog(); resolve(v); };
    $("#dlg").onclose = () => { if (S._confirm) { S._confirm = null; resolve(false); } };
  });
}

export function toast(msg, err = false) {
  let box = $(".toasts");
  if (!box) { box = document.createElement("div"); box.className = "toasts"; document.body.appendChild(box); }
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = msg;
  box.appendChild(t);
  setTimeout(() => t.remove(), err ? 6000 : 3500);
}

let popEl = null;
export function popover(html, anchor) {
  closePop();
  popEl = document.createElement("div");
  popEl.className = "pop";
  popEl.innerHTML = html;
  document.body.appendChild(popEl);
  const r = anchor.getBoundingClientRect();
  const w = popEl.offsetWidth, h = popEl.offsetHeight;
  let x = Math.min(window.innerWidth - w - 12, Math.max(12, r.left - 20));
  let y = r.bottom + 8;
  if (y + h > window.innerHeight - 12) y = Math.max(12, r.top - h - 8);
  popEl.style.left = x + "px";
  popEl.style.top = y + "px";
}
export function closePop() { if (popEl) { popEl.remove(); popEl = null; } }

// ---------------------------------------------------------------------------------------- actions (event delegation)
export const ACT = {};
document.addEventListener("click", (e) => {
  if (popEl && !popEl.contains(e.target) && !e.target.closest("[data-src],[data-claim]")) closePop();
  if (e.target.closest("[data-stop]")) return; // a link inside a clickable row opens itself, not the row
  const el = e.target.closest("[data-act]");
  if (!el) return;
  const fn = ACT[el.dataset.act];
  if (!fn) return;
  e.preventDefault();
  Promise.resolve()
    .then(() => fn(el, e))
    .catch((err) => { if (err && err.status !== 401) toast(err.message || String(err), true); });
});

ACT["cb-yes"] = () => { const f = S._confirm; S._confirm = null; f && f(true); };
ACT["cb-no"] = () => { const f = S._confirm; S._confirm = null; f && f(false); };
ACT["dlg-close"] = () => closeDialog();
// Check the token against the server before keeping it, and say what is wrong instead of silently reopening.
ACT["token-save"] = async (el) => {
  const inp = $("#tokIn"), err = $("#tokErr");
  const show = (m) => { err.textContent = m; err.hidden = false; };
  const v = ((inp && inp.value) || "").replace(/[​-‍⁠﻿]/g, "").trim();
  if (!v) return show(t("请先粘贴访问令牌。"));
  if (/^sk-/i.test(v)) {
    inp.value = "";
    return show(t("这是模型的 API 密钥（sk- 开头），不是研究台的访问令牌。访问令牌在 data\\api_token.txt 里；模型密钥连上以后到左侧「模型来源」页填。"));
  }
  if (/[^\x21-\x7e]/.test(v)) return show(t("令牌里有空格或中文字符，请重新复制。"));
  el.disabled = true;
  let r = null;
  try { r = await fetch("/api/meta", { headers: { Authorization: "Bearer " + v, "X-Desk-Lang": LANG } }); } catch { /* server not running */ }
  el.disabled = false;
  if (!r) return show(t("连不上研究台服务，请确认它在运行。"));
  if (r.status === 401) return show(t("令牌不对。请打开 data\\api_token.txt，复制整行后再粘贴。"));
  S.token = v;
  localStorage.setItem("rd_token", v);
  closeDialog();
  location.reload();
};
