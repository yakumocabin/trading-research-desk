// commander.js — 总助理: oversees every coverage project and your day (today list, needs-you, chat with suggested actions).
import { S, $, esc, md, I, orb, ACT, api, tryApi, post, patch, del, toast, hm, md_, confirmBox, t, tv } from "./core.js";
import { pollGlobal } from "./shell.js";
import { inboxItem } from "./pages.js";

const C = { open: false, msgs: [], holder: null, today: null, timer: null, live: null, tag: "研究" };

function root() {
  let el = $("#cmdr");
  if (!el) {
    el = document.createElement("div");
    el.id = "cmdr";
    el.className = "cmdr hidden";
    document.body.appendChild(el);
  }
  return el;
}

// ---------------------------------------------------------------------------------------- open / close
ACT.commander = () => (C.open ? close() : open());
ACT["cmdr-close"] = () => close();

async function open() {
  C.open = true;
  const el = root();
  el.classList.remove("hidden");
  render();
  await Promise.all([loadToday(), loadChat()]);
  render();
  setTimeout(() => $("#cmdrIn")?.focus(), 30);
}
function close() {
  C.open = false;
  root().classList.add("hidden");
  clearTimeout(C.timer);
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && C.open && !$("#dlg").open) close();
});
window.addEventListener("rd:global", () => { if (C.open) renderNeeds(); });

// ---------------------------------------------------------------------------------------- data
async function loadToday() {
  C.today = await tryApi("/api/today").catch(() => null);
}
async function loadChat() {
  const r = await tryApi("/api/commander").catch(() => null);
  C.live = !!r;
  if (r) { C.msgs = r.messages || []; C.holder = r.holder || null; }
  schedule();
}
function schedule() {
  clearTimeout(C.timer);
  if (C.open && C.msgs.some((m) => m.status === "thinking")) C.timer = setTimeout(async () => { await loadChat(); renderChat(); renderHead(); }, 2000);
}

// ---------------------------------------------------------------------------------------- render
function render() {
  const el = root();
  el.innerHTML = `
    <div class="chd" id="cmdrHead"></div>
    <div class="cbody" id="cmdrBody">
      <div class="cbox" id="cmdrToday"></div>
      <div id="cmdrNeeds"></div>
      <div id="cmdrChat"></div>
    </div>
    <div class="cin"><div class="box">
      <textarea id="cmdrIn" rows="1" placeholder="${t("问总助理，例如：今天先看什么？哪个触发价到了？")}"></textarea>
      <button class="send" data-act="cmdr-send" title="${t("发送（Enter）")}">${I.send}</button></div></div>`;
  renderHead();
  renderToday();
  renderNeeds();
  renderChat();
  const ta = $("#cmdrIn");
  ta.addEventListener("input", () => {
    ta.style.height = "auto";
    ta.style.height = Math.min(140, ta.scrollHeight) + "px";
    ta.style.overflowY = ta.scrollHeight > 140 ? "auto" : "hidden"; // a scrollbar only once it stops growing
  });
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ACT["cmdr-send"](); } });
}

const holderLabel = (h) => (h && (h.holder_label || h.label || h.holder || h.provider)) || "";

