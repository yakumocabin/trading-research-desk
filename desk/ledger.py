"""Project-numbered tasks, decisions and findings for a research run."""
from __future__ import annotations

import json
import re

from . import org
from .projects import next_id
from .store import Run, _write_json, now


def read(run: Run) -> dict:
    file = run.dir / "ledger.json"
    with run.lock:
        return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"tasks": [], "decisions": []}


def _save(run: Run, book: dict) -> None:
    _write_json(run.dir / "ledger.json", book)


def level(severity: str, importance: str) -> str:
    if severity == "致命" or (severity == "重要" and importance == "决定性"):
        return "blocking"
    return "advisory"


def findings(run: Run) -> dict:
    rows = []
    counts = {"blocking": 0, "advisory": 0}
    for claim in run.claims():
        for o in claim["objections"]:
            status = {"成立": "upheld", "驳回": "dismissed"}.get(o.get("ruling"))
            status = status or ("answered" if o.get("response") or o.get("status") == "answered" else "open")
            severity = o.get("level") or level(o["severity"], claim["importance"])
            row = {k: o.get(k) for k in ("fid", "id", "by", "severity", "kind", "text", "response", "stance",
                                         "ruling", "ruling_note", "t")}
            row.update(claim_id=claim["id"], claim_text=claim["text"], claim_role=claim["role"],
                       by_role={"用户": "user", "你": "user", "复核员": "reviewer", "挑战者": "challenger"}.get(o["by"], o["by"]),
                       level=severity, status=status)
            rows.append(row)
            if status in ("open", "answered"):
                counts[severity] += 1
    return {"findings": rows, "open": counts}


def summary(run: Run) -> dict:
    rows = read(run)["tasks"]
    fs = findings(run)
    return dict(tasks=len(rows), working=sum(t["status"] == "working" for t in rows),
                proposed=sum(t["status"] == "proposed" for t in rows),
                findings=dict(open_blocking=fs["open"]["blocking"], open_advisory=fs["open"]["advisory"],
                              total=len(fs["findings"])))


def _task(pid: str, role_id: str, detail: str, created: str) -> dict:
    owner = re.split("[#~]", role_id)[0]
    pos = org.POSITIONS[owner]
    channel = org.channel_for(role_id)
    return dict(id=next_id(pid, "T"), title=detail.splitlines()[0][:80] if detail else pos["name"],
                owner=owner, kind="pipeline", stage="verify" if channel == "verify" or "~revision" in role_id else pos["stage"],
                channel=channel, status="queued", holder=None, model=None, vendor=None, created=created,
                started=None, finished=None, seconds=None, origin="pipeline", role_id=role_id,
                detail=detail, result_md="", claims=[], sources=[],
                review=dict(status="none" if channel == "verify" else "pending", task=None, findings=[]),
                reviews=None, parent=None, error=None)


def new_task(run: Run, role_id: str, detail: str, **fields) -> dict:
    with run.lock:
        book = read(run)
        row = _task(run.state()["project"], role_id, detail, now())
        row.update(fields)
        book["tasks"].append(row)
        _save(run, book)
        return row


def update_task(run: Run, tid: str, **fields) -> None:
    with run.lock:
        book = read(run)
        next(t for t in book["tasks"] if t["id"] == tid).update(fields)
        _save(run, book)


def close_active(run: Run, status: str, *, pipeline_only: bool = False) -> None:
    with run.lock:
        book = read(run)
        changed = False
        for t in book["tasks"]:
            if t["status"] in ("working", "queued") and (not pipeline_only or t["kind"] == "pipeline"):
                t.update(status=status, finished=now())
                changed = True
        if changed:
            _save(run, book)
        def close_roster(s):
            for row in s["roster"].values():
                if row.get("status") == "working":
                    row.update(status=status, finished=now())
        run.update(close_roster)


def result_fields(output: dict, claims: list[dict]) -> dict:
    body = "\n\n".join(v for k, v in output.items() if k.endswith("_md") and isinstance(v, str))
    sources = {sid for c in claims for sid in re.findall(r"S\d+", str(c.get("sources", [])))}
    return dict(result_md=body or output.get("one_liner") or "", claims=[c["id"] for c in claims],
                sources=sorted(sources, key=lambda s: int(s[1:])))


