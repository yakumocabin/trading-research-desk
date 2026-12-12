"""Structure checks for model output: each role's JSON against what the desk reads from it.

A problem costs one of three things:
- FATAL: the output is unusable as it is (the main text is missing, the rating is not on the scale). The model gets
  one repair request; if the repaired answer still has it, the next source on the position takes over.
- RETRY: the output works but is wrong in a way worth one repair request (a price that is not a number, an objection
  the ruling skipped). After the repair it is accepted, with what is still wrong recorded.
- SOFT: fixed on the spot without asking the model again (a claim's tag outside 数据/计算/推断 becomes 推断, a number
  written as text becomes a number, an empty claim is dropped). Every fix is recorded too.
"""
from __future__ import annotations

import json
import math
import re

from . import roles

FATAL, RETRY, SOFT = "fatal", "retry", "soft"


class F:
    """One field: its kind, whether it must be there, what a bad value costs and how to repair it."""

    def __init__(self, kind, req=True, level=FATAL, choices=(), syn=None, item=None, fields=None, default=None,
                 drop=False):
        self.kind, self.req, self.level, self.choices, self.syn = kind, req, level, tuple(choices), syn or {}
        self.item, self.fields, self.default, self.drop = item, fields or {}, default, drop


def T(req=True, level=FATAL):
    """Text that must not be empty."""
    return F("text", req, level)


def S(req=False, level=SOFT):
    """Any text."""
    return F("str", req, level)


def E(choices, req=True, level=FATAL, syn=None, default=None):
    return F("enum", req, level, choices=choices, syn=syn, default=default)


def N(req=False, level=RETRY):
    """A number; null counts as absent."""
    return F("num", req, level)


def L(item=None, req=True, level=FATAL, drop=False):
    """A list; drop: an unusable item is dropped (SOFT at once, otherwise after the repair request)."""
    return F("list", req, level, item=item, drop=drop)


def D(fields=None, req=True, level=FATAL):
    return F("dict", req, level, fields=fields)


def short(v) -> str:
    text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return text if len(text) <= 24 else text[:23] + "…"


def number(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v if math.isfinite(v) else None
    if isinstance(v, str):
        t = v.strip().replace(",", "")
        if re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)", t):
            return float(t)
    return None


def choose(v, choices, syn):
    if not isinstance(v, str):
        return None
    t = v.strip()
    if t in choices:
        return t
    if t in syn:
        return syn[t]
    hits = [c for c in choices if c in t]
    return hits[0] if len(hits) == 1 else None


class Result:
    def __init__(self, final: bool):
        self.final, self.fatal, self.retry, self.fixes = final, [], [], []
        self.degraded = []  # RETRY problems accepted after the repair request: enough to drop a list item

    def bad(self, level, msg):
        if level == FATAL:
            self.fatal.append(msg)
        elif level == RETRY and not self.final:
            self.retry.append(msg)
        else:  # SOFT, or RETRY after the repair request: accepted as it is, and said
            self.fixes.append(msg)
            if level == RETRY:
                self.degraded.append(msg)


DROP = object()


