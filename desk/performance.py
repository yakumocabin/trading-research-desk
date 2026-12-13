"""Evidence quality, review outcomes and benchmark-relative rating history."""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, timedelta

from . import config, ledger, org, prices, projects
from .ground import BENCH, market_of
from .providers import registry
from .store import Run


def ratio(num, den):
    return num / den if den else None


def verdict(rating: str, days: int, excess: float | None) -> str:
    if days < 20 or excess is None:
        return "too_early"
    hit = {"买入": excess > 0, "增持": excess > 0, "持有": abs(excess) <= 0.050000000001,
           "减持": excess < 0, "卖出": excess < 0}.get(rating)
    return "too_early" if hit is None else "hit" if hit else "miss"


def track(run: Run, state: dict, quotes: dict) -> dict:
    spec, result = state["spec"], state["result"]
    sym, day = spec["symbol"], spec.get("date") or state["created"][:10]
    bench = BENCH[market_of(sym)]
    file = run.dir / "ground" / "prices.json"
    historical = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}

    def points(symbol):
        values = {}
        for series in (historical.get(symbol, {}), quotes.get(symbol, {})):
            values.update({d[:10]: v for d, v in zip(series.get("dates", []), series.get("close", []))
                           if isinstance(v, (int, float)) and v > 0})
        return values
    stock, benchmark = points(sym), points(bench)
    before = max((d for d in stock if d <= day), default=None)
    end = max(stock, default=None)
    price, last = stock.get(before), stock.get(end)
    days = sum(d > day for d in stock)
    def benchmark_at(d):
        return benchmark.get(max((b for b in benchmark if d and b <= d), default=None))
    start_b, end_b = benchmark_at(before), benchmark_at(end)
    ret = last / price - 1 if last and price else None
    bench_ret = end_b / start_b - 1 if start_b and end_b else None
    excess = ret - bench_ret if ret is not None and bench_ret is not None else None
    fair = result.get("fair_value") or {}
    return dict(run=run.id, project=state["project"], name=spec.get("name") or sym, date=day, rating=result.get("rating"),
                rating_en=result.get("rating_en"),
                price=price, fair_low=fair.get("low"), fair_high=fair.get("high"), now=last, now_date=end,
                ret=ret, bench_ret=bench_ret, excess=excess, days=days, verdict=verdict(result.get("rating"), days, excess))


