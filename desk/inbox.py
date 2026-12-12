"""One definition of actionable items for the inbox and project badges."""
from __future__ import annotations

from . import ledger, prices, projects
from .store import STAGE_ZH, Run


def triggers(run: Run, plan: dict, quote: dict) -> list[dict]:
    last = quote.get("last")
    out = []
    for kind, entries in (("entry", plan.get("entries") or []), ("stop", [plan.get("stop") or {}])):
        for e in entries:
            target = e.get("price")
            if isinstance(target, (int, float)):
                out.append(dict(label=e.get("label") or ("止损" if kind == "stop" else "入场"), kind=kind, price=target,
                                last=last, last_date=quote.get("last_date"), hit=isinstance(last, (int, float)) and last <= target))
    return out


def items(project: dict, rows: list[dict], quotes: dict) -> tuple[list[dict], list[dict]]:
    result, levels = [], []
    plan_seen = False
    for row in rows:
        if row["project"] != project["id"]:
            continue
        run = Run(row["id"])
        state = run.state()
        api = "/api/runs/" + run.id
        board = f"#/r/{run.id}/tasks"

        def action(label, url, method="GET"):
            return dict(label=label, url=url, method=method, body={})

        def add(kind, title, detail, actions, suffix="", stamp=None):
            result.append(dict(id=f"{kind}:{run.id}{suffix}", kind=kind, run=run.id, project=project["id"],
                               project_name=project["name"], title=title, detail=detail, t=stamp or state["updated"],
                               actions=actions))

        status = state["status"]
        if status == "paused":
            stage = state.get("waiting_after") or state["stage"]
            approve = action("批准继续", api + "/advance", "POST")
            approve["body"] = {"stage": stage}  # an inbox loaded earlier cannot approve a later gate
            add("gate", f"{STAGE_ZH.get(stage, stage)} 完成，等你批准", "可以先在规格卡里改同业、无风险利率或问题。",
                [approve])
        if status == "blocked":
            reasons = [x["reason"] for x in (state.get("blocked") or {}).get("roles", [])]
            add("blocked", "岗位不可用", "；".join(reasons), [action("打开组织", "#/org"), action("继续", api + "/resume", "POST")])
        if status in ("failed", "interrupted"):
            add(status, "运行失败" if status == "failed" else "运行中断", state.get("error") or "",
                [action("从断点继续", api + "/resume", "POST")])
        hold = (state.get("report_hold") or {}).get("blocking") or []
        if status == "done" and hold:
            add("hold", f"报告停在初稿：{len(hold)} 条阻断异议待裁决", "、".join(hold[:6]) + "。逐条裁决后点「定稿」，或重新复核。",
                [action("去裁决", f"#/r/{run.id}/claims"), action("重新复核", api + "/reverify", "POST")],
                stamp=(state.get("report_hold") or {}).get("since"))
        tasks = ledger.read(run)["tasks"]
        pending = [t for t in tasks if t["status"] == "proposed"]
        if pending:
            add("tasks", f"{len(pending)} 个任务等待批准", "、".join(t["title"] for t in pending),
                [action("去批准", board)], stamp=pending[-1]["created"])
        objected = [t for t in tasks if t["kind"] in ("analysis", "compute") and t["review"]["status"] == "objected"]
        if objected:
            blocking = {f["fid"] for f in ledger.findings(run)["findings"] if f["level"] == "blocking" and f["status"] != "dismissed"}
            for t in objected:
                if blocking.intersection(t["review"]["findings"]):
                    add("rework", "任务复核有阻断异议", t["title"], [action("打开任务", board)], ":" + t["id"])
        plan = (state.get("result") or {}).get("plan")
        if plan and not plan_seen:
            plan_seen = True
            levels = triggers(run, plan, quotes.get(state["spec"]["symbol"], {}))
            for i, level in enumerate(levels):
                if level["hit"] and not state.get("sample"):  # a cloned copy would repeat the original's alerts
                    add("trigger", level["label"] + "已触发", f"收盘价 {level['last']}，触发价 {level['price']}",
                        [action("新一轮研究", "#/p/" + project["id"])], f":{i}", level["last_date"])
    return result, levels


def snapshot(rows: list[dict] | None = None) -> dict:
    rows = Run.all() if rows is None else rows
    quotes = prices.series(r["symbol"] for r in rows if (r.get("result") or {}).get("plan"))
    out = [item for p in projects.all_projects() for item in items(p, rows, quotes)[0]]
    out.sort(key=lambda x: x["t"] or "", reverse=True)
    return {"count": len(out), "items": out}