function renderHead() {
  const el = $("#cmdrHead");
  if (!el) return;
  const h = C.holder;
  const thinking = C.msgs.some((m) => m.status === "thinking");
  let st;
  if (C.live === false) st = `<div class="st" style="color:var(--muted)"><span class="dot"></span>${t("总助理接口不可用")}</div>`;
  else if (!h) st = `<div class="st"><span class="dot"></span>${t("连接中…")}</div>`;
  else if (h.holder === "") st = `<div class="st" style="color:var(--amber)"><span class="dot"></span>${t("还没有安排模型")} · <a href="#/org" style="color:var(--blue)">${t("到组织页给总助理选一个")}</a></div>`;
  else if (h.available === false) st = `<div class="st" style="color:var(--red)" title="${esc(h.status || "")}"><span class="dot bad"></span>${t("不可用")} · <span class="m">${esc(holderLabel(h))}</span> · <a href="#/org" style="color:var(--blue)">${t("在组织页换人")}</a></div>`;
  else st = `<div class="st"><span class="dot ok ${thinking ? "pulse" : ""}"></span>${thinking ? t("在想") : t("在听")} · <span class="m">${esc(holderLabel(h))}</span></div>`;
  el.innerHTML = `${orb("sun", 58, thinking ? "thinking" : "")}
    <div><div class="t">${t("总助理")}</div><div class="s">${t("照看所有覆盖项目和你的一天")}</div>${st}</div>
    <div class="x"><button class="btn xs" data-act="cmdr-new" title="${t("开始新对话，旧记录归档")}">${t("新对话")}</button>
      <button class="iconbtn" data-act="cmdr-close" title="${t("关闭（Esc）")}">${I.x}</button></div>`;
}

function renderToday() {
  const el = $("#cmdrToday");
  if (!el) return;
  const td = C.today;
  if (!td) {
    el.innerHTML = `<div class="bh"><span class="t">${t("今天")}</span><span class="d">${md_(new Date().toISOString())}</span></div><div class="muted" style="font-size:13.5px;padding:6px 0">${C.today === null ? t("今日清单接口不可用（请更新服务）") : t("读取中…")}</div>`;
    return;
  }
  const items = td.items || [];
  const done = items.filter((x) => x.done).length;
  el.innerHTML = `<div class="bh"><span class="t">${t("今天")}</span><span class="d">${esc(md_(td.date || new Date().toISOString()))} · ${t("{done}/{n} 完成", { done, n: items.length })}</span>
      <span class="r">${done ? `<button data-act="today-clear">${t("清除已完成")}</button>` : ""}</span></div>
    ${items.map((x) => `<div class="todo ${x.done ? "done" : ""}"><input type="checkbox" data-today="${esc(x.id)}" ${x.done ? "checked" : ""}>
      <span class="tx">${esc(x.text)}</span>${x.tag ? `<span class="tg ${x.tag === "生活" ? "life" : ""}">${esc(tv("tag", x.tag))}</span>` : ""}
      <button class="del" data-act="today-del" data-id="${esc(x.id)}" title="${t("删除")}">${I.x}</button></div>`).join("")}
    <div class="addrow"><input id="todayIn" placeholder="${t("加一件事，回车保存")}">
      <button class="btn xs" data-act="today-tag" title="${t("切换标签")}">${esc(tv("tag", C.tag) || t("无标签"))}</button></div>`;
  $("#todayIn").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); ACT["today-add"](); } });
  el.querySelectorAll("[data-today]").forEach((cb) => cb.addEventListener("change", async () => {
    await patch(`/api/today/${cb.dataset.today}`, { done: cb.checked }).catch((err) => toast(err.message, true));
    await loadToday();
    renderToday();
  }));
}

function renderNeeds() {
  const el = $("#cmdrNeeds");
  if (!el) return;
  const items = (S.inbox && S.inbox.items) || [];
  el.innerHTML = items.length ? `<div class="cbox"><div class="bh"><span class="t">${t("需要你")}</span><span class="d">${t("{n} 件", { n: items.length })}</span></div>
    <div class="inbox">${items.slice(0, 6).map(inboxItem).join("")}</div>${items.length > 6 ? `<div class="muted" style="font-size:13px;padding:6px 0">${t("还有 {n} 件，在总览里看全部。", { n: items.length - 6 })}</div>` : ""}</div>` : "";
}

function actionBtn(m, a, i) {
  return `<button class="btn xs ${i === 0 ? "dark" : ""}" data-act="cmdr-do" data-m="${esc(m.id)}" data-i="${i}">${esc(a.label || a.type)}</button>`;
}

