"""Search local reports (title and full text) and the full text of registered sources."""
from __future__ import annotations

import html
import re

from . import projects
from .store import Run

# Plain text of each report, keyed by file path and kept until the file changes.
_TEXT: dict[str, tuple[float, str]] = {}


def _report_text(run: Run, report: dict) -> str:
    rel = report.get("html")
    if not rel:
        return ""
    p = run.dir / rel
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return ""
    hit = _TEXT.get(str(p))
    if hit and hit[0] == mtime:
        return hit[1]
    raw = p.read_text(encoding="utf-8", errors="replace")
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    raw = re.sub(r'(?is)<sup class="mk[^"]*">.*?</sup>', "", raw)  # evidence markers: S12, 计算, 推断
    raw = re.sub(r"(?i)</?(?:span|b|strong|em|i|a|sup|sub|mark|small|code)\b[^>]*>", "", raw)  # inline: no gap
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)))
    _TEXT[str(p)] = (mtime, text)
    return text


def _snippet(text: str, needle: str, width: int = 36) -> str:
    i = text.casefold().find(needle)
    if i < 0:
        return ""
    a, b = max(0, i - width), min(len(text), i + len(needle) + width)
    return ("…" if a else "") + text[a:b].strip() + ("…" if b < len(text) else "")


def search(q: str = "", project: str | None = None) -> dict:
    needle = q.strip().casefold()
    reports, sources = [], []
    total = 0
    names = {p["id"]: p["name"] for p in projects.all_projects()}
    for row in Run.all():
        if project and row["project"] != project:
            continue
        run = Run(row["id"])
        state = run.state()
        spec = state["spec"]
        result = state.get("result") or {}
        base = dict(run=run.id, project=state["project"], project_name=names.get(state["project"], ""))
        report = state.get("report") or {}
        title = " ".join(str(spec.get(k) or "") for k in ("name", "symbol", "date")) + " 研究报告"
        snippet = ""
        if report and needle and needle not in title.casefold():
            snippet = _snippet(_report_text(run, report), needle)
        if report and (needle in title.casefold() or snippet):
            reports.append(dict(**base, name=spec.get("name") or spec["symbol"], symbol=spec["symbol"], date=spec.get("date"),
                                rating=result.get("rating"), rating_en=result.get("rating_en"), fair_value=result.get("fair_value"),
                                snippet=snippet,
                                pdf=f"/api/runs/{run.id}/report.pdf" if report.get("pdf") else None,
                                html=f"/api/runs/{run.id}/report.html" if report.get("html") else None))
        for s in run.sources():
            if needle and needle not in s["title"].casefold() and needle not in run.source_text(s["id"]).casefold():
                continue
            total += 1
            if len(sources) < 200:
                sources.append(dict(**base, sid=s["id"], **{k: s.get(k) for k in ("title", "kind", "origin", "as_of", "url")}))
    return dict(reports=reports, sources=sources, total_sources=total)
