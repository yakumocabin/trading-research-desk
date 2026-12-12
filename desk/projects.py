"""Coverage projects, project-local numbering and historical run migration."""
from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from threading import RLock

from . import config
from .store import Run, _write_json, now, runs_dir

_LOCK = RLock()
DEFAULTS = {"peers": [], "rf": None, "horizon": "6–12 个月", "debate_rounds": 2, "risk_rounds": 2}
KINDS = ("个股", "行业", "组合", "沙盒")


def _path(pid: str) -> Path:
    if not re.fullmatch(r"p-[\w.-]+", pid):
        raise ValueError("项目编号无效")
    return config.DATA / "projects" / (pid + ".json")


def get(pid: str) -> dict:
    with _LOCK:
        return json.loads(_path(pid).read_text(encoding="utf-8"))


def all_projects() -> list[dict]:
    return [get(p.stem) for p in sorted((config.DATA / "projects").glob("p-*.json"))]


def create(name: str, symbol: str, kind: str = "个股") -> dict:
    symbol = symbol.strip().upper()
    if kind not in KINDS or not name.strip() or (kind == "个股" and not symbol):
        raise ValueError("请填写项目名称、类型和股票代码")
    with _LOCK:
        stem = re.sub(r"[^a-z0-9-]+", "-", symbol.lower().split(".")[0]).strip("-") or "project"
        pid = f"p-{stem}"
        while _path(pid).exists():
            pid = f"p-{stem}-{uuid.uuid4().hex[:6]}"
        p = dict(id=pid, name=name.strip(), kind=kind, symbol=symbol, status="active", created=now(), updated=now(),
                 holders={}, defaults=DEFAULTS.copy(), counters=dict(T=0, D=0, F=0), sample=False)
        _path(pid).parent.mkdir(exist_ok=True, parents=True)
        _write_json(_path(pid), p)
        return p


def assign(spec: dict, pid: str | None = None) -> dict:
    if pid:
        return get(pid)
    sym = spec["symbol"].strip().upper()
    with _LOCK:
        return next((p for p in all_projects() if p["symbol"] == sym and p["kind"] == "个股"), None) or create(
            spec.get("name") or sym, sym)


def patch(pid: str, changes: dict) -> dict:
    from .org import POSITIONS
    from .providers import registry
    with _LOCK:
        p = get(pid)
        for key in ("name", "status"):
            if key in changes:
                if not changes[key] or not changes[key].strip():
                    raise ValueError("名称和状态不能为空")
                p[key] = changes[key].strip()
        for role, provider in (changes.get("holders") or {}).items():
            if role not in POSITIONS or (provider is not None and provider not in registry()):
                raise ValueError("未知岗位或来源")
            if provider is None:
                p["holders"].pop(role, None)
            else:
                p["holders"][role] = provider
        p["defaults"].update(changes.get("defaults") or {})
        p["updated"] = now()
        _write_json(_path(pid), p)
        return p


def next_id(pid: str, prefix: str) -> str:
    with _LOCK:
        p = get(pid)
        p["counters"][prefix] += 1
        _write_json(_path(pid), p)
        return f'{prefix}-{p["counters"][prefix]:03d}'


def migrate() -> int:
    from .ledger import rebuild
    count = 0
    for row in reversed(Run.all()):
        run = Run(row["id"])
        try:
            with run.lock:
                state = run.state()
                changes = {}
                if not state.get("project"):
                    changes["project"] = assign(state["spec"])["id"]
                for key, default in (("sample", False), ("blocked", None)):
                    if key not in state:
                        changes[key] = default
                if state["status"] == "cancelled":
                    changes["status"] = "stopped"
                if changes:
                    run.set(**changes)
                rebuilt = rebuild(run)
                count += bool(changes or rebuilt)
        except (OSError, ValueError, KeyError, TypeError) as exc:  # a damaged run folder must not stop the others
            logging.getLogger("desk").warning("migrate %s: %s: %s", run.id, type(exc).__name__, exc)
    return count


def clone(run: Run, pid: str) -> Run:
    """Publish the snapshot only after all project references have been remapped."""
    from . import jobs
    from .ledger import read, rebuild
    get(pid)
    with run.lock:
        state = run.state()
        if state["status"] in ("queued", "running", "paused") or jobs.keys(run.id):
            raise ValueError("请先停止运行再克隆")
        rid = f"{datetime.now():%Y%m%d-%H%M%S}_{uuid.uuid4().hex[:10]}"
        target = Run(rid)
        with tempfile.TemporaryDirectory(dir=runs_dir()) as temp:
            folder = Path(temp) / rid
            shutil.copytree(run.dir, folder)
            snapshot = Run(rid)
            snapshot.dir = folder
            snapshot.set(id=rid, project=pid, sample=True, created=now(), pid=None, cancel=False)
            if state.get("peers_json"):
                snapshot.set(peers_json=str(target.dir / "ground" / "peers.json"))
            if (folder / "ledger.json").exists():
                book = read(snapshot)
                claims = snapshot.claims()
                ids = [x["id"] for key in ("tasks", "decisions") for x in book[key]]
                ids += [o["fid"] for c in claims for o in c["objections"] if o.get("fid")]
                mapping = {i: next_id(pid, i[0]) for i in ids}
                mapping[run.id] = rid
                embedded = re.compile(r"(?<![\w-])[TDF]-\d+(?![\w-])")

                def remap(value):
                    if isinstance(value, list):
                        return [remap(x) for x in value]
                    if isinstance(value, dict):
                        return {k: remap(v) for k, v in value.items()}
                    if isinstance(value, str):
                        return mapping.get(value) or embedded.sub(lambda m: mapping.get(m[0], m[0]), value)
                    return value

                _write_json(folder / "ledger.json", remap(book))
                snapshot.save_claims(remap(claims))
                _write_json(folder / "run.json", remap(snapshot.state()))
                for role_file in (folder / "roles").glob("*.json"):
                    output = json.loads(role_file.read_text(encoding="utf-8"))
                    if isinstance(output, dict) and "_meta" in output:
                        output["_meta"] = remap(output["_meta"])
                        _write_json(role_file, output)
                _write_json(folder / "sources.json", remap(snapshot.sources()))
                work = folder / "work"
                if work.is_dir():
                    staging = Path(temp) / "work"
                    work.rename(staging)
                    work.mkdir()
                    for artifact in staging.iterdir():
                        artifact.rename(work / mapping.get(artifact.name, artifact.name))
                events = snapshot.events()
                with (folder / "events.jsonl").open("w", encoding="utf-8") as stream:
                    for event in events:
                        stream.write(json.dumps(remap(event), ensure_ascii=False) + "\n")
            rebuild(snapshot)
            folder.rename(target.dir)
        return target