function renderChat() {
  const el = $("#cmdrChat");
  if (!el) return;
  const h = C.holder || {};
  el.innerHTML = C.msgs.map((m) => {
    if (m.role === "user") return `<div class="cmsg u"><div class="bub">${esc(m.text)}</div></div>`;
    const body = m.status === "thinking" ? `<span class="muted">${t("在想")}<span class="dots"><i></i><i></i><i></i></span></span>`
      : m.status === "error" ? `<span style="color:var(--red)">${esc(m.text || t("出错了"))}</span>` : md(m.text);
    return `<div class="cmsg a"><div class="who">${orb("sun", 14)}${t("总助理")} · ${esc(m.model || holderLabel(h))} · ${hm(m.t)}</div>
      <div class="tx">${body}</div>${(m.actions || []).length ? `<div class="acts">${m.actions.map((a, i) => actionBtn(m, a, i)).join("")}</div>` : ""}</div>`;
  }).join("") || (C.live ? `<div class="muted" style="font-size:13.5px;padding:4px 2px 8px">${t("可以问：今天先看什么、哪些项目到了触发价、某只股票的最新结论，或者让它帮你开一项新研究。它给的动作只是建议，你点了才执行。")}</div>` : "");
  const b = $("#cmdrBody");
  if (b) b.scrollTop = b.scrollHeight;
}

// ---------------------------------------------------------------------------------------- actions
ACT["cmdr-send"] = async () => {
  const ta = $("#cmdrIn");
  const text = (ta.value || "").trim();
  if (!text) return;
  const r = await tryApi("/api/commander", { method: "POST", body: { text } });
  if (!r) return toast(t("总助理接口不可用（请更新服务）"), true);
  ta.value = "";
  ta.style.height = "auto";
  ta.style.overflowY = "hidden";
  await loadChat();
  renderChat();
  renderHead();
};
ACT["cmdr-new"] = async () => {
  if (C.msgs.length && !(await confirmBox(t("开始新对话？"), t("当前对话会归档，总助理不再记得它。今日清单不受影响。"), t("新对话")))) return;
  await tryApi("/api/commander", { method: "DELETE" });
  await loadChat();
  if (C.open) render();
};
ACT["cmdr-do"] = async (el) => {
  const m = C.msgs.find((x) => String(x.id) === el.dataset.m);
  const a = m && (m.actions || [])[Number(el.dataset.i)];
  if (!a) return;
  switch (a.type) {
    case "open_project": location.hash = `#/p/${a.project}`; close(); break;
    case "open_run": location.hash = `#/r/${a.run}`; close(); break;
    case "start_run": {
      close();
      await ACT["new-research"]({ dataset: { symbol: a.symbol || "", project: a.project || "" } });
      if (a.question) { const q = $("#nrQ"); if (q) q.value = a.question; }
      break;
    }
    case "approve_gate":
      await post(`/api/runs/${a.run}/advance`, a.stage ? { stage: a.stage } : {});
      toast(t("已批准，继续下一阶段"));
      await pollGlobal();
      window.dispatchEvent(new Event("rd:refresh"));
      break;
    case "add_today":
      await post("/api/today", { text: a.text, tag: a.tag || "" });
      await loadToday();
      renderToday();
      toast(t("已加入今天的清单"));
      break;
    default: toast(t("不认识的动作：{type}", { type: a.type }), true);
  }
};
ACT["today-add"] = async () => {
  const inp = $("#todayIn");
  const text = (inp.value || "").trim();
  if (!text) return;
  const r = await tryApi("/api/today", { method: "POST", body: { text, tag: C.tag } });
  if (!r) return toast(t("今日清单接口不可用（请更新服务）"), true);
  await loadToday();
  renderToday();
  $("#todayIn")?.focus();
};
ACT["today-tag"] = (el) => {
  const tags = ["研究", "生活", ""];
  C.tag = tags[(tags.indexOf(C.tag) + 1) % tags.length];
  el.textContent = tv("tag", C.tag) || t("无标签");
};
ACT["today-del"] = async (el) => {
  await del(`/api/today/${el.dataset.id}`);
  await loadToday();
  renderToday();
};
ACT["today-clear"] = async () => {
  await post("/api/today/clear", {});
  await loadToday();
  renderToday();
};
