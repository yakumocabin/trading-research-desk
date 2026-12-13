"""Subprocess lifetime and cancellation for runs and their child jobs."""
from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

current_owner: ContextVar[str | None] = ContextVar("process_owner", default=None)
_LOCK = threading.RLock()
_CHILDREN: dict[str, set[subprocess.Popen]] = {}
_STOPPED: set[str] = set()
_JOBS: dict[subprocess.Popen, int] = {}  # Windows job object handle per child
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _BasicLimits), ("IoInfo", ctypes.c_ulonglong * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    _K32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _K32.CreateJobObjectW.restype = wintypes.HANDLE
    _K32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    _K32.SetInformationJobObject.restype = wintypes.BOOL
    _K32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    _K32.AssignProcessToJobObject.restype = wintypes.BOOL
    _K32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _K32.TerminateJobObject.restype = wintypes.BOOL
    _K32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _K32.CloseHandle.restype = wintypes.BOOL
    _K32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _KILL_ON_JOB_CLOSE, _BREAKAWAY_OK, _EXTENDED_LIMIT_INFORMATION = 0x2000, 0x800, 9


class Stopped(Exception):
    """The owner stopped before or during the subprocess."""


def _belongs(key: str, owner: str) -> bool:
    return key == owner or key.startswith(owner + "/")


def _attach_job(child: subprocess.Popen) -> None:
    """Windows only: put the child in a job object. Killing the job also kills processes the child starts later,
    even after their parent has exited (taskkill /T misses those), and closing the job when the call ends removes
    anything left behind. Children may still break away on purpose. Elsewhere a process group does this job."""
    if os.name != "nt":
        return
    job = _K32.CreateJobObjectW(None, None)
    if not job:
        return
    info = _ExtendedLimits()
    info.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE | _BREAKAWAY_OK
    if (_K32.SetInformationJobObject(job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info))
            and _K32.AssignProcessToJobObject(job, int(child._handle))):
        _JOBS[child] = job
    else:
        _K32.CloseHandle(job)


def _release_job(child: subprocess.Popen) -> None:
    with _LOCK:
        job = _JOBS.pop(child, None)
    if job:
        _K32.CloseHandle(job)  # kills whatever is still in the job


def _kill(child: subprocess.Popen) -> None:
    """Kill the child and what it started: its job object on Windows (taskkill /T without one), its process group
    elsewhere. Also used after the child has exited, to remove leftovers."""
    with _LOCK:
        job = _JOBS.get(child)
        if job:
            _K32.TerminateJobObject(job, 1)
    try:
        if os.name != "nt":
            os.killpg(child.pid, signal.SIGKILL)
        elif not job and child.poll() is None:
            with subprocess.Popen(["taskkill", "/PID", str(child.pid), "/T", "/F"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=NO_WINDOW) as killer:
                killer.wait(timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()


def stop(owner: str) -> None:
    with _LOCK:
        _STOPPED.add(owner)
        _STOPPED.update(key for key in _CHILDREN if _belongs(key, owner))
        children = [p for key, group in _CHILDREN.items() if _belongs(key, owner) for p in group]
    for child in children:
        _kill(child)


def resume(owner: str) -> None:
    with _LOCK:
        _STOPPED.discard(owner)


@contextmanager
def owned(owner: str):
    token = current_owner.set(owner)
    try:
        yield
    finally:
        current_owner.reset(token)


def check(owner: str | None = None) -> None:
    with _LOCK:
        if (owner or current_owner.get()) in _STOPPED:
            raise Stopped("已被你停止")


# Model keys and login tokens the desk may find in its own environment. A child process gets none of them unless its
# caller keeps one: only a model CLI needs its own (Provider.child_env). Data scripts, the report renderer and Edge,
# and Codex running a compute task cannot read the others.
SECRET_ENV = frozenset({"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY",
                        "CODEX_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"})
# Any other variable named like a credential stays back too (a cloud key, a CI token, a desktop app's session token).
SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSW|CREDENTIAL|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY|AUTH_?KEY|COOKIE", re.I)


def child_env(keep=(), **extra: str) -> dict[str, str]:
    """os.environ without the model secrets (the fixed names, every provider's api_key_env and anything named like a
    credential), except those in keep."""
    from . import config  # imported here: procs is loaded before config is needed
    names = set(SECRET_ENV)
    for cfg in (config.settings().get("providers") or {}).values():
        if isinstance(cfg, dict) and cfg.get("api_key_env"):
            names.add(str(cfg["api_key_env"]).upper())
    kept = {k.upper() for k in keep}
    env = {k: v for k, v in os.environ.items()
           if k.upper() in kept or (k.upper() not in names and not SECRET_NAME.search(k))}
    env.update(extra)
    return env


@contextmanager
def talk(args: list[str], *, env: dict[str, str]):
    """A child the caller talks to over its pipes while it runs (Codex's app-server). It sits in a job object like
    run()'s children and is killed with everything it started when the block ends."""
    child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             creationflags=NO_WINDOW, start_new_session=os.name != "nt", env=env)
    with _LOCK:
        _attach_job(child)
    try:
        yield child
    finally:
        for pipe in (child.stdin, child.stdout):
            try:
                pipe.close()
            except OSError:
                pass
        _kill(child)
        _release_job(child)


def owners() -> set[str]:
    with _LOCK:
        return set(_CHILDREN)


def run(args: list[str], *, owner: str | None = None, timeout: float, input: bytes | None = None,
        **kwargs) -> subprocess.CompletedProcess:
    key = owner or current_owner.get() or "@probe"
    if kwargs.get("env") is None:
        kwargs["env"] = child_env()  # no model keys unless the caller passes an environment that keeps one
    with _LOCK:
        if key in _STOPPED:
            raise Stopped("已被你停止")
        child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 creationflags=NO_WINDOW, start_new_session=os.name != "nt", **kwargs)
        _attach_job(child)
        _CHILDREN.setdefault(key, set()).add(child)
    try:
        deadline = time.monotonic() + timeout
        exited = None
        while True:
            try:
                stdout, stderr = child.communicate(input, timeout=min(1.0, max(0.05, deadline - time.monotonic())))
                break
            except subprocess.TimeoutExpired:
                input = None  # already sent; communicate() keeps collecting output across calls
                with _LOCK:
                    stopped = key in _STOPPED
                if stopped or time.monotonic() >= deadline:
                    # A process the child started can hold the output pipes open after the child is gone,
                    # so after a stop or a timeout wait only briefly for the rest of the output.
                    _kill(child)
                    try:
                        child.communicate(timeout=3)
                    except subprocess.TimeoutExpired:
                        pass
                    if stopped:
                        raise Stopped("已被你停止") from None
                    raise subprocess.TimeoutExpired(args, timeout) from None
                if child.poll() is not None:
                    exited = exited or time.monotonic()
                    if time.monotonic() - exited > 5:
                        # The child finished, but something it left running still holds its output pipes.
                        _kill(child)
                        stdout, stderr = child.communicate(timeout=10)
                        break
        with _LOCK:
            if key in _STOPPED:
                raise Stopped("已被你停止")
        return subprocess.CompletedProcess(args, child.returncode, stdout, stderr)
    finally:
        _release_job(child)
        with _LOCK:
            _CHILDREN[key].discard(child)
            if not _CHILDREN[key]:
                del _CHILDREN[key]
