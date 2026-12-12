"""A research run on disk: state, events, sources, claims-and-objections ledger, role outputs.

runs/<id>/
  run.json        state: spec card, stages, roster, status
  events.jsonl    everything that happened, in order (the team-room feed)
  sources.json    S1..Sn: every document a number may cite (script outputs, web facts)
  claims.json     the ledger: claims with their checks and objections
  ground/         script outputs copied into the run
  roles/          each role's parsed output (<role>.json)
  calls/          every model call: prompt and raw answer
  report/         report.json, report.html, the PDF
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from .config import settings
from .privacy import redact

STAGES = ["frame", "ground", "ideas", "plan", "build", "verify"]
STAGE_ZH = {"frame": "Frame 立题", "ground": "Ground 取证", "ideas": "Ideas 专家", "plan": "Plan 决策",
            "build": "Build 成稿", "verify": "Verify 核验"}

_LOCKS: dict[str, threading.RLock] = {}
_LISTENERS: dict[str, list] = {}
_GLOBAL = threading.Lock()


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def runs_dir() -> Path:
    return Path(settings()["paths"]["runs_dir"])


def replace_file(src, dst, attempts: int = 40) -> None:
    """os.replace, retried for up to two seconds. On Windows a replace fails while any other handle has the target
    open (a status poll reading run.json, an antivirus scan), and that once failed a run in the middle of Build."""
    for left in range(attempts - 1, -1, -1):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if not left:
                raise
            time.sleep(0.05)


def _write_json(p: Path, data) -> None:
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    replace_file(tmp, p)


class Run:
    def __init__(self, run_id: str):
        self.id = run_id
        self.dir = runs_dir() / run_id
        with _GLOBAL:
            self.lock = _LOCKS.setdefault(run_id, threading.RLock())

    # ---- creation / loading ----
    @classmethod
    def create(cls, spec: dict, mode: str = "auto", client: str = "", project: str | None = None) -> "Run":
        from .projects import assign
        coverage = assign(spec, project)
        spec = coverage["defaults"] | redact(spec)
        sym = re.sub(r"[^A-Za-z0-9.]", "_", spec["symbol"]).upper()
        rid = f"{datetime.now():%Y%m%d-%H%M%S}_{sym}_{uuid.uuid4().hex[:4]}"
        r = cls(rid)
        for sub in ("ground", "roles", "calls", "report"):
            (r.dir / sub).mkdir(parents=True, exist_ok=True)
        state = {"id": rid, "created": now(), "updated": now(), "status": "queued", "mode": mode,
                 "project": coverage["id"], "sample": False, "blocked": None,
                 "client": client, "stage": None, "spec": spec,
                 "stages": {s: {"status": "pending"} for s in STAGES},
                 "roster": {}, "warnings": [], "error": None, "result": None, "seq": 0}
        _write_json(r.dir / "run.json", state)
        _write_json(r.dir / "sources.json", [])
        _write_json(r.dir / "claims.json", [])
        _write_json(r.dir / "ledger.json", {"tasks": [], "decisions": []})
        r.event("system", "run_created", f"新研究：{spec['symbol']}（{'逐阶段确认' if mode == 'gated' else '自动'}）")
        return r

    @classmethod
    def all(cls) -> list[dict]:
        out = []
        for d in sorted(runs_dir().glob("*/run.json"), reverse=True):
            try:
                s = json.loads(d.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            out.append({k: s.get(k) for k in ("id", "created", "updated", "status", "stage", "mode", "result", "project", "sample")}
                       | {"symbol": s["spec"].get("symbol"), "name": s["spec"].get("name")})
        return out

    def exists(self) -> bool:
        return (self.dir / "run.json").exists()

    # ---- state ----
    def state(self) -> dict:
        with self.lock:
            return json.loads((self.dir / "run.json").read_text(encoding="utf-8"))

    def update(self, fn) -> dict:
        """fn(state) mutates the state in place."""
        with self.lock:
            s = self.state()
            fn(s)
            s["updated"] = now()
            _write_json(self.dir / "run.json", s)
            return s

    def set(self, **kw) -> dict:
        return self.update(lambda s: s.update(kw))

    def stage_status(self, stage: str, status: str, **extra) -> None:
        def fn(s):
            s["stages"][stage].update({"status": status, **extra, f"{status}_at": now()})
            if status == "running":
                s["stage"] = stage
        self.update(fn)
        self.event("system", "stage", f"{STAGE_ZH[stage]}：{ {'running': '开始', 'done': '完成', 'paused': '等待确认', 'failed': '失败', 'skipped': '跳过'}.get(status, status)}",
                   stage=stage, status=status)

    def roster(self, role_id: str, **kw) -> None:
        self.update(lambda s: s["roster"].setdefault(role_id, {}).update(kw))

    def warn(self, text: str) -> None:
        text = redact(text)  # warnings can quote script output, and run.json keeps them
        self.update(lambda s: s["warnings"].append(text) if text not in s["warnings"] else None)
        self.event("system", "warning", text)

    # ---- events ----
    def event(self, who: str, kind: str, text: str, **data) -> dict:
        with self.lock:
            st_path = self.dir / "run.json"
            s = json.loads(st_path.read_text(encoding="utf-8"))
            s["seq"] = s.get("seq", 0) + 1
            from .org import channel_for
            row = s["roster"].get(who, {})
            ev = {"channel": channel_for(who), "task": row.get("task"), "role": row.get("role"),
                  "model": row.get("model"), "vendor": row.get("vendor"), "seq": s["seq"], "t": now(), "who": who, "kind": kind, "text": redact(text), **redact(data)}
            _write_json(st_path, s)
            log = self.dir / "events.jsonl"
            line = json.dumps(ev, ensure_ascii=False) + "\n"
            if log.exists() and log.stat().st_size:
                with open(log, "rb") as fh:
                    fh.seek(-1, os.SEEK_END)
                    if fh.read(1) != b"\n":
                        line = "\n" + line  # the last line was cut short by a crash: start a fresh one
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(line)
        for q in list(_LISTENERS.get(self.id, [])):
            try:
                q.put_nowait(ev)
            except Exception:  # noqa: BLE001
                pass
        return ev

    def events(self, after: int = 0) -> list[dict]:
        p = self.dir / "events.jsonl"
        if not p.exists():
            return []
        out = []
        with self.lock:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines:
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue  # a line cut short by a crash mid-write: skip it rather than make the run (and startup) unreadable
            if ev["seq"] > after:
                out.append(ev)
        return out

    def listen(self, q) -> None:
        _LISTENERS.setdefault(self.id, []).append(q)

    def unlisten(self, q) -> None:
        if q in _LISTENERS.get(self.id, []):
            _LISTENERS[self.id].remove(q)

    # ---- sources ----
    def sources(self) -> list[dict]:
        return json.loads((self.dir / "sources.json").read_text(encoding="utf-8"))

    def add_source(self, title: str, origin: str, as_of: str, file: str | None = None, kind: str = "数据",
                   url: str | None = None, text: str | None = None) -> str:
        """kind: 数据 (script output from a data feed) · 计算 (computed by a tool) · 网络 (web report)."""
        with self.lock:
            src = self.sources()
            for e in src:
                # Two web facts from one article share a title, so a text source matches only with the same text:
                # otherwise the second fact's [S#] would point at the first fact's words.
                if e["title"] == title and e.get("file") == file and e.get("text") == text:
                    return e["id"]
            sid = f"S{len(src) + 1}"
            e = {"id": sid, "title": title, "origin": origin, "as_of": as_of, "kind": kind}
            if file:
                e["file"] = file
            if url:
                e["url"] = url
            if text is not None:
                e["text"] = text
            src.append(e)
            _write_json(self.dir / "sources.json", src)
            return sid

    def source_text(self, sid: str) -> str:
        for e in self.sources():
            if e["id"] == sid:
                if e.get("file"):
                    p = self.dir / e["file"]
                    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
                return e.get("text", "")
        return ""

    # ---- claims ledger ----
    def claims(self) -> list[dict]:
        return json.loads((self.dir / "claims.json").read_text(encoding="utf-8"))

    def save_claims(self, claims: list[dict]) -> None:
        with self.lock:
            _write_json(self.dir / "claims.json", claims)

    def add_claims(self, role: str, stage: str, items: list[dict], task: str | None = None) -> list[dict]:
        with self.lock:
            claims = self.claims()
            prefix = ROLE_PREFIX.get(re.split(r"[#~]", role)[0], role[:3].upper())
            # Continue after the highest number in use. Counting the claims instead reused a number whenever an
            # empty claim had taken one, and an objection could then land on the wrong claim.
            used = [int(m[1]) for c in claims if (m := re.fullmatch(rf"C-{re.escape(prefix)}-(\d+)", c["id"]))]
            n = max(used, default=0)
            added = []
            for it in items:
                if not isinstance(it, dict) or not str(it.get("text", "")).strip():
                    continue
                n += 1
                c = {"id": f"C-{prefix}-{n}", "role": role, "stage": stage, "t": now(),
                     "text": str(it.get("text", "")).strip(), "tag": it.get("tag", "推断"),
                     "importance": it.get("importance", "一般"), "sources": it.get("sources", []) or [],
                     "numbers": it.get("numbers", []) or [], "calc": it.get("calc") or "",
                     "result": it.get("result"), "status": "open", "checks": [], "objections": []}
                if task:
                    c["task"] = task
                claims.append(c)
                added.append(c)
            self.save_claims(claims)
        return added

    def add_objection(self, claim_id: str, by: str, text: str, severity: str = "重要", kind: str = "",
                      level: str | None = None, *, vendor: str | None = None, task: str | None = None) -> dict:
        from .ledger import level as finding_level
        from .projects import next_id
        with self.lock:
            claims = self.claims()
            for c in claims:
                if c["id"] == claim_id:
                    o = {"id": f"{claim_id}-O{len(c['objections']) + 1}", "by": by, "t": now(), "text": text,
                         "severity": severity, "kind": kind, "status": "open", "response": None, "ruling": None}
                    o["fid"] = next_id(self.state()["project"], "F")
                    o["level"] = level or finding_level(severity, c["importance"])
                    if vendor:
                        o["vendor"] = vendor
                    if task:
                        o["task"] = task
                    c["objections"].append(o)
                    c["status"] = "challenged"
                    self.save_claims(claims)
                    actor = {"用户": "user", "复核员": "reviewer", "挑战者": "challenger"}.get(by, by)
                    fields = {k: o[k] for k in ("task", "vendor") if k in o}
                    self.event(actor, "finding", text, fid=o["fid"], level=o["level"], claim_id=claim_id, **fields)
                    return o
        raise KeyError(claim_id)

    # ---- role outputs ----
    def role_path(self, role: str) -> Path:
        return self.dir / "roles" / f"{role}.json"

    def role_output(self, role: str) -> dict | None:
        p = self.role_path(role)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def save_role_output(self, role: str, data: dict) -> None:
        _write_json(self.role_path(role), data)

    def call_log(self, role: str, prompt: str, answer: str, provider: str, seconds: float) -> None:
        with self.lock:
            n = len(list((self.dir / "calls").glob("*.prompt.txt"))) + 1
            stem = self.dir / "calls" / f"{n:02d}_{role}"
            stem.with_suffix(".prompt.txt").write_text(redact(prompt), encoding="utf-8")
            stem.with_suffix(".answer.txt").write_text(f"<!-- {redact(provider)}, {seconds:.0f}s -->\n{redact(answer)}", encoding="utf-8")


ROLE_PREFIX = {"director": "FR", "equity": "EQ", "quant": "QT", "macro": "MA", "risk": "RK", "bull": "BU",
               "bear": "BE", "research_manager": "RM", "trader": "TR", "aggressive": "AG", "conservative": "CO",
               "neutral": "NE", "thesis": "TH", "portfolio_manager": "PM", "reviewer": "RV", "challenger": "CH",
               "web_researcher": "WEB", "user": "US"}


def pid_alive(pid) -> bool:
    """Is that process still running? (Windows: OpenProcess + GetExitCodeProcess; never signals it.)"""
    if not pid:
        return False
    if os.name != "nt":
        try:
            os.kill(int(pid), 0)
            return True
        except OSError:
            return False
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def wait_until(pred, timeout: float, step: float = 1.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    return pred()