def decision(run: Run, kind: str, by: str, text: str, stage: str, refs: list[str] | None = None) -> dict:
    with run.lock:
        book = read(run)
        if refs:
            existing = next((x for x in book["decisions"] if x["kind"] == kind and x["refs"] == refs), None)
            if existing:
                return existing
        row = dict(id=next_id(run.state()["project"], "D"), kind=kind, by=by, text=text, stage=stage,
                   t=now(), refs=refs or [])
        book["decisions"].append(row)
        _save(run, book)
        run.event("system", "decision", text, decision=row["id"], stage=stage)
        return row


def _reviews(book: dict, fs: list[dict]) -> None:
    reviewer = next((t["id"] for t in reversed(book["tasks"]) if t["owner"] == "reviewer" and t["status"] == "done"), None)
    for t in book["tasks"]:
        if t["kind"] != "pipeline" or t["review"]["status"] == "none" or t["status"] != "done":
            continue
        upheld = [f["fid"] for f in fs if f["claim_id"] in t["claims"] and f["status"] == "upheld"]
        t["review"] = dict(status="objected" if upheld else "passed", task=reviewer, findings=upheld)


def review(run: Run) -> None:
    with run.lock:
        book = read(run)
        _reviews(book, findings(run)["findings"])
        _save(run, book)


def rebuild(run: Run) -> bool:
    """Backfill missing records without changing historical events or reallocating existing IDs."""
    with run.lock:
        state = run.state()
        pid = state["project"]
        claims = run.claims()
        changed = False
        for c in claims:
            for o in c["objections"]:
                if not o.get("fid"):
                    o["fid"] = next_id(pid, "F")
                    changed = True
                if not o.get("level"):
                    o["level"] = level(o["severity"], c["importance"])
                    changed = True
        if changed:
            run.save_claims(claims)
        if (run.dir / "ledger.json").exists():
            return changed
        book = read(run)
        events = run.events()
        starts = {e["who"]: e["t"] for e in events if e["kind"] == "working"}
        posts = {e["who"]: e for e in events if e["kind"] == "post"}
        first_starts, first_posts = {}, {}
        for e in events:
            if e["kind"] == "working":
                first_starts.setdefault(e["who"], e)
            elif e["kind"] == "post":
                first_posts.setdefault(e["who"], e)
        roster = dict(state["roster"])
        order = list(roster)
        revised = bool(run.role_output("portfolio_manager_v1")) and "portfolio_manager" in roster
        if revised:
            # v1 kept the original decision as portfolio_manager_v1 and wrote the revision over portfolio_manager. Number
            # them in the order they happened: the original where the decision was made, the revision after the ruling.
            roster["portfolio_manager_v1"] = {}
            order[order.index("portfolio_manager")] = "portfolio_manager_v1"
            order.append("portfolio_manager")
        for role_id in order:
            row = roster[role_id]
            original = "portfolio_manager" if role_id == "portfolio_manager_v1" else role_id
            if re.split("[#~]", original)[0] not in org.POSITIONS:
                continue
            out = run.role_output(role_id) or {}
            meta = row | out.get("_meta", {})
            post = posts.get(original, {})
            is_v1 = role_id == "portfolio_manager_v1"
            started = (first_starts.get(original, {}).get("t") if is_v1 else starts.get(original))
            t = _task(pid, original, out.get("one_liner") or row.get("name", ""), started or state["created"])
            owned = [c for c in claims if c["role"] == original]
            if original == "portfolio_manager" and revised:
                posted = post.get("claims", [])  # the last post is the revision's
                owned = [c for c in owned if (c["id"] in posted) == (not is_v1)]
            t.update(holder=meta.get("provider"), model=meta.get("model"), status="done" if out else row.get("status", "failed"),
                     vendor=meta.get("vendor") or {"openai": "gpt", "anthropic": "claude"}.get(meta.get("family"), "other"),
                     started=started, finished=(first_posts.get(original, {}) if is_v1 else post).get("t"),
                     seconds=meta.get("seconds"), **result_fields(out, owned))
            if original == "portfolio_manager" and revised and not is_v1:
                t["stage"] = "verify"
            book["tasks"].append(t)
            kind = None
            if original == "portfolio_manager" and out:
                kind = "revision" if revised and not is_v1 else "final"
            elif "~ruling" in role_id and out:
                kind = "ruling"
            if kind:
                book["decisions"].append(dict(id=next_id(pid, "D"), kind=kind, by=org.POSITIONS[t["owner"]]["name"],
                                              text=out.get("one_liner") or out.get("rating") or t["title"], stage=t["stage"],
                                              t=t["finished"] or state["updated"], refs=[t["id"]]))
        if state["stages"]["verify"]["status"] == "done":
            _reviews(book, findings(run)["findings"])
        _save(run, book)
        return True
