"""Research Desk client (standard library only). Copy this file into any project.

    from research_desk_client import Desk
    desk = Desk()                                   # token from RESEARCH_DESK_TOKEN or data/api_token.txt
    run = desk.create("600036.SS", question="现在值得增持吗？")
    for ev in desk.stream(run["id"]):               # live team-room events
        print(ev["who"], ev["text"])
    print(desk.get(run["id"])["result"])            # rating, fair value, plan, objections
    desk.download_pdf(run["id"], "report.pdf")

Gated runs pause after each stage: desk.advance(run_id, spec_patch={"peers": [...]}).
Object to a claim: desk.object(run_id, "C-PM-2", "止损价低于 0.8 倍 P/B，与正文不一致").
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_URL = "http://127.0.0.1:8765"
TOKEN_FILE = Path(__file__).resolve().parent.parent / "data" / "api_token.txt"


class DeskError(RuntimeError):
    pass


class Desk:
    def __init__(self, url: str | None = None, token: str | None = None, timeout: float = 60):
        self.url = (url or os.environ.get("RESEARCH_DESK_URL") or DEFAULT_URL).rstrip("/")
        self.token = token or os.environ.get("RESEARCH_DESK_TOKEN") or (
            TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else "")
        self.timeout = timeout

    # ---- plumbing ----
    def _req(self, method: str, path: str, body=None, raw=False):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", **({"Content-Type": "application/json"} if data else {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                payload = r.read()
        except urllib.error.HTTPError as e:
            raise DeskError(f"{e.code} {e.read().decode('utf-8', 'replace')}") from None
        return payload if raw else json.loads(payload.decode("utf-8"))

    # ---- runs ----
    def health(self) -> dict:
        return self._req("GET", "/api/health")

    def providers(self) -> dict:
        return self._req("GET", "/api/providers")

    def create(self, symbol: str, *, mode: str = "auto", question: str | None = None, position: str | None = None,
               horizon: str | None = None, rf: float | None = None, peers: list[str] | None = None,
               debate_rounds: int | None = None, risk_rounds: int | None = None, client: str = "python-client", **extra) -> dict:
        body = {"symbol": symbol, "mode": mode, "client": client, **extra}
        for k, v in (("horizon", horizon), ("debate_rounds", debate_rounds), ("risk_rounds", risk_rounds),
                     ("question", question), ("position", position), ("rf", rf), ("peers", peers)):
            if v is not None:
                body[k] = v
        return self._req("POST", "/api/runs", body)

    def runs(self, project: str | None = None) -> list[dict]:
        query = "?" + urllib.parse.urlencode({"project": project}) if project else ""
        return self._req("GET", "/api/runs" + query)["runs"]

    def get(self, run_id: str) -> dict:
        return self._req("GET", f"/api/runs/{run_id}")

    def events(self, run_id: str, after: int = 0) -> list[dict]:
        return self._req("GET", f"/api/runs/{run_id}/events?after={after}")["events"]

    def claims(self, run_id: str) -> list[dict]:
        return self._req("GET", f"/api/runs/{run_id}/claims")["claims"]

    def sources(self, run_id: str) -> list[dict]:
        return self._req("GET", f"/api/runs/{run_id}/sources")["sources"]

    def role(self, run_id: str, role: str) -> dict:
        return self._req("GET", f"/api/runs/{run_id}/roles/{urllib.request.quote(role)}")

    def report_json(self, run_id: str) -> dict:
        return self._req("GET", f"/api/runs/{run_id}/report.json")

    def download_pdf(self, run_id: str, path: str) -> str:
        Path(path).write_bytes(self._req("GET", f"/api/runs/{run_id}/report.pdf", raw=True))
        return path

    # ---- interaction ----
    def advance(self, run_id: str, spec_patch: dict | None = None, note: str | None = None) -> dict:
        return self._req("POST", f"/api/runs/{run_id}/advance", {"spec_patch": spec_patch, "note": note})

    def object(self, run_id: str, claim_id: str, text: str, severity: str = "重要", process_now: bool = True,
               level: str | None = None) -> dict:
        return self._req("POST", f"/api/runs/{run_id}/objections",
                         {"claim_id": claim_id, "text": text, "severity": severity, "process_now": process_now, "level": level})

    def cancel(self, run_id: str) -> dict:
        return self._req("POST", f"/api/runs/{run_id}/cancel")

    def resume(self, run_id: str) -> dict:
        return self._req("POST", f"/api/runs/{run_id}/resume")

    def meta(self) -> dict:
        return self._req("GET", "/api/meta")

    def hub(self) -> dict:
        return self._req("GET", "/api/hub")

    def quota(self) -> dict:
        return self._req("GET", "/api/quota")

    def working(self) -> list[dict]:
        return self._req("GET", "/api/working")["items"]

    def org(self) -> dict:
        return self._req("GET", "/api/org")

    def update_position(self, position: str, holder: str, backups: list[str]) -> dict:
        return self._req("PUT", f"/api/org/{position}", {"holder": holder, "backups": backups})

    def refresh_providers(self) -> dict:
        return self._req("POST", "/api/providers/refresh")

    def projects(self) -> list[dict]:
        return self._req("GET", "/api/projects")["projects"]

    def project(self, pid: str) -> dict:
        return self._req("GET", f"/api/projects/{pid}")

    def create_project(self, name: str, symbol: str = "", kind: str = "个股") -> dict:
        return self._req("POST", "/api/projects", {"name": name, "symbol": symbol, "kind": kind})

    def patch_project(self, pid: str, **changes) -> dict:
        return self._req("PATCH", f"/api/projects/{pid}", changes)

    def clone(self, run_id: str, project: str) -> dict:
        return self._req("POST", f"/api/projects/{project}/clone", {"run": run_id})

    def tasks(self, run_id: str) -> list[dict]:
        return self._req("GET", f"/api/runs/{run_id}/tasks")["tasks"]

    def decisions(self, run_id: str) -> list[dict]:
        return self._req("GET", f"/api/runs/{run_id}/decisions")["decisions"]

    def findings(self, run_id: str) -> dict:
        return self._req("GET", f"/api/runs/{run_id}/findings")

    def stop(self, run_id: str) -> dict:
        return self._req("POST", f"/api/runs/{run_id}/stop")

    def stop_all(self) -> dict:
        return self._req("POST", "/api/stop-all")

    def feedback(self, run_id: str, value: int, *, seq: int | None = None, task: str | None = None,
                 note: str = "") -> dict:
        return self._req("POST", f"/api/runs/{run_id}/feedback", {"value": value, "seq": seq, "task": task, "note": note})

    def chat(self, run_id: str, text: str, channel: str = "all", to: list[str] | None = None,
             mode: str = "brief") -> dict:
        return self._req("POST", f"/api/runs/{run_id}/chat", dict(text=text, channel=channel, to=to or [], mode=mode))

    def to_tasks(self, run_id: str, channel: str = "all") -> dict:
        return self._req("POST", f"/api/runs/{run_id}/chat/to-tasks", {"channel": channel})

    def create_task(self, run_id: str, title: str, owner: str, kind: str = "analysis", detail: str = "",
                    approve: bool = False) -> dict:
        return self._req("POST", f"/api/runs/{run_id}/tasks", dict(title=title, owner=owner, kind=kind,
                                                                   detail=detail, approve=approve))

    def approve_task(self, run_id: str, tid: str) -> dict:
        return self._req("POST", f"/api/runs/{run_id}/tasks/{tid}/approve")

    def reject_task(self, run_id: str, tid: str) -> dict:
        return self._req("POST", f"/api/runs/{run_id}/tasks/{tid}/reject")

    def revise(self, run_id: str, note: str = "") -> dict:
        return self._req("POST", f"/api/runs/{run_id}/revise", {"note": note})

    def inbox(self) -> dict:
        return self._req("GET", "/api/inbox")

    def today(self) -> dict:
        return self._req("GET", "/api/today")

    def add_today(self, text: str, tag: str = "") -> dict:
        return self._req("POST", "/api/today", dict(text=text, tag=tag))

    def update_today(self, ident: str, **fields) -> dict:
        return self._req("PATCH", f"/api/today/{ident}", fields)

    def delete_today(self, ident: str) -> dict:
        return self._req("DELETE", f"/api/today/{ident}")

    def clear_today(self) -> dict:
        return self._req("POST", "/api/today/clear")

    def commander(self, after: int = 0) -> dict:
        return self._req("GET", f"/api/commander?after={after}")

    def ask_commander(self, text: str) -> dict:
        return self._req("POST", "/api/commander", {"text": text})

    def clear_commander(self) -> dict:
        return self._req("DELETE", "/api/commander")

    def performance(self, project: str | None = None, days: int = 30) -> dict:
        query = {"days": days}
        if project:
            query["project"] = project
        return self._req("GET", "/api/performance?" + urllib.parse.urlencode(query))

    def repository(self, q: str = "", project: str | None = None) -> dict:
        query = {"q": q}
        if project:
            query["project"] = project
        return self._req("GET", "/api/repository?" + urllib.parse.urlencode(query))

    # ---- waiting ----
    def stream(self, run_id: str, after: int = 0):
        """Yield events as they happen (server-sent events); ends when the run is finished, paused or failed."""
        req = urllib.request.Request(f"{self.url}/api/runs/{run_id}/stream?after={after}",
                                     headers={"Authorization": f"Bearer {self.token}"})
        with urllib.request.urlopen(req, timeout=3600) as r:
            for raw in r:
                line = raw.decode("utf-8").rstrip("\n")
                if not line.startswith("data: "):
                    continue
                ev = json.loads(line[6:])
                yield ev
                if ev["kind"] in ("done", "error", "cancelled", "gate", "interrupted", "blocked", "stopped"):
                    return

    def wait(self, run_id: str, poll: float = 10, timeout: float = 4 * 3600) -> dict:
        """Poll until the run is done, failed, cancelled or paused; return its state."""
        end = time.time() + timeout
        while time.time() < end:
            s = self.get(run_id)
            if s["status"] in ("done", "failed", "cancelled", "paused", "interrupted", "blocked", "stopped"):
                return s
            time.sleep(poll)
        raise DeskError("timed out waiting for the run")


if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    d = Desk()
    print(d.health())
    for r in d.runs()[:10]:
        print(r["id"], r["status"], (r.get("result") or {}).get("rating"))
