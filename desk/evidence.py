"""Machine checks on numbers: is a cited number in its cited source, does a calculation recompute, how many
numbers in the text carry a source marker.

Markers in role text:  [S3] from source S3 · [计算] computed (formula in the claim's calc) · [推断] judgement.
"""
from __future__ import annotations

import ast
import math
import operator
import re
from functools import lru_cache

MARK = re.compile(r"\[(S\d+(?:\s*[,，、]\s*S\d+)*|计算|推断)\]")
# A number may follow Chinese text directly ("净利润增长12.5%"). \w would count the Chinese character as part of a
# word and skip the number, so only ASCII letters, digits, "_" and "." before it rule it out (S12, Q3, v2.5 stay out).
NUM = re.compile(r"(?<![A-Za-z0-9_.])[-+−]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![A-Za-z0-9_.])[-+−]?\d+(?:\.\d+)?")


def _decimals(v) -> int:
    s = f"{v}"
    if "e" in s.lower():
        return 4
    return len(s.split(".")[1]) if "." in s else 0


@lru_cache(maxsize=256)
def numbers_in(text: str) -> tuple[float, ...]:
    out = []
    for m in NUM.finditer(text):
        t = m.group(0).replace(",", "").replace("−", "-")
        try:
            out.append(float(t))
        except ValueError:
            pass
    return tuple(out)


def find_number(value, text: str, unit: str = "") -> bool:
    """True if the text holds a number that rounds to value (at value's precision), also allowing the
    usual rescalings: fractions shown as %, and large amounts in thousands / millions / 亿 / billions."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return False
    d = _decimals(value)
    tol = 0.5 * 10 ** (-d) + 1e-9
    scales = [1.0, 100.0, 0.01]
    if abs(v) >= 1:
        scales += [1e-3, 1e-4, 1e-6, 1e-8, 1e-9, 1e-12, 1e3, 1e4, 1e6, 1e8, 1e9]
    for x in numbers_in(text):
        for k in scales:
            if abs(x * k - v) <= tol * max(1.0, 1.0 if k == 1 else 1.0):
                return True
    return False


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Mod: operator.mod}
_FUNCS = {"min": min, "max": max, "abs": abs, "round": round, "sqrt": math.sqrt, "log": math.log,
          "exp": math.exp, "sum": lambda *a: sum(a)}


def safe_calc(expr: str) -> float:
    expr = expr.replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**").replace("％", "%")
    # Drop thousands separators only (1,234.5); commas between function arguments, as in round(x, 2), stay.
    expr = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", expr)
    expr = re.sub(r"(\d+(?:\.\d+)?)%", r"(\1/100)", expr)

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS:
            return _FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError(f"not allowed in a calculation: {ast.dump(n)[:60]}")
    return float(ev(ast.parse(expr, mode="eval")))


def calc_matches(result, got: float) -> bool:
    try:
        r = float(result)
    except (TypeError, ValueError):
        return False
    d = _decimals(result)
    tol = max(0.5 * 10 ** (-d), abs(r) * 0.002) + 1e-9
    return abs(got - r) <= tol or abs(got * 100 - r) <= tol or abs(got / 100 - r) <= tol


def check_claims(run, claim_ids: set[str] | None = None) -> dict:
    with run.lock:
        return _check_claims(run, claim_ids)


def _check_claims(run, claim_ids: set[str] | None) -> dict:
    """Run the machine checks on every claim; store them on the claim; return a summary."""
    texts = {s["id"]: run.source_text(s["id"]) for s in run.sources()}
    claims = run.claims()
    stats = {"claims": len(claims) if claim_ids is None else len(claim_ids), "numbers": 0, "numbers_found": 0, "numbers_missing": 0,
             "calcs": 0, "calcs_ok": 0, "calcs_bad": 0, "unsourced": 0}
    for c in claims:
        if claim_ids is not None and c["id"] not in claim_ids:
            continue
        checks = []
        for n in c.get("numbers", []):
            ids = re.findall(r"S\d+", str(n.get("source", "")))
            if not ids:
                continue
            stats["numbers"] += 1
            hit = next((s for s in ids if s in texts and find_number(n.get("value"), texts[s], n.get("unit", ""))), None)
            ok = hit is not None
            sid = "、".join(ids)
            stats["numbers_found" if ok else "numbers_missing"] += 1
            known = any(s in texts for s in ids)
            checks.append({"type": "number", "ok": ok, "detail":
                           f"{n.get('label', '')} {n.get('value')}{n.get('unit', '')} "
                           + (f"在 {hit} 中找到" if ok else f"未在 {sid} 中找到" if known else f"来源 {sid} 不存在")})
        if c.get("calc"):
            stats["calcs"] += 1
            try:
                got = safe_calc(c["calc"])
                ok = c.get("result") is None or calc_matches(c["result"], got)
                checks.append({"type": "calc", "ok": ok, "detail": f"{c['calc']} = {got:.6g}"
                               + ("" if ok else f"，与所写结果 {c.get('result')} 不符")})
            except Exception as e:  # noqa: BLE001
                ok = False
                checks.append({"type": "calc", "ok": False, "detail": f"算式无法复算：{c['calc']}（{e}）"})
            stats["calcs_ok" if ok else "calcs_bad"] += 1
        if c.get("tag") == "数据" and not c.get("sources"):
            stats["unsourced"] += 1
            checks.append({"type": "source", "ok": False, "detail": "标为数据，但没有引用来源"})
        c["checks"] = checks
    run.save_claims(claims)
    return stats


SKIP_NUM_BEFORE = re.compile(r"(第\s*$|图\s*$|表\s*$|S$|§\s*$)")


def marker_coverage(md: str) -> dict:
    """Share of numbers in a text that have a marker ([S#], [计算], [推断]) before the clause ends.
    Years, dates, list numbers, chapter/figure numbers and table cells are not counted."""
    total = marked = 0
    unmarked: list[str] = []
    for line in md.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", "|", "<", "```")):
            continue
        s = re.sub(r"^(\d+\.|[-*])\s+", "", s)
        s = re.sub(r"\d{4}-\d{2}(-\d{2})?", "", s)
        for m in NUM.finditer(s):
            tok = m.group(0)
            pre = s[max(0, m.start() - 3):m.start()]
            if SKIP_NUM_BEFORE.search(pre):
                continue
            try:
                f = float(tok.replace(",", "").replace("−", "-"))
            except ValueError:
                continue
            if f.is_integer() and 1990 <= f <= 2100 and "." not in tok:
                continue
            total += 1
            rest = s[m.end():]
            stop = re.search(r"[。；;！？\n]", rest)
            window = rest[: stop.start() if stop else 200]
            if MARK.search(window):
                marked += 1
            elif len(unmarked) < 12:
                unmarked.append(s[max(0, m.start() - 12): m.end() + 12])
    return {"numbers": total, "marked": marked, "share": (marked / total) if total else 1.0, "examples": unmarked}
