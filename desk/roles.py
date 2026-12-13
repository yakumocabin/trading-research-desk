"""The team: who plays which part, in which stage, under which brief, returning which JSON.

Briefs come from the trading-agents skill's own reference files at run time (roles.md, specialists.md,
methods.md), so the desk follows the skill as it changes.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from .config import path

ROLES = {
    # id: (中文名, English, stage, lane, provider chain key, ui group)
    "director": ("研究总监", "Research Director", "frame", "立题：确认标的、同业、方法和要查的外部事实；不判断好坏", "default", "frame"),
    "web_researcher": ("网络研究员", "Web Researcher", "ground", "只检索并转述带链接和日期的外部事实，不分析", "web_researcher", "ground"),
    "equity": ("股票研究专家", "Equity Research", "ideas", "业务、业绩、估值：只描述和测量，不下结论", "default", "specialist"),
    "quant": ("量化研究专家", "Quant Research", "ideas", "趋势、动量、价位、收益风险、情绪：只描述和测量", "default", "specialist"),
    "macro": ("宏观策略专家", "Macro Strategy", "ideas", "与这家公司相关的宏观、利率、汇率、政策背景", "default", "specialist"),
    "risk": ("风险分析专家", "Risk Analysis", "ideas", "价格、资产负债表和事件风险，各配一个早期信号", "default", "specialist"),
    "bull": ("多方分析师", "Bull Researcher", "plan", "只提出看多论据并反驳空方", "default", "debate"),
    "bear": ("空方分析师", "Bear Researcher", "plan", "只提出看空论据并反驳多方", "default", "debate"),
    "research_manager": ("研究经理", "Research Manager", "plan", "裁决多空辩论，给出评级和策略", "default", "manager"),
    "trader": ("交易员", "Trader", "plan", "把研究计划变成价位、仓位和止损", "default", "manager"),
    "aggressive": ("激进派分析师", "Aggressive Risk", "build", "为更大仓位和更宽止损辩护", "default", "riskdebate"),
    "conservative": ("保守派分析师", "Conservative Risk", "build", "为更小仓位和更严条件辩护", "default", "riskdebate"),
    "neutral": ("中性派分析师", "Neutral Risk", "build", "权衡两方，提出折中方案", "default", "riskdebate"),
    "thesis": ("论点检验", "Thesis Review", "build", "预期差与事前验尸：用反方检验论点", "default", "manager"),
    "portfolio_manager": ("组合经理", "Portfolio Manager", "build", "最终评级、执行摘要、评级变化条件", "default", "manager"),
    "reviewer": ("复核员", "Reviewer", "verify", "独立复核数字、来源和逻辑", "reviewer", "verify"),
    "challenger": ("挑战者", "Challenger", "verify", "独立提出最强的反方意见", "challenger", "verify"),
}

RATINGS = {"买入": "Buy", "增持": "Overweight", "持有": "Hold", "减持": "Underweight", "卖出": "Sell"}


@lru_cache(maxsize=8)
def _ref(name: str) -> str:
    p = path("skill_dir") / "references" / name
    return p.read_text(encoding="utf-8") if p.exists() else ""


def section(file: str, heading_prefix: str) -> str:
    """The section of a reference file whose heading starts with heading_prefix (to the next same-level heading)."""
    text = _ref(file)
    m = re.search(rf"(?m)^(#+) {re.escape(heading_prefix)}.*$", text)
    if not m:
        return ""
    level = len(m.group(1))
    rest = text[m.end():]
    n = re.search(rf"(?m)^#{{1,{level}}} ", rest)
    return (m.group(0) + rest[: n.start() if n else len(rest)]).strip()


BRIEFS = {
    "equity": [("specialists.md", "Equity Research"), ("roles.md", "4. Fundamentals Analyst")],
    "equity_setup": [("methods.md", "dcf-valuation"), ("methods.md", "relative-valuation"), ("methods.md", "scenario-analysis")],
    "quant": [("specialists.md", "Quant Research"), ("roles.md", "1. Market Analyst"), ("roles.md", "2. Sentiment Analyst")],
    "macro": [("specialists.md", "Macro Strategy"), ("roles.md", "3. News Analyst")],
    "risk": [("specialists.md", "Risk Analysis"), ("methods.md", "risk-assessment")],
    "bull": [("roles.md", "5. Bull Researcher")],
    "bear": [("roles.md", "6. Bear Researcher")],
    "research_manager": [("roles.md", "7. Research Manager")],
    "trader": [("roles.md", "8. Trader")],
    "aggressive": [("roles.md", "9. Aggressive Risk Analyst")],
    "conservative": [("roles.md", "10. Conservative Risk Analyst")],
    "neutral": [("roles.md", "11. Neutral Risk Analyst")],
    "thesis": [("methods.md", "thesis-review")],
    "portfolio_manager": [("roles.md", "12. Portfolio Manager")],
}


def brief(key: str) -> str:
    parts = [section(f, h) for f, h in BRIEFS.get(key, [])]
    parts = [p for p in parts if p]
    return ("以下是 TradingAgents skill 对这个角色的要求（英文原文，照做）：\n\n" + "\n\n".join(parts)) if parts else ""


RULES = """全队规则（每个角色都必须遵守）：
1. 事实数据（价格、财务数字、比率、利率、新闻事实）只用下面「资料」里的内容和前面角色的输出；资料里没有的事实写“缺失”，
   不要估计或补全。
   假设不是事实：增长率、情景 ROE、情景概率、预测年限、目标仓位、触发线等，是你作为分析师的判断，必须由你给出具体数值，
   标 [推断] 并写清依据（以哪些数据为锚）。不允许因为“资料里没有”而把假设留空。
