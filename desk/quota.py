"""Read only quota records from local CLI output, and what Antigravity reports for the desk's own login."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

_LOCK = Lock()
_CLAUDE: dict = {}


def _time(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().isoformat()
    return datetime.fromtimestamp(value, timezone.utc).astimezone().isoformat()


def _window(raw: dict, stamp: str) -> dict:
    used = raw.get("used_percent")
    reset = _time(raw.get("resets_at"))
    if not reset and raw.get("reset_after_seconds") is not None:
        start = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        reset = (start + timedelta(seconds=raw["reset_after_seconds"])).isoformat()
    return {"left": None if used is None else max(0., min(1., 1 - used / 100)), "resets_at": reset}


def _reverse_lines(file):
    file.seek(0, 2)
    offset, tail = file.tell(), b""
    while offset:
        size = min(offset, 65536)
        offset -= size
        file.seek(offset)
        lines = (file.read(size) + tail).split(b"\n")
        tail = lines.pop(0)
        yield from reversed(lines)
    yield tail


def codex_quota(root: Path | None = None) -> dict:
    root = root or Path.home() / ".codex" / "sessions"
    empty = {"five_hour": None, "week": None, "updated": None}
    files = []
    for path in root.rglob("rollout-*.jsonl"):
        try:
            files.append((path.stat().st_mtime, path))
        except OSError:
            continue
    for _, path in sorted(files, reverse=True):
        try:
            with path.open("rb") as file:
                for line in _reverse_lines(file):
                    if b'"token_count"' not in line or b'"rate_limits"' not in line:
                        continue
                    try:
                        event = json.loads(line)
                        data = event.get("payload") or {}
                        limits = data.get("rate_limits") or {}
                        if data.get("type") != "token_count":
                            continue
                        result = empty.copy()
                        for key, default in (("primary", "five_hour"), ("secondary", "week")):
                            raw = limits.get(key)
                            if raw:
                                window = {300: "five_hour", 10080: "week"}.get(raw.get("window_minutes"), default)
                                result[window] = _window(raw, event["timestamp"])
                        if result["five_hour"] or result["week"]:
                            return result | {"updated": event["timestamp"]}
                    except (ValueError, TypeError, AttributeError, KeyError, OSError, OverflowError):
                        continue
        except OSError:
            continue
    return empty


def remember_claude(event: dict) -> None:
    info = event.get("rate_limit_info") or {}
    window = {"five_hour": "five_hour", "seven_day": "week"}.get(info.get("rateLimitType"))
    if window:
        used = info.get("utilization")
        with _LOCK:
            # Claude gives a percentage only near the limit; otherwise just a status such as "allowed".
            _CLAUDE[window] = {"left": None if used is None else max(0., min(1., 1 - float(used))),
                               "resets_at": _time(info.get("resetsAt")), "status": info.get("status")}
            _CLAUDE["updated"] = datetime.now().astimezone().isoformat()


def gemini_quota(usage: dict | None) -> dict:
    """The desk's Antigravity quota (agents.usage) as the panel's windows. Antigravity groups models that share a limit
    (its Gemini models, and the other vendors' models it also offers); the desk's cards are Gemini, so that group."""
    empty = {"five_hour": None, "week": None, "updated": None}
    groups = [g for g in (usage or {}).get("groups") or () if isinstance(g, dict)]
    group = next((g for g in groups if "gemini" in f"{g.get('name', '')} {g.get('description', '')}".lower()),
                 groups[0] if groups else None)
    if not group:
        return empty
    out = dict(empty, updated=usage.get("updated"))
    for bucket in group.get("buckets") or ():
        if not isinstance(bucket, dict):
            continue
        window = f"{bucket.get('window', '')} {bucket.get('id', '')}".lower()
        slot = "week" if "week" in window else "five_hour" if "hour" in window or "5h" in window else None
        if not slot or out[slot]:
            continue
        try:
            left = max(0., min(1., float(bucket["remaining_fraction"])))
        except (KeyError, TypeError, ValueError):
            left = None
        try:
            reset = _time(bucket.get("reset_time"))
        except (TypeError, ValueError, OverflowError, OSError):
            reset = None
        out[slot] = {"left": left, "resets_at": reset}
    return out if out["five_hour"] or out["week"] else empty


def vendors(ids: list[str], names: dict, gemini: dict | None = None) -> list[dict]:
    """gemini: the desk's Antigravity quota (agents.usage), when it has a login there."""
    rows = []
    for vendor in dict.fromkeys(ids):
        row = {"vendor": vendor, "name": names.get(vendor, vendor), "source": "厂商未提供",
               "five_hour": None, "week": None, "updated": None}
        if vendor == "gpt":
            # Your own Codex's session files: desk calls run on the desk's own login and keep no sessions (agents.py),
            # so these limits are the desk's only when it signed in with the same ChatGPT account.
            row.update(name="Codex", source="来自你自己的 Codex CLI 缓存", **codex_quota())
        if vendor == "claude":
            with _LOCK:
                row.update(source="来自 CLI 输出", **_CLAUDE)
        if vendor == "gemini":
            got = gemini_quota(gemini)
            if got["five_hour"] or got["week"]:
                row.update(source="来自研究台的 Antigravity 登录", **got)
        rows.append(row)
    return rows
