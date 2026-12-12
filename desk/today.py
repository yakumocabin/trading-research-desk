"""Local-day checklist, serialized across concurrent edits."""
from __future__ import annotations

import json
import uuid
from datetime import date
from threading import RLock

from . import config
from .privacy import redact
from .store import _write_json, now

_LOCK = RLock()


def read() -> dict:
    """Today's list. On a new day, unfinished items carry over and finished ones drop off."""
    day = date.today().isoformat()
    path = config.DATA / "today.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["date"] == day:
            return data
        return {"date": day, "items": [i for i in data.get("items", []) if not i.get("done")]}
    return {"date": day, "items": []}


def edit(operation: str, ident: str | None = None, **fields) -> dict:
    with _LOCK:
        data = read()
        items = data["items"]
        for key in ("text", "tag"):
            if key in fields:
                fields[key] = redact(fields[key].strip())
        if "text" in fields and not fields["text"]:
            raise ValueError("请填写事项")
        if operation == "add":
            items.append(dict(id=uuid.uuid4().hex[:12], done=False, created=now(), **fields))
        elif operation == "clear":
            data["items"] = [i for i in items if not i["done"]]
        else:
            item = next((i for i in items if i["id"] == ident), None)
            if item is None:
                raise KeyError("事项不存在")
            if operation == "delete":
                items.remove(item)
            else:
                item.update(fields)
        config.DATA.mkdir(parents=True, exist_ok=True)
        _write_json(config.DATA / "today.json", data)
        return data
