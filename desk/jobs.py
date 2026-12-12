"""Track queued and running side jobs, including requests without child processes."""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from threading import RLock

from . import procs
from .privacy import diagnostic

SIDE = ThreadPoolExecutor(max_workers=4, thread_name_prefix="side")
_LOCK = RLock()
_ACTIVE: dict[str, Future] = {}


class Conflict(ValueError):
    pass


def submit(key: str, work, failed) -> Future:
    """Run one job per key. The failure callback also handles a stop before dispatch."""
    def execute():
        token = procs.current_owner.set(key)
        try:
            procs.check(key)
            work(key)
        except Exception as exc:
            failed("已被你停止" if isinstance(exc, procs.Stopped) else diagnostic(str(exc), 600))
        finally:
            procs.current_owner.reset(token)

    def release(done):
        with _LOCK:
            if _ACTIVE.get(key) is done:
                _ACTIVE.pop(key)
                procs.resume(key)

    with _LOCK:
        if key in _ACTIVE:
            raise Conflict("此项工作正在进行")
        procs.resume(key)
        future = SIDE.submit(execute)
        _ACTIVE[key] = future
        future.add_done_callback(release)
        return future


def keys(owner: str = "") -> list[str]:
    with _LOCK:
        return [key for key in _ACTIVE if not owner or key.startswith(owner + "/")]


def stop(owner: str) -> list[str]:
    with _LOCK:
        affected = keys(owner)
        for key in affected:
            procs.stop(key)
        return affected