def walk(f: F, v, where: str, out: Result):
    """The checked value, or DROP when a SOFT field's value is unusable and should go."""
    if v is None or (f.kind in ("text", "str") and isinstance(v, str) and not v.strip() and not f.req):
        if f.req and f.kind == "enum" and f.default is not None and (f.level == SOFT or out.final):
            out.fixes.append(f"{where} 缺失，按「{f.default}」处理")
            return f.default
        if f.req:
            out.bad(f.level, f"{where} 缺失")
        return v
    kind = f.kind
    if kind in ("text", "str"):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return str(v)
        if not isinstance(v, str) or (kind == "text" and not v.strip()):
            if f.level == SOFT:
                out.fixes.append(f"{where} 为空或不是文本，已去掉")
                return DROP
            out.bad(f.level, f"{where} 应为非空文本")
        return v
    if kind == "enum":
        got = choose(v, f.choices, f.syn)
        if got is None:
            if f.default is not None and (f.level == SOFT or out.final):
                out.fixes.append(f"{where}「{short(v)}」不在 {'|'.join(f.choices)} 中，按「{f.default}」处理")
                return f.default
            if f.level == SOFT:
                out.fixes.append(f"{where}「{short(v)}」不在 {'|'.join(f.choices)} 中，已去掉")
                return DROP
            out.bad(f.level, f"{where} 应为 {'|'.join(f.choices)} 之一，收到「{short(v)}」")
            return v
        if got != v:
            out.fixes.append(f"{where}「{short(v)}」按「{got}」处理")
        return got
    if kind == "num":
        n = number(v)
        if n is None:
            if f.level == SOFT:
                out.fixes.append(f"{where}「{short(v)}」不是数字，已去掉")
                return DROP
            out.bad(f.level, f"{where} 应为数字，收到「{short(v)}」")
            return v
        if isinstance(v, str):
            out.fixes.append(f"{where}「{short(v)}」已转为数字")
        return n
    if kind == "list":
        if not isinstance(v, list):
            if f.level == SOFT:
                out.fixes.append(f"{where} 不是列表，已去掉")
                return DROP
            out.bad(f.level, f"{where} 应为列表")
            return v
        if f.item is None:
            return v
        kept = []
        for i, x in enumerate(v):
            sub = Result(out.final)
            y = walk(f.item, x, f"{where}[{i + 1}]", sub)
            why = sub.fatal + sub.retry + sub.degraded
            if (y is DROP or why) and f.drop and (f.level == SOFT or out.final or not (sub.fatal or sub.retry)):
                out.fixes.append(f"{where}[{i + 1}] 无效，已舍弃" + (f"（{why[0]}）" if why else ""))
                continue
            out.fatal += sub.fatal
            out.retry += sub.retry
            out.fixes += sub.fixes
            out.degraded += sub.degraded
            if y is not DROP:
                kept.append(y)
        return kept
    if kind == "dict":
        if not isinstance(v, dict):
            if f.level == SOFT:
                out.fixes.append(f"{where} 不是对象，已去掉")
                return DROP
            out.bad(f.level, f"{where} 应为对象")
            return v
        res = dict(v)
        for name, sf in f.fields.items():
            y = walk(sf, v.get(name), f"{where}.{name}" if where else name, out)
            if y is DROP:
                res.pop(name, None)
            elif name in v or y is not None:
                res[name] = y
        return res
    raise ValueError(kind)


RATING = E(tuple(roles.RATINGS))
CLAIMS = L(D({
    "text": T(level=RETRY),
    "tag": E(("数据", "计算", "推断"), level=SOFT, default="推断"),
    "importance": E(("决定性", "重要", "一般"), level=SOFT, default="一般"),
    "sources": L(S(), req=False, level=SOFT),
    "numbers": L(D({"label": S()}, level=SOFT), req=False, level=SOFT, drop=True),
    "calc": S(), "result": N(level=SOFT),
}, level=SOFT), req=False, level=SOFT, drop=True)
PRICE_ROW = D({"label": S(), "price": N()}, level=RETRY)
SEVERITY = E(("致命", "重要", "次要"), level=RETRY, default="重要")
OBJECTION = D({"claim_id": T(level=RETRY), "severity": SEVERITY, "text": T(level=RETRY), "kind": S()}, level=RETRY)
PROPOSAL = D({"summary": S()}, req=False, level=SOFT)

