"""Connect a browser without pasting the token: a one-time code in a link.

`python -m desk start` (start.bat) opens http://127.0.0.1:<port>/#connect=<code>. The page trades the code for the
API token (POST /api/connect) and keeps the token, as if you had pasted it. A code works once and for 10 minutes, so
the token itself never appears in a link or in the browser's history. Codes live only in the server's memory.
"""
from __future__ import annotations

import secrets
import threading
import time

TTL = 600          # seconds a code stays valid
MAX_FAILED = 20    # wrong codes before every open code is dropped (someone guessing); the next start makes new ones
_CODES: dict[str, float] = {}
_FAILED = [0]
_LOCK = threading.Lock()


def new_code() -> str:
    code = secrets.token_urlsafe(24)
    with _LOCK:
        now = time.time()
        for old, expires in list(_CODES.items()):
            if expires < now:
                del _CODES[old]
        _CODES[code] = now + TTL
    return code


def redeem(code: str) -> bool:
    """True once for a code new_code() made less than TTL seconds ago."""
    with _LOCK:
        expires = _CODES.pop(code, None) if isinstance(code, str) else None
        if expires is not None and expires >= time.time():
            return True
        _FAILED[0] += 1
        if _FAILED[0] >= MAX_FAILED:
            _CODES.clear()
        return False


def link(port: int, code: str) -> str:
    return f"http://127.0.0.1:{port}/#connect={code}"