2. 每个数字后面紧跟一个标记：
   [S编号]：数字来自来源清单里的那份资料，例如“现价 42.51 元[S1]”；可以写多个来源 [S1, S4]。
   [计算]：由资料里的数字算出来的，同时必须在 claims 里写出算式（calc）和结果（result），让复核员能复算。
   [推断]：分析判断，不是数据。
   年份、日期、章节号不用标。
3. 只做自己角色的事（见“职责”）。专家只描述和测量，辩论方只提论据，经理才做判断。
4. 中文写作，句子短，结论先行；不写空话套话。金额用这只股票的交易币种：A 股写元、亿元，港股写港元、亿港元，美股写美元、
   亿美元；另有“%”“pp”等单位。公司用另一种货币记账时（比如在香港或美国上市的中国公司用人民币记账），引用财报金额要写明
   币种，和股价、市值、每股价值比较之前先换算成交易币种，并写出汇率和来源。
5. 价格用核验快照（verified_snapshot）里的数字。百分比、倍数保持资料里的精度，不要四舍五入成别的值。
6. claims 是你最重要的 3–8 条结论，会进入“结论与异议”台账，由另一个模型独立复核：
   - numbers 里的 value 要与来源里的写法一致（相同精度），source 写 S 编号；
   - tag=计算 的结论必须给 calc（只用数字和 + - * / ( )）和 result；
   - importance：决定性 / 重要 / 一般。