SPECS = {
    "director": D({"name": T(), "peers": L(S()), "key_questions": L(S(), level=RETRY),
                   "valuation_method": E(("fcf_dcf", "residual_income", "multiples")),
                   "web_queries": L(D({"id": S(), "question": T(level=RETRY)}, level=SOFT), req=False, level=SOFT, drop=True),
                   "success_criteria": L(S(), req=False, level=SOFT), "one_liner": S()}),
    "web_researcher": D({"facts": L(D({"answer": T(level=RETRY), "url": T(level=RETRY), "as_of": S(), "value": N(level=SOFT)},
                                      level=RETRY), drop=True),
                         "not_found": L(S(), req=False, level=SOFT), "one_liner": S()}),
    # The assumptions an equity setup must give are checked by pipeline.missing_setup, which asks for them itself.
    "equity_setup": D({"method": E(("fcf_dcf", "residual_income", "multiples")), "peers": L(S(), req=False, level=RETRY),
                       "one_liner": S()}),
    "equity": D({"report_md": T(), "valuation_md": T(level=RETRY),
                 "valuation_rows": L(D({"method": T(level=RETRY), "low": N(), "base": N(), "high": N(), "point": N()},
                                       level=RETRY), drop=True),
                 "fair_value": D({"low": N(), "high": N()}, req=False, level=RETRY),
                 "kpis": L(D({"label": T(level=RETRY)}, level=SOFT), req=False, level=SOFT, drop=True),
                 "data_gaps": L(S(), req=False, level=SOFT), "claims": CLAIMS, "one_liner": S()}),
    "quant": D({"report_md": T(), "levels": D({k: N(level=SOFT) for k in ("last_close", "sma50", "sma200", "atr")},
                                             req=False, level=RETRY),
                "sentiment": D({"band": E(("偏多", "中性", "偏空"), level=SOFT), "score": N(level=SOFT)}, req=False, level=SOFT),
                "claims": CLAIMS, "one_liner": S()}),
    "macro": D({"report_md": T(), "claims": CLAIMS, "one_liner": S()}),
    "risk": D({"report_md": T(), "risk_table": L(D({"risk": T(level=RETRY)}, level=SOFT), req=False, level=SOFT, drop=True),
               "claims": CLAIMS, "one_liner": S()}),
    "debate": D({"turn_md": T(), "rebuts": L(S(), req=False, level=SOFT), "claims": CLAIMS, "one_liner": S()}),
    "research_manager": D({"rating": RATING, "rationale_md": T(), "strategy_md": T(level=RETRY),
                           "debate_table": L(D(level=SOFT), req=False, level=SOFT, drop=True), "claims": CLAIMS,
                           "one_liner": S()}),
    "trader": D({"action": RATING, "plan_md": T(), "entries": L(PRICE_ROW, level=RETRY),
                 "stop": D({"price": N()}, level=RETRY), "claims": CLAIMS, "one_liner": S()}),
    "riskturn": D({"turn_md": T(), "proposal": PROPOSAL, "claims": CLAIMS, "one_liner": S()}),
    "neutral": D({"turn_md": T(), "proposal": PROPOSAL,
                  "plans_table": L(D(level=SOFT), req=False, level=SOFT, drop=True), "claims": CLAIMS, "one_liner": S()}),
    "thesis": D({"variant_md": T(level=RETRY), "premortem_md": T(level=RETRY), "verdict_md": T(),
                 "triggers": L(D({"name": T(level=RETRY), "line": N(req=True), "lo": N(req=True), "hi": N(req=True),
                                  "now": N(), "side": E(("high", "low"), level=RETRY)}, level=RETRY), drop=True),
                 "variant_table": L(D(level=SOFT), req=False, level=SOFT, drop=True), "claims": CLAIMS, "one_liner": S()}),
    "portfolio_manager": D({
        "rating": RATING, "executive_summary_md": T(), "thesis_md": T(), "change_conditions_md": T(level=RETRY),
        "adopted_risk_plan": E(("激进", "保守", "中性", "自定"), req=False, level=SOFT),
        "fair_value": D({"low": N(), "high": N()}, req=False, level=RETRY),
        "final_plan": D({"entries": L(PRICE_ROW, level=RETRY), "stop": D({"price": N()}, level=RETRY),
                         "review": D(req=False, level=SOFT)}),
        "cover": D({"bullets": L(D({"text": T(level=RETRY)}, level=SOFT), level=SOFT, drop=True),
                    "kpis": L(D({"label": T(level=RETRY)}, level=SOFT), level=SOFT, drop=True),
                    "plan_cards": L(D({"label": T(level=RETRY)}, level=SOFT), level=SOFT, drop=True), "foot": S()},
                   level=RETRY),
        "chain": D({k: S() for k in ("data", "specialists", "debate", "research_manager", "trader", "risk_debate",
                                     "thesis", "portfolio_manager")}, level=RETRY),
        "claims": CLAIMS, "one_liner": S()}),
    "reviewer": D({"verdicts": L(D({"claim_id": T(level=RETRY), "verdict": E(("成立", "有误", "证据不足"), level=RETRY)},
                                   level=SOFT), level=SOFT, drop=True),
                   "objections": L(OBJECTION, level=RETRY, drop=True), "summary_md": T(), "one_liner": S()}),
    "challenger": D({"objections": L(OBJECTION, level=RETRY, drop=True), "counter_case_md": T(), "one_liner": S()}),
    "response": D({"responses": L(D({"objection_id": T(level=RETRY), "text": T(level=RETRY),
                                     "stance": E(("接受", "反驳"), level=RETRY, syn={"部分接受": "接受"}, default="反驳"),
                                     "revised_claim": S()}, level=RETRY), drop=True)}),
    "ruling": D({"rulings": L(D({"objection_id": T(level=RETRY),
                                 "ruling": E(("成立", "驳回"), level=RETRY, syn={"部分成立": "成立", "不成立": "驳回"}),
                                 "note": S()}, level=RETRY), drop=True),
                 "decision_impact": E(("无", "需修订"), syn={"无需修订": "无", "不需修订": "无", "不需要修订": "无",
                                                            "需要修订": "需修订", "修订": "需修订"}),
                 "impact_note": S(), "one_liner": S()}),
    # A room task's analysis (room._execute).
    "task": D({"result_md": T(), "claims": CLAIMS, "one_liner": S()}),
}
ID_FIELDS = {"response": ("responses", "objection_id"), "ruling": ("rulings", "objection_id")}


