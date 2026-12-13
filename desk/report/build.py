"""The report: the 600036 PDF's format as the standard output, filled from a run.

Cover (rating, KPIs, four conclusions, valuation-range figure, plan cards) -> guide page (the eight-step chain,
contents, legend) -> chapters 1-4 decision chain -> 5-9 evidence -> 10-11 debates -> Appendix A sources, methods,
gaps, disclaimer -> Appendix B verification record (claims and objections).
Markers [S#] / [计算] / [推断] are rendered as small superscripts; every S# is listed in Appendix A.
HTML is printed to PDF by headless Edge twice, so the contents page carries real page numbers.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

from markdown_it import MarkdownIt
from pypdf import PdfReader, PdfWriter

from ..config import settings
from ..roles import RATINGS, ROLES
from . import charts as C

HERE = Path(__file__).resolve().parent
MD = MarkdownIt("commonmark", {"html": False}).enable("table")
MARK = re.compile(r"\[(S\d+(?:\s*[,，、]\s*S\d+)*|计算|推断)\]")

EXTRA_CSS = """
sup.mk { font-size: 6.2pt; line-height: 0; margin-left: 1px; font-weight: 600; letter-spacing: 0; white-space: nowrap; }
sup.mk.src { color: #1757ac; }
sup.mk.calc { color: #0a7d55; }
sup.mk.inf { color: #a35a12; }
table.ledger { font-size: 8pt; }
table.ledger td { white-space: normal !important; }
.badge { display: inline-block; font-size: 7.4pt; font-weight: 700; padding: 0 5px; border-radius: 3px; line-height: 1.6; }
.badge.ok { background: #e6f6ea; color: #0a6b1e; } .badge.bad { background: #fde8e8; color: #a52323; }
.badge.mid { background: #fff3e0; color: #8a4b00; } .badge.gray { background: #efefef; color: #555; }
.stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6pt; margin: 4pt 0 10pt; }
.stats .kpi .val { font-size: 13pt; }
.revnote { border-left: 3px solid #f47230; background: #fff6ef; padding: 5pt 9pt; margin: 4pt 0 10pt; }
.draft-flag { color: #a52323; font-weight: 700; }
@media screen { body { max-width: 210mm; margin: 0 auto; padding: 14px 18px 40px; } }
"""

# Edge shrinks every page of the PDF when one element is wider than the A4 text width (178 mm).
# Before printing, scale down only a table that cannot fit, so the rest of the report keeps its size.
FIT_JS = """
(function () {
  var probe = document.createElement("div");
  probe.style.cssText = "position:absolute;visibility:hidden;width:178mm";
  document.body.appendChild(probe);
  var avail = probe.getBoundingClientRect().width;
  probe.remove();
  var tables = document.querySelectorAll("table");
  for (var i = 0; i < tables.length; i++) {
    var t = tables[i], width = t.style.width;
    t.style.width = "min-content";
    var need = t.getBoundingClientRect().width;
    t.style.width = width;
    if (need > avail + 1) t.style.zoom = (avail / need).toFixed(3);
  }
})();
"""
# The report is shown in the app's origin, so only this script may run in it: no other script, whatever
# ends up in the text.
# Nothing from outside either: the report has inline styles and inline SVG only, so a remote image written into a
# model's markdown is not fetched when the report is opened or printed.
CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-"
       + base64.b64encode(hashlib.sha256(FIT_JS.encode("utf-8")).digest()).decode("ascii")
       + "'; object-src 'none'; base-uri 'none'; form-action 'none'")


# ------------------------------------------------------------------------------------------------
def marks(s: str) -> str:
    def rep(m):
        t = m.group(1)
        if t == "计算":
            return '<sup class="mk calc">计算</sup>'
        if t == "推断":
            return '<sup class="mk inf">推断</sup>'
        ids = re.findall(r"S\d+", t)
        return '<sup class="mk src">' + ",".join(f'<a href="#src-{i}">{i}</a>' for i in ids) + "</sup>"
    return MARK.sub(rep, s)


def _mark_wide(m: re.Match) -> str:
    # Count the header cells of this table only. A wide table keeps its cells on one line, so a table
    # wrongly marked wide (one with long prose cells) pushes past the page and Edge then shrinks the
    # whole PDF to fit it.
    table = m.group(0)
    head = re.search(r"<thead>\s*<tr>(.*?)</tr>", table, flags=re.S)
    cols = len(re.findall(r"<th\b", head.group(1))) if head else 0
    return table.replace("<table>", '<table class="wide">', 1) if cols >= 7 else table


def md(s: str) -> str:
    if not s:
        return ""
    out = MD.render(str(s))
    out = re.sub(r"<table>.*?</table>", _mark_wide, out, flags=re.S)
    return marks(out)


def inline(s) -> str:
    return marks(html.escape(str(s or "")))


def source_link(url) -> str:
    """A source's address: a link only for http(s); anything else (javascript:, file:) stays plain text."""
    url = str(url or "").strip()
    if not url:
        return ""
    text = html.escape(url[:80])
    if not re.match(r"https?://", url, flags=re.I):
        return f" <span>{text}</span>"
    return f' <a href="{html.escape(url)}" target="_blank" rel="noopener noreferrer">{text}</a>'


def strip_h1(s: str) -> str:
    return re.sub(r"(?m)^# .*$\n?", "", str(s or ""))


def figure(n: list, kind: str, title: str, body: str, note: str) -> str:
    if not body:
        return ""
    n[0 if kind == "图" else 1] += 1
    no = n[0 if kind == "图" else 1]
    return (f'<figure class="fig"><figcaption class="fig-title"><span class="fig-no">{kind} {no}</span>{html.escape(title)}'
            f'</figcaption>{body}<div class="fig-note">{marks(note)}</div></figure>')


def table(rows: list[dict], cols: list[tuple], cls: str = "compare") -> str:
    if not rows:
        return ""
    head = "".join(f"<th{' class=adopt' if k == 'neutral' else ''}>{html.escape(h)}</th>" for k, h in cols)
    body = "".join("<tr>" + "".join(f"<td>{inline(r.get(k, ''))}</td>" for k, _ in cols) + "</tr>" for r in rows)
    return f'<table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


# ------------------------------------------------------------------------------------------------
class Report:
    def __init__(self, run, final: bool):
        self.run, self.final = run, final
        self.st = run.state()
        # A draft after Verify: held because blocking objections still have no ruling.
        self.hold = [] if final else [str(x) for x in (self.st.get("report_hold") or {}).get("blocking") or []]
        self.spec = self.st["spec"]
        self.o = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (run.dir / "roles").glob("*.json")}
        self.sources = run.sources()
        self.claims = run.claims()
        self.n = [0, 0]
        pj = run.dir / "ground" / "prices.json"
        self.prices = json.loads(pj.read_text(encoding="utf-8")) if pj.exists() else {}
        sym = self.spec["symbol"]
        p = self.prices.get(sym, {})
        q = (self.o.get("quant") or {}).get("levels") or {}
        self.price = (p.get("close") or [None])[-1] or C._num(q.get("last_close")) or 0.0
        self.name = self.spec.get("name") or sym
        self.code = sym
        self.date = self.spec.get("date")
        pm = self.o.get("portfolio_manager") or {}
        self.pm = pm
        self.rating = pm.get("rating") or (self.o.get("research_manager") or {}).get("rating") or "—"
        self.rating_en = RATINGS.get(self.rating, "")
        self.unit = {"CNY": "元", "HKD": "港元", "USD": "美元"}.get(self.spec.get("currency", ""), "")

    def out(self, key: str) -> dict:
        return self.o.get(key) or {}

    # ---- cover ----
    def cover(self) -> str:
        cv = self.pm.get("cover") or {}
        kpis = cv.get("kpis") or []
        tiles = "".join(f'<div class="kpi"><div class="lab">{inline(k.get("label"))}</div><div class="val">{inline(k.get("value"))}'
                        f'<small>{inline(k.get("unit"))}</small></div><div class="sub">{inline(k.get("sub"))}</div></div>'
                        for k in kpis[:6])
        bullets = "".join(f"<li><b>{inline(b.get('k'))}</b>：{inline(b.get('text'))}</li>" for b in (cv.get("bullets") or [])[:4])
        cards = "".join(f'<div class="card{" stop" if c.get("stop") or "止损" in str(c.get("label")) else ""}"><div class="lab">'
                        f'{inline(c.get("label"))}</div><div class="val">{inline(c.get("value"))}</div><div class="sub">'
                        f'{inline(c.get("sub"))}</div></div>' for c in (cv.get("plan_cards") or [])[:4])
        eq = self.out("equity")
        fv = self.pm.get("fair_value") or eq.get("fair_value") or {}
        fair = (C._num(fv.get("low")), C._num(fv.get("high")))
        rows = eq.get("valuation_rows") or []
        fb = C.fig_football(rows, self.price, fair if all(fair) else None, self.unit)
        srcs = sorted({r.get("source") for r in rows if r.get("source")}, key=lambda s: int(str(s)[1:]) if str(s)[1:].isdigit() else 0)
        fig = figure(self.n, "图", f"估值区间：公允价值区 {C.fmt(fair[0])}–{C.fmt(fair[1])} {self.unit}" if all(fair)
                     else "估值区间：各方法的每股价值与现价", fb,
                     "<b>怎么读</b>：每行一种估值方法。蓝色是本报告公允价值的依据，灰色是参照与敏感性；竖虚线为现价，浅蓝竖带为公允价值区。"
                     f"来源：本报告计算（第 6 章）{''.join(f'[{html.escape(str(s))}]' for s in srcs)}。")
        draft = "" if self.final else (f'<span class="draft-flag">初稿（{len(self.hold)} 条阻断异议未裁决）</span> · '
                                         if self.hold else '<span class="draft-flag">初稿（核验前）</span> · ')
        return f"""
<section class="cover">
  <div class="cover-top"><span>{draft}研究报告 · {html.escape(self.spec.get('market_zh', ''))} · {html.escape(self.spec.get('sector') or '')}</span><span>{html.escape(str(self.date))}</span></div>
  <div class="cover-head">
    <div><h1 class="cover-title">{html.escape(self.name)}<span class="code">{html.escape(self.code)}</span></h1>
      <div class="cover-sub">期限 {html.escape(self.pm.get('horizon') or self.spec.get('horizon') or '6–12 个月')} · 团队协作完成：{html.escape(self.models_line())} · 仅供研究参考</div></div>
    <div class="rating"><div class="lab">评级</div><div class="val">{html.escape(self.rating)}</div><div class="en">{self.rating_en}</div></div>
  </div>
  <div class="kpis">{tiles}</div>
  <div class="summary"><h2>核心结论</h2><ul>{bullets}</ul></div>
  {fig}
  <div class="plan">{cards}</div>
  <div class="cover-foot">{inline(cv.get('foot') or '')} 数据与方法见附录 A，核验记录见附录 B。数字右上角：S# 为来源编号，“计算”为可复算的计算结果，“推断”为分析判断。本报告仅供研究参考，不构成投资建议。</div>
</section>"""

    def models_line(self) -> str:
        fams = {}
        for k, v in self.st.get("roster", {}).items():
            stage = ROLES.get(v.get("role", ""), ("", "", ""))[2]
            if v.get("model") and v.get("status") == "done":
                fams.setdefault("复核" if stage == "verify" else "写作", set()).add(v["model"])
        return "；".join(f"{k} {'、'.join(sorted(v))}" for k, v in fams.items()) or "—"

    # ---- guide ----
    CH = [("decision", "投资组合经理", "最终决策"), ("research", "研究经理", "研究经理裁决"), ("trader", "交易员", "交易员方案"),
          ("thesis", "论点检验", "论点检验"), ("equity", "股票研究专家", "股票研究"), ("valuation", "估值明细", "估值明细"),
          ("quant", "量化研究专家", "量化研究"), ("macro", "宏观策略专家", "宏观背景"), ("risk", "风险分析专家", "风险分析"),
          ("debate", "投资辩论", "多空辩论"), ("riskdebate", "风控辩论", "风控辩论")]

    def guide(self, pages: dict) -> str:
        def pg(k):
            return str(pages.get(k, "··"))
        num = {k: i for i, (k, *_) in enumerate(self.CH, 1)}
        ch = self.pm.get("chain") or {}
        steps = [("数据", ch.get("data") or f"{len(self.sources)} 份来源：skill 数据脚本、估值工具、网络检索", f"附录 A · 第 {pg('appendix')} 页", ""),
                 ("四位专家", ch.get("specialists") or "股票研究、量化、宏观、风险：只描述和测量", f"第 5–9 章 · 第 {pg('equity')} 页", ""),
                 ("多空辩论", ch.get("debate") or "", f"第 10 章 · 第 {pg('debate')} 页", ""),
                 ("研究经理", ch.get("research_manager") or self.out("research_manager").get("one_liner", ""), f"第 2 章 · 第 {pg('research')} 页", ""),
                 ("交易员", ch.get("trader") or self.out("trader").get("one_liner", ""), f"第 3 章 · 第 {pg('trader')} 页", ""),
                 ("风控辩论", ch.get("risk_debate") or self.out("neutral").get("one_liner", ""), f"第 11 章 · 第 {pg('riskdebate')} 页", ""),
                 ("论点检验", ch.get("thesis") or self.out("thesis").get("one_liner", ""), f"第 4 章 · 第 {pg('thesis')} 页", ""),
                 ("组合经理", ch.get("portfolio_manager") or self.pm.get("one_liner", ""), f"第 1 章 · 第 {pg('decision')} 页", ' class="final"')]
        flow = "".join(f'<li{c}><span class="no">{i}</span><span class="step">{a}</span><span class="res">{inline(b)}</span>'
                       f'<span class="ref">{r}</span></li>' for i, (a, b, r, c) in enumerate(steps, 1))
        fig = figure(self.n, "图", "结论是怎样形成的：八个步骤，每步对应一章", f'<ol class="flow">{flow}</ol>',
                     "团队按 TradingAgents 的流程分工：专家只描述和测量，辩论双方只提出论据，经理才做判断；"
                     "之后由另一个模型独立复核（附录 B）。正文按“结论先行”排列，顺序与形成过程相反。")
        toc = "".join(f'<li><span class="n">{num[k]}</span><span class="t">{t}</span><span class="dots"></span><span class="p">{pg(k)}</span></li>'
                      for k, _, t in self.CH)
        toc += f'<li><span class="n">附 A</span><span class="t">来源、方法与免责声明</span><span class="dots"></span><span class="p">{pg("appendix")}</span></li>'
        toc += f'<li><span class="n">附 B</span><span class="t">核验记录：结论与异议</span><span class="dots"></span><span class="p">{pg("verify")}</span></li>'
        items = [("blue", f"<b>蓝色</b>：{html.escape(self.name)}，或本报告判断所依据的数字。"),
                 ("gray", "<b>灰色</b>：参照，例如同业、指数、外部估计和敏感性。"),
                 ("dash", "<b>虚线</b>：参考线，例如现价、触发线、挂单价，旁边标出名称和数值。"),
                 ("zone", "<b>浅红底 + 警示图标</b>：进入就触发下调或止损的区域。"),
                 ("plane", "<b>灰底</b>：未来区间。")]
        leg = "".join(f'<div class="item">{C.swatch(k)}<div>{t}</div></div>' for k, t in items)
        return f"""
<section class="contents"><div class="kicker">导读</div><h1>目录与阅读指南</h1>
<p class="lead">报告按“结论先行”排列：第 1–4 章是决策链，第 5–9 章是证据，第 10–11 章是辩论记录，附录 B 是独立核验记录。每张图下方都有“怎么读”和数据来源。</p>
{fig}
<div class="cols"><div class="toc"><h2>目录</h2><ol>{toc}</ol></div>
<div class="legend-box"><h2>图例约定</h2>{leg}
<p class="small">数字右上角的标记：<sup class="mk src">S3</sup> 来源编号（附录 A 列出全部来源）；<sup class="mk calc">计算</sup> 由来源数字精确算出，算式在附录 B 可复算；<sup class="mk inf">推断</sup> 是分析判断，不是数据。</p></div></div>
</section>"""

    # ---- chapters ----
    def chapter(self, i: int, key: str, kicker: str, title: str, body: str) -> str:
        return (f'<section class="chapter" id="ch-{key}"><div class="kicker">第 {i} 章 · {kicker}</div>'
                f'<h1>{html.escape(title)}</h1>{body}</section>')

    def turns(self, ids: list[str], labels: dict) -> str:
        out = []
        for rid in ids:
            o = self.o.get(rid)
            if not o:
                continue
            out.append(f"<h2>{html.escape(labels.get(rid, ROLES[re.split(r'[#~]', rid)[0]][0]))}</h2>{md(strip_h1(o.get('turn_md')))}")
        return "".join(out)

    def chapters(self) -> str:
        pm, rm, tr, th = self.pm, self.out("research_manager"), self.out("trader"), self.out("thesis")
        eq, qt, ma, rk = self.out("equity"), self.out("quant"), self.out("macro"), self.out("risk")
        horizon = pm.get("horizon") or self.spec.get("horizon") or "6–12 个月"
        parts = []
        rev = f'<div class="revnote"><b>修订说明</b>：{inline(pm["revision_note"])}</div>' if pm.get("revision_note") else ""
        parts.append(self.chapter(1, "decision", "投资组合经理", f"投资组合经理最终决策（期限 {horizon}）",
                                  f"<h2>评级：{html.escape(self.rating)}（{self.rating_en}）</h2>{rev}"
                                  f"<h2>执行摘要</h2>{md(pm.get('executive_summary_md'))}<h2>投资论点</h2>{md(pm.get('thesis_md'))}"
                                  f"<h2>评级变化条件</h2>{md(pm.get('change_conditions_md'))}<p><em>本分析仅供研究参考，不构成投资建议。</em></p>"))
        parts.append(self.chapter(2, "research", "研究经理", "研究经理裁决",
                                  f"<h2>建议：{html.escape(rm.get('rating', ''))}（{RATINGS.get(rm.get('rating', ''), '')}）</h2>"
                                  f"<h2>理由</h2>{md(rm.get('rationale_md'))}<h2>策略行动</h2>{md(rm.get('strategy_md'))}"))
        levels = []
        plan = pm.get("final_plan") or {}
        for e in (plan.get("entries") or tr.get("entries") or []):
            levels.append((e.get("price"), f"{e.get('label', '')} {C.fmt(C._num(e.get('price')))}", e.get("size") or e.get("condition") or ""))
        stop = plan.get("stop") or tr.get("stop") or {}
        if C._num(stop.get("price")):
            levels.append((stop["price"], f"止损 {C.fmt(C._num(stop['price']))}", stop.get("rule", "")))
        p = self.prices.get(self.code, {})
        pf = C.fig_price(p.get("dates", []), p.get("close", []), levels, self.date, self.name) if p.get("dates") else ""
        fig = figure(self.n, "图", "价格、均线与交易价位", pf,
                     "<b>怎么读</b>：左侧是近 6 个月的前复权收盘价和 50/200 日均线，灰底是未来区间，右侧虚线是最终方案的挂单价与止损（红色）。"
                     + (inline(tr.get("price_basis_note")) + " " if tr.get("price_basis_note") else "")
                     + f"来源：Yahoo Finance 日线（前复权，截至 {self.date}）；均线为本报告计算。")
        parts.append(self.chapter(3, "trader", "交易员", "交易员方案",
                                  f"<p><b>操作：{html.escape(tr.get('action', ''))}</b></p>{md(tr.get('plan_md'))}{fig}"))
        trig = figure(self.n, "图", "评级会怎样变化：各项指标离触发线还有多远", C.fig_triggers(th.get("triggers") or []),
                      "<b>怎么读</b>：每行一个指标，蓝点是当前值，虚线是触发线，浅红区域是进入就触发下调或止损的区域，绿色虚线是上调条件。"
                      "来源见第 4 章正文。")
        vt = table(th.get("variant_table") or [], [("item", "项目"), ("consensus", "一致预期 / 市场"), ("ours", "本分析")])
        parts.append(self.chapter(4, "thesis", "论点检验", f"论点检验：{self.rating}站得住吗",
                                  f"<h2>预期差：一致预期与我们的看法</h2>{vt}{md(th.get('variant_md'))}"
                                  f"<h2>事前验尸</h2>{md(th.get('premortem_md'))}{trig}<h2>结论</h2>{md(th.get('verdict_md'))}"))
        parts.append(self.chapter(5, "equity", "股票研究专家", "股票研究", md(strip_h1(eq.get("report_md")))))
        parts.append(self.chapter(6, "valuation", "估值明细", "估值明细", md(strip_h1(eq.get("valuation_md"))) + self.ri_heat()))
        bench = self.spec.get("benchmark")
        a, b = self.prices.get(self.code, {}), self.prices.get(bench, {})
        ix = ""
        if a.get("dates") and b.get("dates"):
            from datetime import date, timedelta
            start = (date.fromisoformat(self.date) - timedelta(days=365)).isoformat()
            ix = figure(self.n, "图", f"过去一年：{self.name}与{self.spec.get('benchmark_zh', bench)}",
                        C.fig_indexed((a["dates"], a["close"]), (b["dates"], b["close"]), start, self.name,
                                      self.spec.get("benchmark_zh", bench)),
                        "<b>怎么读</b>：两条线都以一年前为 100，右端标出一年涨跌幅。来源：Yahoo Finance 日线（前复权）；本报告计算。")
        parts.append(self.chapter(7, "quant", "量化研究专家", "量化研究", ix + md(strip_h1(qt.get("report_md")))))
        parts.append(self.chapter(8, "macro", "宏观策略专家", "宏观背景", md(strip_h1(ma.get("report_md")))))
        rt = table(rk.get("risk_table") or [], [("risk", "风险"), ("kind", "类型"), ("magnitude", "量级"), ("signal", "早期信号"), ("source", "来源")])
        parts.append(self.chapter(9, "risk", "风险分析专家", "风险分析", md(strip_h1(rk.get("report_md"))) +
                                  (figure(self.n, "表", "风险清单：机制、量级与早期信号", rt, "来源：第 9 章正文与所列来源。") if rt else "")))
        dt = table(rm.get("debate_table") or [], [("topic", "议题"), ("bull", "多方"), ("bear", "空方"), ("verdict", "研究经理判断")])
        dturns = self.st.get("debate_turns") or sorted([k for k in self.o if k.startswith(("bull#", "bear#"))],
                                                       key=lambda k: (int(k.split("#")[1]), k.startswith("bear")))
        lab = {}
        for k in dturns:
            side, i = k.split("#")
            lab[k] = ("多方分析师" if side == "bull" else "空方分析师") + ("（开场）" if k == "bull#1" else "（回应）" if k == "bear#1" else "（答辩）")
        parts.append(self.chapter(10, "debate", "投资辩论", "多空辩论",
                                  figure(self.n, "表", "多空论点对照", dt, "研究经理对每个议题的判断见最后一列。") + self.turns(dturns, lab)))
        nt = self.out("neutral")
        pt = table(nt.get("plans_table") or [], [("item", "项目"), ("aggressive", "激进派"), ("conservative", "保守派"), ("neutral", "中性派")], "plans")
        rturns = self.st.get("risk_turns") or [k for k in self.o if k.startswith(("aggressive#", "conservative#"))] + ["neutral"]
        rl = {k: ROLES[k.split("#")[0]][0] + ("（答辩）" if k.endswith("#2") or k.endswith("#3") else "") for k in rturns}
        adopted = pm.get("adopted_risk_plan") or ""
        parts.append(self.chapter(11, "riskdebate", "风控辩论", "风控辩论",
                                  figure(self.n, "表", "三种风控方案对照", pt, f"组合经理采纳：{html.escape(adopted)}方案。") + self.turns(rturns, rl)))
        return "\n".join(parts)

    def ri_heat(self) -> str:
        f = self.run.dir / "ground" / "valuation_ri.json"
        if not f.exists():
            return ""
        ri = json.loads(f.read_text(encoding="utf-8"))
        s = ri.get("sensitivity") or {}
        if not s:
            return ""
        price = ri.get("price") or self.price
        sid = next((x["id"] for x in self.sources if x.get("file", "").endswith("valuation_ri.md")), "")
        head = "".join(f"<th>{e:.1%}</th>" for e in s["roe_end"])
        rows = ""
        for k, row in zip(s["ke"], s["values"]):
            cells = ""
            for e, v in zip(s["roe_end"], row):
                d = v / price - 1
                col = "#cce3fd" if d > 0.15 else "#e6f0fc" if d > 0 else "#fbe3e3" if d < -0.15 else "#fdf0f0"
                base = " base" if abs(k - ri["ke"]) < 1e-9 and e == s["roe_end"][2] else ""
                cells += f'<td class="{base.strip()}" style="background:{col}">{v:.2f}<span class="tag">{d:+.0%}</span></td>'
            rows += f"<tr><th>Ke {k:.2%}</th>{cells}</tr>"
        tbl = f'<table class="heat"><thead><tr><th></th>{head}</tr></thead><tbody>{rows}</tbody></table>'
        return figure(self.n, "表", "敏感性：股权成本与长期 ROE 对每股价值的影响", tbl,
                      f"<b>怎么读</b>：行是股权成本，列是长期 ROE，格内是每股价值和相对现价 {C.fmt(price)} 的差；黑框是基准。"
                      f"蓝色高于现价，红色低于现价。来源：剩余收益模型[{sid}]。")

    # ---- appendices ----
    def appendix(self) -> str:
        kinds = {"数据": "数据源（skill 数据脚本）", "计算": "计算（TradingAgents v1 计算代码与本系统工具）", "网络": "网络报道（联网检索，附链接）"}
        blocks = []
        for k, title in kinds.items():
            items = [s for s in self.sources if s["kind"] == k]
            if not items:
                continue
            # Older web sources carry the searcher's own numbering ("[S11]") in the title; it is not the desk's S#.
            li = "".join(f'<li id="src-{html.escape(s["id"])}"><b>{html.escape(s["id"])}</b> {html.escape(MARK.sub("", s["title"]).strip())}（{html.escape(s["origin"])}，{html.escape(str(s.get("as_of") or ""))}）'
                         + source_link(s.get("url")) + "</li>"
                         for s in items)
            blocks.append(f"<h3>{title}</h3><ul>{li}</ul>")
        gaps = []
        for k, o in self.o.items():
            for g in o.get("data_gaps") or []:
                if g not in gaps:
                    gaps.append(g)
        gaps += [w for w in self.st.get("warnings", []) if w not in gaps]
        method = {"residual_income": "剩余收益模型（银行、保险的自由现金流包含存贷款或保险资金流动，FCF 型 DCF 不适用）",
                  "fcf_dcf": "自由现金流 DCF（TradingAgents v1 dcf）+ 反向 DCF + 情景", "multiples": "可比公司倍数"}.get(
            self.spec.get("valuation_method", ""), self.spec.get("valuation_method", ""))
        roster = "".join(f"<li>{html.escape(v.get('name', k))}（{html.escape(k)}）：{html.escape(v.get('model', ''))}</li>"
                         for k, v in self.st.get("roster", {}).items() if v.get("status") == "done")
        indep = self.st.get("independent_review")
        ind = ("复核员与挑战者使用与作者不同的模型家族，复核是独立的。" if indep else
               "<b>注意：本次复核不是独立的</b>——作者与复核员使用了同一类模型。") if indep is not None else ""
        rf = f"无风险利率 {self.spec['rf']}%" + (f"[{self.spec['rf_source']}]" if self.spec.get("rf_source") else "（规格卡给定）") if self.spec.get("rf") else ""
        return f"""<section class="chapter" id="ch-appendix"><div class="kicker">附录 A</div><h1>来源、方法与免责声明</h1>
<h2>来源清单</h2>{''.join(blocks)}
<h2>方法与口径</h2><ul><li>估值方法：{html.escape(method)}。</li>
<li>{marks(html.escape(rf))}{'；' if rf else ''}基准：{html.escape(self.spec.get('benchmark_zh') or '')}（{html.escape(self.spec.get('benchmark') or '')}）。</li>
<li>价格为 Yahoo 前复权收盘价；精确价位来自核验快照。</li>
<li>标“计算”的数字给出了算式，附录 B 的机器检查会复算；标“推断”的是分析判断，不是数据。</li>
<li>流程：TradingAgents（v0.7.1 决策链 + v1 四位专家与计算代码），按 Frame → Ground → Ideas → Plan → Build → Verify 六个阶段协作。{ind}</li></ul>
<h3>各角色使用的模型</h3><ul>{roster}</ul>
<h2>数据缺口</h2><ul>{''.join(f'<li>{inline(g)}</li>' for g in gaps) or '<li>无</li>'}</ul><p>缺失不代表中性。</p>
<h2>免责声明</h2><p>本报告由多个 AI 模型按 TradingAgents 的角色分工协作完成，数据来自免费公开来源，计算使用 TradingAgents v1 代码与 Python。
报告仅供研究参考，不构成投资建议，也不构成对任何证券的买卖要约。市场有风险，投资需谨慎。</p></section>"""

    def verification(self) -> str:
        chk = self.st.get("checks") or {}
        cov = self.st.get("coverage") or {}
        claims = [c for c in self.claims if c["status"] != "superseded"]
        objs = [(c, o) for c in claims for o in c["objections"]]
        up = sum(o.get("ruling") == "成立" for _, o in objs)
        dis = sum(o.get("ruling") == "驳回" for _, o in objs)
        stats = [("来源中找到的数字", f"{chk.get('numbers_found', 0)}/{chk.get('numbers', 0)}", "引用了来源的数字"),
                 ("复算一致的算式", f"{chk.get('calcs_ok', 0)}/{chk.get('calcs', 0)}", "标“计算”的结论"),
                 ("正文数字标注率", f"{cov.get('share', 0):.0%}" if cov else "—", f"{cov.get('marked', 0)}/{cov.get('numbers', 0)} 个数字带标记"),
                 ("异议", f"{len(objs)}", f"成立 {up} · 驳回 {dis} · 未裁决 {len(objs) - up - dis}")]
        tiles = "".join(f'<div class="kpi"><div class="lab">{a}</div><div class="val">{b}</div><div class="sub">{c}</div></div>' for a, b, c in stats)
        if not self.final and not self.hold:
            return ('<section class="chapter" id="ch-verify"><div class="kicker">附录 B</div><h1>核验记录：结论与异议</h1>'
                    '<p class="draft-flag">初稿：核验尚未进行。</p></section>')
        # The desk names objections by ledger number (F-…), this table by claim (C-…-O1): give both.
        table_id = {o.get("fid"): o["id"] for _, o in objs if o.get("fid")}
        named = [f"{table_id[f]}（{f}）" if f in table_id else f for f in self.hold]
        held = ("<p class='draft-flag'>初稿：以下阻断异议还没有裁决，裁决之前本报告不能定稿："
                + html.escape("、".join(named)) + "。</p>") if self.hold else ""
        rows = ""
        for c, o in objs:
            ru = o.get("ruling") or "未裁决"
            cls = "bad" if ru == "成立" else "ok" if ru == "驳回" else "gray"
            fid = f"<br><span class='fid'>{html.escape(o['fid'])}</span>" if o.get("fid") else ""
            rows += (f"<tr><td>{html.escape(o['id'])}{fid}</td><td>{html.escape(o['by'])}<br>{html.escape(o['severity'])}</td><td>{inline(c['text'])}</td>"
                     f"<td>{inline(o['text'])}</td><td>{html.escape(o.get('stance') or '')} {inline(o.get('response') or '')}</td>"
                     f"<td><span class='badge {cls}'>{html.escape(str(ru))}</span> {inline(o.get('ruling_note') or '')}</td></tr>")
        otab = (f'<table class="ledger"><thead><tr><th>编号</th><th>提出</th><th>针对的结论</th><th>异议</th><th>回应</th><th>裁决</th></tr></thead>'
                f"<tbody>{rows}</tbody></table>") if rows else "<p>没有异议。</p>"
        crow = ""
        STATUS = {"open": ("未受质疑", "gray"), "challenged": ("受质疑", "mid"), "defended": ("已辩护", "ok"),
                  "upheld": ("异议成立", "bad"), "revised": ("已修订", "mid")}
        for c in claims:
            if c["importance"] not in ("决定性", "重要") and not c["objections"]:
                continue
            st, cls = STATUS.get(c["status"], (c["status"], "gray"))
            ck = "".join(f"<span class='badge {'ok' if k['ok'] else 'bad'}'>{'✓' if k['ok'] else '✗'}</span> {html.escape(k['detail'])}<br>"
                         for k in c["checks"])
            ver = f"<br><span class='badge gray'>复核：{html.escape(c['verdict'])}</span>" if c.get("verdict") else ""
            text = inline(c.get("revised_text") or c["text"]) + (f"<br><em>原文：{inline(c['text'])}</em>" if c.get("revised_text") else "")
            crow += (f"<tr><td>{c['id']}</td><td>{html.escape(ROLES.get(re.split(r'[#~]', c['role'])[0], (c['role'],))[0])}<br>"
                     f"{html.escape(str(c['tag']))} · {html.escape(str(c['importance']))}</td><td>{text}</td><td>{ck}{html.escape(c.get('calc') or '')}</td>"
                     f"<td><span class='badge {cls}'>{html.escape(str(st))}</span>{ver}</td></tr>")
        ctab = (f'<table class="ledger"><thead><tr><th>编号</th><th>角色</th><th>结论</th><th>机器检查</th><th>状态</th></tr></thead>'
                f"<tbody>{crow}</tbody></table>")
        rv, ch = self.out("reviewer"), self.out("challenger")
        indep = self.st.get("independent_review")
        note = ("复核员与挑战者使用与作者不同的模型家族：独立复核。" if indep else
                "<b class='draft-flag'>本次复核不是独立的：作者与复核员使用了同一类模型。</b>")
        return f"""<section class="chapter" id="ch-verify"><div class="kicker">附录 B</div><h1>核验记录：结论与异议</h1>
{held}<p>{note} 复核员：{html.escape(rv.get('_meta', {}).get('model', '—'))}；挑战者：{html.escape(ch.get('_meta', {}).get('model', '—'))}。
机器检查：每个引用来源的数字都在所引来源的原文里查找；每个“计算”都按给出的算式复算。</p>
<div class="stats">{tiles}</div>
<h2>复核结论</h2>{md(rv.get('summary_md'))}
<h2>反方案例</h2>{md(ch.get('counter_case_md'))}
<h2>异议与裁决</h2>{otab}
<h2>决定性与重要结论</h2>{ctab}</section>"""

    # ---- assemble ----
    def html(self, pages: dict) -> str:
        self.n = [0, 0]
        css = (HERE / "report.css").read_text(encoding="utf-8")
        css = css.replace('"招商银行 600036.SS · 研究报告"', json.dumps(f"{self.name} {self.code} · 研究报告", ensure_ascii=False))
        css = css.replace('"2026-12-11"', json.dumps(self.date))
        body = self.cover() + self.guide(pages) + self.chapters() + self.appendix() + self.verification()
        return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
                f'<meta http-equiv="Content-Security-Policy" content="{CSP}"><title>{html.escape(self.title())}</title>'
                f"<style>{css}{EXTRA_CSS}</style></head><body>{body}<script>{FIT_JS}</script></body></html>")

    def title(self) -> str:
        return f"{self.name} {self.code} 研究报告（{self.date}）"

    def data(self) -> dict:
        return {"title": self.title(), "final": self.final, "hold": self.hold, "symbol": self.code, "name": self.name, "date": self.date,
                "rating": self.rating, "rating_en": self.rating_en, "price": self.price, "spec": self.spec,
                "decision": {k: self.pm.get(k) for k in ("horizon", "fair_value", "final_plan", "cover", "chain",
                                                          "executive_summary_md", "thesis_md", "change_conditions_md")},
                "valuation_rows": self.out("equity").get("valuation_rows"), "sources": self.sources,
                "checks": self.st.get("checks"), "coverage": self.st.get("coverage"),
                "independent_review": self.st.get("independent_review")}


# ------------------------------------------------------------------------------------------------
def print_pdf(html_path: Path, pdf_path: Path):
    edge = settings()["paths"]["edge"]  # Edge or Chrome (config.find_browser)
    if not edge or not Path(edge).is_file():
        raise RuntimeError("没有找到 Microsoft Edge 或 Google Chrome，无法生成 PDF。装上其中一个，或在 config.toml 的 "
                           "[paths] edge 里写上浏览器的路径。")
    profile = Path(tempfile.gettempdir()) / "research_desk_edge_profile"
    cmd = [edge, "--headless", "--disable-gpu", "--no-first-run", "--no-default-browser-check", f"--user-data-dir={profile}",
           "--no-pdf-header-footer", "--generate-pdf-document-outline", f"--print-to-pdf={pdf_path}", html_path.as_uri()]
    pdf_path.unlink(missing_ok=True)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=240, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    deadline, last = time.time() + 240, -1
    while time.time() < deadline:
        time.sleep(1.0)
        if not pdf_path.exists():
            continue
        size = pdf_path.stat().st_size
        if size > 0 and size == last:
            try:
                PdfReader(str(pdf_path)).pages[0]
                return
            except Exception:  # noqa: BLE001
                pass
        last = size
    raise RuntimeError(f"Edge did not write the PDF (exit {r.returncode}): {r.stderr[-500:]}")


def chapter_pages(pdf_path: Path) -> dict:
    reader = PdfReader(str(pdf_path))
    norm = lambda s: re.sub(r"\s+", "", s)  # noqa: E731
    pages = {}
    keys = {"最终决策": "decision", "研究经理裁决": "research", "交易员方案": "trader", "论点检验": "thesis",
            "股票研究": "equity", "估值明细": "valuation", "量化研究": "quant", "宏观背景": "macro", "风险分析": "risk",
            "多空辩论": "debate", "风控辩论": "riskdebate", "来源、方法与免责声明": "appendix", "核验记录": "verify",
            "目录与阅读指南": "contents"}

    def walk(items):
        for it in items:
            if isinstance(it, list):
                walk(it)
                continue
            t = norm(it.title)
            for k, v in keys.items():
                if v not in pages and (t.startswith(k) or (k == "最终决策" and t.startswith("投资组合经理最终决策"))):
                    pages[v] = reader.get_destination_page_number(it) + 1
    walk(reader.outline)
    return pages


def build_report(run, final: bool) -> dict:
    rep = Report(run, final)
    out = run.dir / "report"
    out.mkdir(exist_ok=True)
    (out / "report.json").write_text(json.dumps(rep.data(), ensure_ascii=False, indent=2), encoding="utf-8")
    html_path = out / "report.html"
    stem = f"{rep.name}_{rep.code.split('.')[0]}_研究报告_{rep.date}" + ("" if final else "_初稿")
    safe = re.sub(r"[^\w.-]", "_", stem)
    pdf = out / f"{safe}.pdf"
    tmp = out / "_pass.pdf"
    html_path.write_text(rep.html({}), encoding="utf-8")
    pages = {}
    try:
        print_pdf(html_path, tmp)
        pages = chapter_pages(tmp)
        html_path.write_text(rep.html(pages), encoding="utf-8")
        print_pdf(html_path, tmp)
        w = PdfWriter(clone_from=PdfReader(str(tmp)))
        w.add_metadata({"/Title": rep.title(), "/Author": "Research Desk（TradingAgents 团队协作）",
                        "/Subject": "股票研究、量化、宏观、风险、多空辩论、风控与独立核验；仅供研究参考，不构成投资建议",
                        "/Keywords": f"{rep.name}, {rep.code}, TradingAgents, Research Desk"})
        with open(pdf, "wb") as fh:
            w.write(fh)
        tmp.unlink(missing_ok=True)
        n = len(PdfReader(str(pdf)).pages)
    except Exception as e:  # noqa: BLE001
        run.warn(f"PDF 打印失败（HTML 可用）：{e}")
        pdf, n = None, 0
    info = {"html": str(html_path.relative_to(run.dir)), "pdf": str(pdf.relative_to(run.dir)) if pdf else None,
            "pages": n, "final": final, "chapter_pages": pages, "built": time.strftime("%Y-%m-%d %H:%M:%S")}
    run.update(lambda s: s.update(report=info))
    return info
