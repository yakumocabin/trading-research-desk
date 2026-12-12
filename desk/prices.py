"""Bounded waits for daily closes, with one background refresh per symbol."""
from __future__ import annotations

import json
import math
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, timedelta
from pathlib import Path

from . import config, procs
from .ground import BENCH, TOOLS, market_of
from .store import _write_json

_POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix="prices")
_LOCK = threading.RLock()
_PENDING = {}
_FAILED = {}  # symbol -> time of its last failed refresh
_TTL = 1800
_RETRY = 300  # offline or a data source down: try a failed symbol again after five minutes, not on every poll


def _cache() -> dict:
    path = config.DATA / "prices.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _refresh(symbol: str) -> None:
    data = None
    try:
        data = _fetch(symbol)
    finally:
        with _LOCK:
            if data is None:
                _FAILED[symbol] = time.time()
            else:
                _FAILED.pop(symbol, None)
    if data is None:
        return
    with _LOCK:
        cached = _cache()
        for sym, series in data.items():
            points = [(d, v) for d, v in zip(series.get("dates", []), series.get("close", []))
                      if isinstance(v, (int, float)) and math.isfinite(v) and v > 0]
            if points:
                cached[sym] = dict(dates=[p[0] for p in points], close=[p[1] for p in points],
                                   last=points[-1][1], last_date=points[-1][0], updated=time.time())
        if time.time() - (cached.get(symbol) or {}).get("updated", 0) > 60:
            _FAILED[symbol] = time.time()  # the script ran but returned no closes for this symbol
        config.DATA.mkdir(parents=True, exist_ok=True)
        _write_json(config.DATA / "prices.json", cached)


def _fetch(symbol: str) -> dict | None:
    bench = BENCH[market_of(symbol)]
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "prices.json"
        cmd = [str(config.path("ta_python")), str(TOOLS / "price_series.py"), str(config.skill_scripts()),
               symbol, bench, (date.today() + timedelta(days=1)).isoformat(), str(output)]
        result = procs.run(cmd, timeout=90, owner="@prices/" + symbol)
        if result.returncode or not output.exists():
            return None
        return json.loads(output.read_text(encoding="utf-8"))


def series(symbols) -> dict:
    symbols = set(symbols) - {None, ""}
    futures = []
    with _LOCK:
        cached = _cache()
        for sym in symbols:
            row = cached.get(sym) or {}
            if time.time() - row.get("updated", 0) <= _TTL or time.time() - _FAILED.get(sym, 0) < _RETRY:
                continue
            pending = _PENDING.get(sym)
            if pending is None or pending.done():
                pending = _POOL.submit(_refresh, sym)
                _PENDING[sym] = pending
            futures.append(pending)
    if futures:
        wait(futures, timeout=2)
        with _LOCK:
            cached = _cache()
    return {sym: cached.get(sym, {}) for sym in symbols}
