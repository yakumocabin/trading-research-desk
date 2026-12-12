"""Persistent assistant conversation. Suggested actions are returned to the UI."""
from __future__ import annotations

import json
import re
from datetime import datetime
from threading import RLock

from . import config, dashboard, inbox, jobs, ledger, org, prices, procs, projects, today
from .model_jobs import ask, compact
from .privacy import redact
from .store import Run, _write_json, now

_LOCK = RLock()
PARAMS = {"start_run": ("symbol", "project", "question"), "open_project": ("project",),
          "open_run": ("run",), "approve_gate": ("run",), "add_today": ("text", "tag")}


def _data() -> dict:
    file = config.DATA / "commander.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"last_id": 0, "messages": []}


def _waiting(run_id: str) -> str | None:
    """The gate a run is paused at, or None (unknown run, or not paused)."""
    if run_id in (".", "..") or not re.fullmatch(r"[\w.\-]+", run_id):
        return None
    try:
        state = Run(run_id).state()
    except (OSError, ValueError, KeyError):
        return None
    return state.get("waiting_after") if state.get("status") == "paused" else None


def _save(data: dict) -> None:
    config.DATA.mkdir(parents=True, exist_ok=True)
    _write_json(config.DATA / "commander.json", data)


def read(after: int = 0) -> dict:
    with _LOCK:
        rows = [m for m in _data()["messages"] if m["id"] > after]
    return {"messages": rows, "holder": org.position("commander")}


def _finish(mid: int, **fields) -> None:
    with _LOCK:
        data = _data()
        for m in data["messages"]:
            if m["id"] == mid and m["status"] == "thinking":
                m.update(fields)
                _save(data)
                break


def post(text: str) -> dict:
    text = redact(text.strip())
    if not text:
        raise ValueError("请输入问题")
    with _LOCK:
        data = _data()
        mid = data["last_id"] + 2
        def message(i, role, body, status):
            return dict(id=i, role=role, text=body, t=now(), status=status, model=None, actions=[])
        data["messages"].extend([message(mid-1, "user", text, "done"), message(mid, "commander", "", "thinking")])
        data["last_id"] = mid
        _save(data)
        history = [m for m in data["messages"] if m["status"] == "done"][-20:]

        def work(key):
            rows = Run.all()
            quotes = prices.series(r["symbol"] for r in rows if (r.get("result") or {}).get("plan"))
            summaries, needs, decisions = [], [], []
            for p in projects.all_projects():
                view = dashboard.project_view(p, rows, True, quotes)
                summaries.append({k: view[k] for k in ("id", "name", "latest", "triggers")})
                needs.extend(inbox.items(p, rows, quotes)[0])
            for row in rows:
                decisions.extend(ledger.read(Run(row["id"]))["decisions"])
            decisions.sort(key=lambda d: d["t"], reverse=True)
            prompt = (f"你是研究部总助理。现在是 {now()}。\n项目：{compact(summaries, 8000)}\n"
                      f"需要你：{compact(needs, 5000)}\n今日：{compact(today.read())}\n近期决定：{compact(decisions[:12])}\n"
                      f"对话：{compact(history, 8000)}\n本次问题：{text}\n只建议动作，由用户确认执行。"
                      '输出 {"reply_md":"回复","actions":[{"type":"动作","label":"中文标签", ...参数}]}。'
                      + compact(PARAMS))
            result, p = ask("commander", None, prompt, key)
            if not isinstance(result.get("reply_md"), str) or not result["reply_md"].strip():
                raise ValueError("总助理回复缺少正文")
            actions = []
            for a in result.get("actions") or []:
                if not isinstance(a, dict):
                    continue
                keys = PARAMS.get(a.get("type"))
                if keys and a.get("label") and a.get(keys[0]):
                    act = {k: a[k] for k in ("type", "label", *keys) if isinstance(a.get(k), str)}
                    if act["type"] == "approve_gate":
                        # Pin the gate the run waits at now, so a card clicked later cannot approve a later gate.
                        act["stage"] = _waiting(act.get("run", ""))
                        if not act["stage"]:
                            continue
                    actions.append(act)
            with _LOCK:
                procs.check(key)
                _finish(mid, text=result["reply_md"], status="done", model=p.label, actions=actions)
        jobs.submit(f"@commander/{mid}", work, lambda error: _finish(mid, status="error", text=error))
    return {"id": mid}


def stop() -> list[str]:
    with _LOCK:
        keys = jobs.stop("@commander")
        for key in keys:
            _finish(int(key.split("/")[1]), status="error", text="已被你停止")
        return keys


def clear() -> dict:
    with _LOCK:
        stop()
        data = _data()
        if data["messages"]:
            folder = config.DATA / "commander-archive"
            folder.mkdir(parents=True, exist_ok=True)
            _write_json(folder / f"{datetime.now():%Y%m%d-%H%M%S-%f}.json", data)
            _save({"messages": [], "last_id": data["last_id"]})
    return {"ok": True}


def recover() -> None:
    with _LOCK:
        for m in _data()["messages"]:
            if m["status"] == "thinking":
                _finish(m["id"], status="error", text="服务重启，回复中断")