def report(project: str | None = None, days: int = 30) -> dict:
    cutoff = (date.today() - timedelta(days=days-1)).isoformat()
    # The all-coverage view leaves out sandbox projects and cloned sample runs: they reuse real runs or test
    # arbitrary holders, and would double-count ratings and distort position stats. Asking for a project shows all its runs.
    kinds = {p["id"]: p.get("kind") for p in projects.all_projects()}
    rows = [r for r in Run.all() if r["created"][:10] >= cutoff and
            (r["project"] == project if project else not r.get("sample") and kinds.get(r["project"]) != "沙盒")]
    symbols = {r["symbol"] for r in rows if r.get("result")}
    quotes = prices.series(symbols | {BENCH[market_of(sym)] for sym in symbols})
    pnames = {p["id"]: p["name"] for p in projects.all_projects()}
    feedback_file = config.DATA / "feedback.jsonl"
    votes = {}
    if feedback_file.exists():
        for line in feedback_file.read_text(encoding="utf-8").splitlines():
            try:
                f = json.loads(line)
            except ValueError:
                continue
            if f["t"][:10] >= cutoff:
                votes.setdefault(f["run"], []).append(f)
    stats = {r: dict(id=r, name=p["name"], holders=[], vendor=None, done=0, passed=0, reviewed=0,
                     reworked=0, flagged=0, feedback=0) for r, p in org.POSITIONS.items()}
    counters = Counter()
    history, recognition = [], []
    for row in rows:
        run = Run(row["id"])
        state = run.state()
        counters.update({k: v for k, v in (state.get("checks") or {}).items() if isinstance(v, int)})
        counters["marked"] += (state.get("coverage") or {}).get("marked", 0)
        counters["coverage_total"] += (state.get("coverage") or {}).get("numbers", 0)
        if state.get("independent_review") is not None:
            counters["reviews"] += 1
            counters["independent"] += bool(state["independent_review"])
        if state.get("result"):
            history.append(track(run, state, quotes))
        tasks = ledger.read(run)["tasks"]
        owners = {t["id"]: t["owner"] for t in tasks}
        for t in tasks:
            if t["status"] != "done" or t["owner"] not in stats:
                continue
            s = stats[t["owner"]]
            s["done"] += 1
            if t.get("model") and t["model"] not in s["holders"]:
                s["holders"].append(t["model"])
            s["vendor"] = s["vendor"] or t.get("vendor")
            review = t["review"]["status"]
            s["reviewed"] += review in ("passed", "objected")
            s["passed"] += review == "passed"
        if run.id in votes:
            events = {e["seq"]: e for e in run.events()}
            for f in votes[run.id]:
                ev = events.get(f.get("seq"), {})
                owner = owners.get(f.get("task") or ev.get("task")) or ev.get("role") or ev.get("who")
                if owner in stats:
                    stats[owner]["feedback"] += f["value"]
        original = {o["fid"]: o for c in run.claims() for o in c["objections"] if "fid" in o}
        for f in ledger.findings(run)["findings"]:
            if f["level"] == "blocking" and (state.get("report") or {}).get("final"):
                finished = (state.get("report") or {}).get("built") or state.get("finished") or state["updated"]
                if f["t"][:19].replace("T", " ") <= finished[:19].replace("T", " "):
                    counters["blocking"] += 1
                    resolved = original.get(f["fid"], {}).get("ruled_at") or f["t"]
                    counters["resolved"] += (f["status"] in ("upheld", "dismissed") and
                                             resolved[:19].replace("T", " ") <= finished[:19].replace("T", " "))
            if f["status"] != "upheld":
                continue
            author = re.split("[#~]", f["claim_role"])[0]
            if author in stats:
                stats[author]["reworked"] += 1
            role = f["by_role"]
            if role in stats:
                stats[role]["flagged"] += 1
                if f["level"] == "blocking":
                    vendor = original.get(f["fid"], {}).get("vendor") or next((
                        t["vendor"] for t in reversed(tasks) if t["owner"] == role and t["status"] == "done"), "other")
                    recognition.append(dict(role=role, name=stats[role]["name"], vendor=vendor, run=run.id,
                                            project_name=pnames[row["project"]], fid=f["fid"], text=f["text"]))
    for role, s in stats.items():
        rate = ratio(s.pop("passed"), s.pop("reviewed"))
        s["first_pass"] = rate
        good = rate is not None and rate >= .9
        s["level"] = "L2" if s["done"] >= 30 and good else "L1"
        if s["feedback"] < 0 or (rate is not None and rate < .6):
            standing = "improve"
        elif good and s["done"] >= 3:
            standing = "strong"
        else:
            standing = "steady" if any(s[k] for k in ("done", "feedback", "reworked", "flagged")) else None
        s["standing"] = standing
        if not s["vendor"]:
            holder = org.assignment(role, projects.get(project) if project else None)[0]
            p = registry().get(holder)
            s["vendor"] = p.vendor if p else "other"
    def item(label, num, den):
        value = ratio(num, den)
        return dict(label=label, value=value) if value is not None else dict(label=label, value=None, note="样本不足")
    objectives = [
        dict(title="每个数字可追溯", items=[item("引用的数字在来源中找到", counters["numbers_found"], counters["numbers"]),
                                  item("算式复算一致", counters["calcs_ok"], counters["calcs"]),
                                  item("正文数字带标记", counters["marked"], counters["coverage_total"])]),
        dict(title="复核独立且有效", items=[item("作者与复核员来自不同厂商", counters["independent"], counters["reviews"]),
                                  item("阻断异议在定稿前解决", counters["resolved"], counters["blocking"])]),
        dict(title="评级经得起检验", items=[item("满 20 个交易日的评级方向命中", sum(t["verdict"] == "hit" for t in history),
                                      sum(t["verdict"] != "too_early" for t in history))])]
    return dict(window_days=days, project=project, objectives=objectives, positions=list(stats.values()),
                track_record=history, recognition=recognition)