def check(key: str, data: dict, final: bool = False, expect=None) -> Result:
    """Check and normalise data in place. expect: the objection ids a response or ruling must cover."""
    out = Result(final)
    spec = SPECS.get(key)
    if spec is None:
        return out
    fixed = walk(spec, data, "", out)
    if isinstance(fixed, dict):
        data.clear()
        data.update(fixed)
    if expect and key in ID_FIELDS and isinstance(data.get(ID_FIELDS[key][0]), list):
        listed, field = ID_FIELDS[key]
        got = [x.get(field) for x in data[listed] if isinstance(x, dict)]
        missing = [i for i in expect if i not in got]
        unknown = sorted({str(i) for i in got if i not in expect})
        if missing:
            out.bad(RETRY, "漏掉了这些异议：" + "、".join(missing))
        if unknown:
            out.bad(RETRY, "这些异议编号不在本次清单里：" + "、".join(unknown))
    return out


def parse(key: str, answer: str, final: bool = False, expect=None) -> tuple[dict | None, Result]:
    """The answer's JSON, checked. Not JSON at all counts as a FATAL problem."""
    try:
        data = roles.extract_json(answer)
    except ValueError:
        out = Result(final)
        out.fatal.append("输出不是合法的 JSON 对象")
        return None, out
    if not isinstance(data, dict):
        out = Result(final)
        out.fatal.append("输出不是 JSON 对象")
        return None, out
    return data, check(key, data, final, expect)


def repair_prompt(key: str, out: Result, answer: str) -> str:
    problems = "\n".join(f"- {p}" for p in (out.fatal + out.retry)[:20])
    shape = f"\n\n输出格式：\n{roles.schema(key)}" if key in roles.SCHEMAS else ""
    return ("你上一次的输出不符合要求的格式，问题如下：\n" + problems
            + "\n\n请只修正这些问题，其余内容保持不变，重新输出完整的 JSON 对象（不要省略任何字段，不要有 JSON 以外的文字）。"
            + shape + "\n\n上一次的输出：\n" + answer[:60000])


def summary(items: list[str], n: int = 3) -> str:
    return "；".join(items[:n]) + (f" 等 {len(items)} 处" if len(items) > n else "")