7. 只输出一个 JSON 对象，不要有任何其他文字，不要用代码块包起来。"""

CLAIMS_SCHEMA = """"claims": [{"text": "一句话结论（含标记）", "tag": "数据|计算|推断", "importance": "决定性|重要|一般",
   "sources": ["S3"], "numbers": [{"label": "现价", "value": 42.51, "unit": "元", "source": "S3"}],
   "calc": "(45.34/42.51-1)*100", "result": 6.66}]"""

SCHEMAS = {
    "director": """{
 "name": "公司中文简称", "name_en": "English name", "sector": "行业（中文）", "industry": "细分行业",
 "is_financial": false, "currency": "CNY",
 "peers": ["同市场可比公司 Yahoo 代码 5–8 个，例如 601166.SS"],
 "valuation_method": "fcf_dcf | residual_income | multiples",
 "method_reason": "为什么用这个方法（银行、保险用 residual_income）",
 "key_questions": ["本次研究要回答的 3–5 个问题"],
 "web_queries": [{"id": "rf", "question": "要上网查的事实，例如：中国 10 年期国债收益率最新值", "why": "用途"}],
 "success_criteria": ["怎样才算研究完成，2–4 条"],
 "one_liner": "一句话说明本次研究的框架"
}
web_queries 最多 6 条：A 股、港股必须包含本币 10 年期国债收益率（id 用 rf）；再加最近一次分红与除息日、近期重大公告或政策、
行业关键指标（例如银行的 LPR、净息差），只查数据源没有的东西。""",
    "web_researcher": """{
 "facts": [{"id": "rf", "question": "原问题", "answer": "一句话答案", "value": 1.51, "unit": "%",
            "as_of": "YYYY-MM-DD", "source_title": "来源标题", "publisher": "机构/媒体", "url": "https://...",
            "quote": "原文中支持这个答案的一句话（不超过 40 字）"}],
 "not_found": ["没查到的问题"],
 "one_liner": "一句话总结查到了什么"
}
每条事实必须有可打开的 url 和日期；查不到就放进 not_found，不要编。优先权威来源（央行、交易所公告、公司公告、彭博、路透、财新）。""",
    "equity_setup": """{
 "method": "fcf_dcf | residual_income | multiples",
 "reason": "选择理由",
 "peers": ["最终用于可比估值的同业代码"],
 "dcf": {"stages": [{"years": 5, "growth_pct": 8}, {"years": 5, "growth_pct": 4}], "tg": 2.5, "discount_pct": null},
 "scenarios": [{"name": "熊", "probability": 0.25, "stages": [{"years": 5, "growth_pct": 3}, {"years": 5, "growth_pct": 2}],
                "terminal_growth_pct": 2.0, "discount_pct": null, "story": "这个情景的故事"}],
 "ri": {"price": 42.51, "currency": "CNY", "b0": 47.14, "b0_note": "每股净资产怎么得到（含来源 S 编号）",
        "payout": 0.35, "payout_note": "来源", "g": 0.025, "years": 10,
        "ke": {"method": "peer_implied | capm | given", "value": null, "rf": 0.0151, "erp": 0.065, "beta": 1.0, "note": ""},
        "alt_ke": 0.08, "roe_now": 0.1349,
        "add_per_share": 0, "add_note": "估值日后、除息前的已宣告股息（没有就 0）",
        "cases": [{"name": "熊", "roe_start": 0.115, "roe_end": 0.085, "probability": 0.25, "story": ""},
                  {"name": "基准", "roe_start": 0.127, "roe_end": 0.11, "probability": 0.5, "story": ""},
                  {"name": "牛", "roe_start": 0.135, "roe_end": 0.125, "probability": 0.25, "story": ""}]},
 "one_liner": "一句话说明估值设定"
}
method=fcf_dcf 时填 dcf 和 scenarios（三个情景，概率和为 1），ri 填 null；method=residual_income 时填 ri，dcf 和
scenarios 填 null。
数据类输入（b0、payout、roe_now、已宣告未除息的股息）要能在资料里找到，写在 note 里并带 S 编号；price 可以填 null，
工具会自动取核验快照收盘价。
假设类输入必须给出数值、不能为 null：g、years、alt_ke、ke.method，以及每个情景的 roe_start、roe_end、probability
（三个概率和为 1）。用资料锚定它们（历史 ROE、一致预期 EPS/每股净资产、同业 ROE），在 story/note 里写依据并标 [推断]。
peers 至少保留 5 家同业：剩余收益模型用同业的 ROE 与市净率反推市场要求的股权成本，并做市净率–ROE 回归。""",
    "equity": """{
 "report_md": "股票研究报告（Markdown，## 小标题：1. 业务 2. 业绩 3. 资产质量/竞争力 4. 估值 5. 结论（描述，不做决策））",
 "valuation_rows": [{"method": "方法名，例如 剩余收益：熊 / 基准 / 牛", "sub": "一句说明", "low": 32.13, "base": 46.88,
                     "high": 55.45, "point": null, "basis": true, "source": "S12"}],
 "fair_value": {"low": 45.0, "high": 47.0, "note": "公允价值区间怎么来的"},
 "kpis": [{"label": "市净率 P/B", "value": "0.91", "unit": "倍", "sub": "同业中位数 0.79 倍", "source": "S5"}],
 "valuation_md": "估值明细章节（Markdown）：方法说明、输入表、情景表、敏感性、同业比较；表格直接用工具输出的数字",
 "data_gaps": ["缺失的数据"],
 %CLAIMS%,
 "one_liner": "一句话：这家公司现在的状态（不做买卖判断）"
}
valuation_rows：每行一种估值方法；basis=true 表示是公允价值的依据（图里蓝色），false 是参照与敏感性（灰色）；
区间用 low/high，单点用 point（或只填 base）；所有数字来自估值工具输出或资料，source 写 S 编号。
kpis 给 6–8 个封面候选指标（现价、估值、股息率、估值倍数、盈利能力、资本/杠杆等）。""",
    "quant": """{
 "report_md": "量化研究报告（Markdown：1. 收益与风险 2. 技术面 3. 情绪与资金 4. 结论（描述））",
 "levels": {"last_close": 0, "sma50": 0, "sma200": 0, "atr": 0, "support": [0], "resistance": [0], "range_note": ""},
 "sentiment": {"band": "偏多|中性|偏空", "score": 5, "confidence": "低|中|高"},
 "data_gaps": [], %CLAIMS%, "one_liner": "一句话"
}""",
    "macro": """{"report_md": "宏观背景报告（Markdown：1. 利率与流动性 2. 政策 3. 市场与风格 4. 对这家公司的含义）",
 "data_gaps": [], %CLAIMS%, "one_liner": "一句话"}""",
    "risk": """{
 "report_md": "风险分析报告（Markdown：每个风险写清 机制、量级、早期信号）",
 "risk_table": [{"risk": "风险", "kind": "价格|资产负债表|事件|政策", "magnitude": "影响有多大", "signal": "早期信号", "source": "S#"}],
 "data_gaps": [], %CLAIMS%, "one_liner": "一句话"
}""",
    "debate": """{"turn_md": "这一轮发言（Markdown，第一人称，逐条回应对方的具体论点）",
 "rebuts": ["被反驳的 claim id，例如 C-BE-2"], %CLAIMS%, "one_liner": "一句话概括本轮立场"}""",
    "research_manager": """{
 "rating": "买入|增持|持有|减持|卖出", "rationale_md": "理由（Markdown，编号列出：决定性论据、对方的有效论据、为什么不是更高/更低评级）",
 "strategy_md": "策略行动（Markdown：目标仓位、分批、触发条件、下调触发）",
 "debate_table": [{"topic": "议题", "bull": "多方观点", "bear": "空方观点", "verdict": "研究经理的判断"}],
 %CLAIMS%, "one_liner": "一句话：评级和主要理由"
}""",
    "trader": """{
 "action": "买入|增持|持有|减持|卖出", "plan_md": "交易员方案（Markdown：理由、入场价、止损、仓位、税费/除息等执行细节）",
 "entries": [{"label": "第一批", "price": 41.40, "size": "标准仓位的 50%", "condition": "限价条件"}],
 "stop": {"price": 37.70, "rule": "收盘价触发；依据"}, "review": {"when": "2027-03", "what": "复核事件"},
 "price_basis_note": "价位口径说明（例如除息后口径），没有就空",
 %CLAIMS%, "one_liner": "一句话：操作、价位、止损"
}
价位必须是绝对价格，依据核验快照、ATR、均线和支撑阻力。""",
    "riskturn": """{"turn_md": "发言（Markdown，逐条回应其他风控方）",
 "proposal": {"summary": "方案一句话", "first_batch": "第一批", "second_batch": "第二批", "stop": "止损"},
 %CLAIMS%, "one_liner": "一句话"}""",
    "neutral": """{"turn_md": "发言（Markdown）",
 "proposal": {"summary": "方案一句话", "first_batch": "第一批", "second_batch": "第二批", "stop": "止损"},
 "plans_table": [{"item": "第一批|第二批|止损|理由", "aggressive": "", "conservative": "", "neutral": ""}],
 %CLAIMS%, "one_liner": "一句话"}""",
    "thesis": """{
 "variant_table": [{"item": "评级|目标价|现价隐含", "consensus": "一致预期/市场", "ours": "本分析"}],
 "variant_md": "预期差（Markdown）", "premortem_md": "事前验尸：一年后亏损的最可能原因，每条带早期信号（Markdown）",
 "triggers": [{"name": "指标名", "now": 2.33, "now_label": "现值 2.33%", "line": 2.5, "side": "high|low",
               "line_label": "下调线 2.50%", "lo": 1.9, "hi": 2.7, "desc": "口径说明", "gap": "距触发线多远",
               "prior": null, "prior_label": "", "up": null, "up_label": "", "zone_label": "下调区"}],
 "verdict_md": "论点是否成立、评级要不要调整（Markdown）", %CLAIMS%, "one_liner": "一句话"
}
triggers 给 3–5 个评级会变化的指标（当前值、触发线、显示范围 lo–hi；side=high 表示高于触发线就触发）。""",
    "portfolio_manager": """{
 "rating": "买入|增持|持有|减持|卖出", "horizon": "6–12 个月",
 "executive_summary_md": "执行摘要（Markdown：仓位、分批、止损、复核节点）",
 "thesis_md": "投资论点（Markdown：决定性证据；风险辩论的结论）",
 "change_conditions_md": "评级变化条件（Markdown：下调条件、上调条件）",
 "adopted_risk_plan": "激进|保守|中性|自定", "fair_value": {"low": 45.0, "high": 47.0},
 "final_plan": {"entries": [{"label": "第一批", "price": 41.40, "size": "", "condition": ""}],
                "stop": {"price": 37.70, "rule": ""}, "review": {"when": "", "what": ""}},
 "cover": {
   "bullets": [{"k": "估值", "text": ""}, {"k": "基本面", "text": ""}, {"k": "风险", "text": ""}, {"k": "操作", "text": ""}],
   "kpis": [{"label": "现价", "value": "42.51", "unit": "元", "sub": "2026-12-11 收盘[S1]"}],
   "plan_cards": [{"label": "第一批", "value": "41.40", "sub": "", "stop": false}],
   "foot": "封面脚注（价位口径等）"
 },
 "chain": {"data": "", "specialists": "", "debate": "", "research_manager": "", "trader": "", "risk_debate": "",
           "thesis": "", "portfolio_manager": ""},
 "revision_note": "如果是根据核验意见的修订版，说明改了什么；否则空",
 %CLAIMS%, "one_liner": "一句话：最终评级与操作"
}
cover.kpis 正好 6 个；cover.bullets 正好 4 条，每条一两句、数字带标记；plan_cards 正好 4 张（两批入场、止损、复核）；
chain 是决策链八个步骤各一句话结论（用于导读页）。""",
    "reviewer": """{
 "verdicts": [{"claim_id": "C-EQ-1", "verdict": "成立|有误|证据不足", "note": "依据"}],
 "objections": [{"claim_id": "C-PM-2", "severity": "致命|重要|次要", "kind": "数字错误|无来源|逻辑|遗漏|口径",
                 "text": "具体异议：哪里错、应该是什么、证据在哪（S 编号）"}],
 "summary_md": "复核结论（Markdown）", "one_liner": "一句话"
}
重点复核：机器检查没通过的数字、决定性和重要的结论、评级和价位是否被证据支持。""",
    "challenger": """{
 "objections": [{"claim_id": "要挑战的 claim id", "severity": "致命|重要|次要", "kind": "逻辑|遗漏|反例|口径",
                 "text": "最强的反方意见，说清楚如果你对了，评级或价位应该怎么变"}],
 "counter_case_md": "反方案例（Markdown）：如果只能给一个相反的评级，理由是什么", "one_liner": "一句话"
}""",
    "response": """{"responses": [{"objection_id": "C-PM-2-O1", "stance": "接受|反驳", "text": "回应，带证据标记",
   "revised_claim": "接受时，修订后的结论；反驳时为空"}]}""",
    "ruling": """{"rulings": [{"objection_id": "C-PM-2-O1", "ruling": "成立|驳回", "note": "理由"}],
 "decision_impact": "无|需修订", "impact_note": "如果需修订：评级、价位或文字要怎么改", "one_liner": "一句话"}""",
}


def schema(key: str) -> str:
    return SCHEMAS[key].replace("%CLAIMS%", CLAIMS_SCHEMA)


CURRENCY_ZH = {"CNY": "人民币元", "HKD": "港元", "USD": "美元"}


def header(role: str, spec: dict) -> str:
    zh, en, stage, lane, *_ = ROLES[role]
    return (f"你是投资研究团队里的「{zh}」（{en}）。职责：{lane}。\n"
            f"标的：{spec.get('name') or ''} {spec['symbol']}；分析日期 {spec.get('date')}；期限 {spec.get('horizon', '6–12 个月')}。"
            + (f"交易币种：{spec['currency']}（{CURRENCY_ZH.get(spec['currency'], spec['currency'])}）。" if spec.get("currency") else "")
            + (f"\n用户持仓：{spec['position']}。" if spec.get("position") else "")
            + (f"\n用户的问题：{spec['question']}" if spec.get("question") else "")
            + (f"\n用户备注：{spec['notes']}" if spec.get("notes") else ""))


def sources_block(run, ids: list[str] | None = None, cap: int = 20000, full: bool = True) -> str:
    """The source list, and the full text of the chosen sources (truncated per source)."""
    src = run.sources()
    lines = ["来源清单（引用时写 [S编号]）："]
    for s in src:
        lines.append(f"- {s['id']}：{s['title']}（{s['origin']}，{s['as_of']}）" + (f" {s['url']}" if s.get("url") else ""))
    if full:
        for s in src:
            if ids is not None and s["id"] not in ids:
                continue
            t = run.source_text(s["id"])
            if len(t) > cap:
                t = t[:cap] + f"\n……（{s['id']} 截断，原文 {len(t)} 字符）"
            lines.append(f"\n<<<{s['id']}：{s['title']}>>>\n{t}\n<<<{s['id']} 结束>>>")
    return "\n".join(lines)


def outputs_block(run, roles: list[str], fields: tuple = ("report_md", "turn_md", "rationale_md", "strategy_md",
                                                          "plan_md", "variant_md", "premortem_md", "verdict_md",
                                                          "executive_summary_md", "thesis_md", "change_conditions_md")) -> str:
    out = []
    claims = run.claims()
    for r in roles:
        o = run.role_output(r)
        if not o:
            continue
        zh = ROLES.get(r.split("#")[0], (r,))[0]
        body = "\n\n".join(str(o[f]) for f in fields if o.get(f))
        # Only the pipeline's own claims: a chat task's claims (marked with its task id) reach a decision only
        # through room.revise, and only once the task has been reviewed.
        mine = [c for c in claims if c["role"] == r and not c.get("task")]
        cl = "\n".join(f"- {c['id']}［{c['tag']}·{c['importance']}］{c['text']}" for c in mine)
        out.append(f"=== {zh}（{r}）===\n{body}\n\n该角色的结论：\n{cl}")
    return "\n\n".join(out)


def extract_json(text: str) -> dict:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("no JSON object in the answer")
    body = t[a:b + 1]
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        body2 = re.sub(r",(\s*[}\]])", r"\1", body)
        return json.loads(body2)
