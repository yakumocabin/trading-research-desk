"""Read-only views for the desk and project pages."""
from __future__ import annotations

import json

from . import inbox, ledger, org, prices, projects
from .store import Run

ACTIVE = {"queued", "running", "paused"}
NEEDS = {"blocked", "paused", "failed", "interrupted"}


def working() -> list[dict]:
    items = []
    for row in Run.all():
        project = projects.get(row["project"])
        for t in ledger.read(Run(row["id"]))["tasks"]:
            if t["status"] == "working":
                items.append(dict(run=row["id"], project=project["id"], project_name=project["name"],
                                  role=t["owner"], name=org.POSITIONS[t["owner"]]["name"], model=t["model"],
                                  vendor=t["vendor"], task=t["id"], title=t["title"], since=t["started"]))
    return items


def _price(run: Run, spec: dict) -> tuple:
    path = run.dir / "ground" / "prices.json"
    if path.exists():
        series = json.loads(path.read_text(encoding="utf-8")).get(spec["symbol"], {})
        if series.get("close"):
            return series["close"][-1], (series.get("dates") or [spec.get("date")])[-1]
    report = run.dir / "report" / "report.json"
    if report.exists():
        data = json.loads(report.read_text(encoding="utf-8"))
        return data.get("price"), data.get("date")
    return None, None


def project_view(project: dict, rows: list[dict], detail: bool = False, quotes: dict | None = None) -> dict:
    runs, history = [], []
    latest = None
    counts = dict(blocking=0, advisory=0)
    if quotes is None:
        quotes = prices.series(r["symbol"] for r in rows if r["project"] == project["id"] and (r.get("result") or {}).get("plan"))
    needs, triggers = inbox.items(project, rows, quotes)
    for row in rows:
        if row["project"] != project["id"]:
            continue
        run = Run(row["id"])
        state = run.state()
        spec = state["spec"]
        result = state.get("result") or {}
        price, _ = _price(run, spec)
        date = spec.get("date") or state["created"][:10]
        runs.append(dict(id=run.id, created=state["created"], status=state["status"], stage=state["stage"],
                         question=spec.get("question"), result=state.get("result"), price=price,
                         has_report=bool((state.get("report") or {}).get("html"))))
        values = dict(run=run.id, rating=result.get("rating"), rating_en=result.get("rating_en"), price=price, date=date)
        if latest is None:
            latest = dict(**values, status=state["status"], stage=state["stage"], fair_value=result.get("fair_value"),
                          one_liner=result.get("one_liner"))
        if result:
            fair = result.get("fair_value") or {}
            history.append(dict(**values, fair_low=fair.get("low"), fair_high=fair.get("high")))
        if detail:
            for k, n in ledger.findings(run)["open"].items():
                counts[k] += n
    view = dict(**project, latest=latest, runs=len(runs), needs_you=len(needs),
                working=any(r["status"] in ("queued", "running") for r in runs))
    if detail:
        view.update(runs=runs, history=history, triggers=triggers, findings_open=counts)
    return view
