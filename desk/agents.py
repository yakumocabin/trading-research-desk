"""The desk's own logins for the model CLIs it drives: Claude Code (claude), Codex and Antigravity (agy).

Each CLI keeps its login itself, in a folder that belongs to the desk: data/agents/claude (CLAUDE_CONFIG_DIR),
data/agents/codex (CODEX_HOME) and data/agents/antigravity (agy's home folder, USERPROFILE and HOME). The desk never
reads what is in them. It asks the CLI whether it is signed in and as whom, opens the CLI's own login in a console
window (signin.py), and runs the CLI's own logout. So signing the desk in or out never touches your own Claude Code,
Codex or Antigravity, and none of your own settings, plugins, skills, hooks, MCP servers or rules reach a desk call.
The sandbox denies the whole data folder (sandbox.denied), so the commands models run there cannot read these logins
either.

Codex keeps the login in the Windows credential store when it can, otherwise in a file in its folder
(cli_auth_credentials_store = "auto"; [agents] codex_credentials changes that). Claude Code keeps it in a file in
its folder, as it does on Windows anyway. Antigravity keeps it under ~/.gemini, shared by your own Antigravity app,
CLI and IDE; agy has no setting for another folder, so the desk gives it a home folder of its own instead.

Antigravity's agent comes with tools of its own: files, commands, a browser, web search, sub-agents. Desk calls run as
one of two agents defined in the desk's folder, research-desk with no tools and research-desk-web with web search
only, and a settings file denies every tool action on top (strict review, which a run without a terminal answers no).
Every agy run is also saved as a conversation of about half a megabyte: the desk deletes its own after each call.
"""
from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import __version__, config, procs
from .config import settings
from .privacy import diagnostic

KINDS = ("claude_cli", "codex", "antigravity")
FOLDERS = {"claude_cli": "claude", "codex": "codex", "antigravity": "antigravity"}
CLI = {"claude_cli": "Claude Code", "codex": "Codex", "antigravity": "Antigravity"}
ACCOUNT = {"claude_cli": "Claude", "codex": "ChatGPT", "antigravity": "Google"}
STORES = ("auto", "keyring", "file")
TTL = 300  # seconds a login status stays fresh; a sign-in window closing, a logout and 重新检测 check again at once
APP_SERVER_TIMEOUT = 30
MODELS_TTL = 1800  # `agy models` takes several seconds; the models an account may use rarely change
USAGE_TTL = 120  # the quota panel asks every minute
HEADER = "# Written by Research Desk: how Codex keeps the desk's own login (desk/agents.py).\n"
PLANS = {"free": "Free", "go": "Go", "plus": "Plus", "pro": "Pro", "prolite": "Pro Lite", "promax": "Pro Max",
         "max": "Max", "team": "Team", "business": "Business", "enterprise": "Enterprise", "edu": "Edu"}
# The two agents desk calls run as (agy --agent): without tools, and with web search only. An agent's tool list is the
# only way to take search_web away; agy's permission rules do not cover it.
AGY_AGENTS = {
    False: ("research-desk", "Answers Research Desk's questions from the text it is given, without tools.", "tools: []\n",
            "Answer the request in the user's message from the text it gives you and what you already know."),
    True: ("research-desk-web", "Answers Research Desk's questions and may search the web, nothing else.",
           "tools:\n  - search_web\n",
           "Answer the request in the user's message. You may search the web; name the pages your facts come from."),
}
# Every tool action denied, and strict review for anything a rule misses: a run without a terminal answers no.
AGY_SETTINGS = {"toolPermission": "strict", "agentMode": "", "allowNonWorkspaceAccess": False,
                "permissions": {"deny": ["read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)",
                                         "download_url(*)", "command(*)", "mcp(*)"]}}
_RUN_ID = re.compile(r"[0-9A-Za-z-]{8,64}")

_LOCK = threading.Lock()
_STATUS: dict[tuple[str, str], tuple[float, dict, int]] = {}  # (when, status, order stored)
_ORDER = itertools.count(1)  # time.monotonic() ticks only every ~16 ms on Windows: too coarse to order checks
_GEN: dict[str, int] = {}  # bumped by forget(): a check that started before it does not store its answer
_GATES: dict[tuple[str, str], threading.Lock] = {}
_SIGNIN: dict[str, dict] = {}
_HOOKS: list = []
_MODELS: dict[str, tuple[float, list[str]]] = {}  # agy binary -> (when, the models the desk's account may use)
_USAGE: dict[str, tuple[float, dict | None]] = {}  # agy binary -> (when, its quota)
_USAGE_GATE = threading.Lock()
_PRUNED = [0.0]


class AgentError(RuntimeError):
    pass


def on_change(fn) -> None:
    """fn(kind) runs after the desk's login for a CLI may have changed: a sign-in window closed, or a logout ran."""
    _HOOKS.append(fn)


def _changed(kind: str) -> None:
    forget(kind)
    for fn in list(_HOOKS):
        fn(kind)


def forget(kind: str | None = None) -> None:
    with _LOCK:
        for k in [k for k in _STATUS if kind is None or k[0] == kind]:
            del _STATUS[k]
        for k in (KINDS if kind is None else (kind,)):
            _GEN[k] = _GEN.get(k, 0) + 1
        if kind in (None, "antigravity"):
            _MODELS.clear()
            _USAGE.clear()


def codex_store() -> str:
    got = str((settings().get("agents") or {}).get("codex_credentials", "auto"))
    return got if got in STORES else "auto"


def store_args() -> list[str]:
    """For `codex exec`, which the desk runs with --ignore-user-config and so without the desk's config.toml. Codex's
    login, logout, login status and app-server read the setting from that file (-c is deprecated for them)."""
    return ["-c", f'cli_auth_credentials_store="{codex_store()}"']


def _write(path: Path, text: str) -> None:
    """Writes the file only when it says something else: every call goes through home()."""
    try:
        if path.read_text(encoding="utf-8") == text:
            return
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def home(kind: str) -> Path:
    """The desk's folder for this CLI, made on first use. Codex's gets a config.toml saying how to store the login;
    every Codex command reads it, except `codex exec --ignore-user-config`, which is told with store_args().
    Antigravity's is agy's home folder: it gets the desk's two agents and its settings file (AGY_AGENTS, AGY_SETTINGS)."""
    folder = config.DATA.resolve() / "agents" / FOLDERS[kind]
    folder.mkdir(parents=True, exist_ok=True)
    if kind == "codex":
        _write(folder / "config.toml", HEADER + f'cli_auth_credentials_store = "{codex_store()}"\n')
    if kind == "antigravity":
        for name, what, tools, prompt in AGY_AGENTS.values():
            _write(folder / ".gemini" / "config" / "agents" / f"{name}.md",
                   f"---\nname: {name}\ndescription: {json.dumps(what)}\n{tools}mainAgent: true\nsubagent: false\n"
                   f'commandExecutionPolicy: "off"\n---\n{prompt}\n')
        _write(folder / ".research-desk" / "settings.json", json.dumps(AGY_SETTINGS, indent=2) + "\n")
    return folder


def env(kind: str, base: dict[str, str]) -> dict[str, str]:
    """base (a procs.child_env(), so without anyone's keys or tokens) pointed at the desk's folder for this CLI.
    agy finds everything of its own under its home folder (~/.gemini), and the login with it."""
    out = dict(base)
    folder = str(home(kind))
    if kind == "antigravity":
        out["USERPROFILE"] = out["HOME"] = folder
    else:
        out["CLAUDE_CONFIG_DIR" if kind == "claude_cli" else "CODEX_HOME"] = folder
    return out


def agy_args(web: bool) -> list[str]:
    """What makes an agy run a desk call: one of the desk's agents and the settings that deny every tool action."""
    folder = home("antigravity")
    return ["--agent", AGY_AGENTS[bool(web)][0], "--settings", str(folder / ".research-desk" / "settings.json")]


# ---------------------------------------------------------------------------------------------------- status
def signed_out(error: str | None = None) -> dict:
    return dict(signed_in=False, method=None, plan=None, email=None, expires=None, error=error)


def _text(value) -> str | None:
    return value.strip()[:120] if isinstance(value, str) and value.strip() else None


def _plan(value) -> str | None:
    value = _text(value)
    return PLANS.get(value.lower(), value.replace("_", " ").title()) if value else None


def status(kind: str, binary: str | None, refresh: bool = False) -> dict:
    """Whether the desk is signed in to this CLI and what the CLI says about the account:
    {signed_in, method, plan, email, expires, error}. Cached for TTL seconds; one check at a time per CLI."""
    if not binary:
        return signed_out()
    key = (kind, binary)

    def fresh(hit) -> bool:
        return time.monotonic() - hit[0] < TTL
    with _LOCK:
        hit, mark = _STATUS.get(key), next(_ORDER)
        if hit and not refresh and fresh(hit):
            return hit[1]
        gate = _GATES.setdefault(key, threading.Lock())
    with gate:  # every Claude card asks at once when the page loads: one check, not five
        with _LOCK:
            hit = _STATUS.get(key)
            if hit and (hit[2] > mark if refresh else fresh(hit)):  # checked while this call waited
                return hit[1]
            gen = _GEN.get(kind, 0)
        got = {"claude_cli": _claude_status, "codex": _codex_status, "antigravity": _agy_status}[kind](binary)
        with _LOCK:
            if _GEN.get(kind, 0) == gen:  # not forgotten meanwhile (a sign-in finished, a logout ran)
                _STATUS[key] = (time.monotonic(), got, next(_ORDER))
    return got


def _claude_status(binary: str) -> dict:
    """`claude auth status --json` against the desk's folder. It answers with JSON either way (exit code 1 when
    signed out)."""
    try:
        r = procs.run([binary, "auth", "status", "--json"], timeout=60, env=env("claude_cli", procs.child_env()))
        data = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired, procs.Stopped) as exc:
        return signed_out(f"没能查询 Claude 登录状态（{type(exc).__name__}）")
    if not isinstance(data, dict):
        return signed_out("Claude 返回了无法识别的登录状态")
    if data.get("loggedIn") is not True:
        return signed_out()
    how = str(data.get("authMethod") or "").lower()
    method = ("API 计费" if "key" in how or "console" in how else "Claude 订阅")
    plan = _plan(data.get("subscriptionType") or data.get("subscription") or data.get("plan"))
    return dict(signed_in=True, method=method, plan=f"Claude {plan}" if plan else None,
                email=_text(data.get("email") or data.get("emailAddress")),
                expires=_text(data.get("loginExpiresAt")), error=None)


def _codex_status(binary: str) -> dict:
    """Codex's app-server says which account the desk's folder is signed in as (email, ChatGPT plan). If it cannot,
    `codex login status` still says whether there is a login."""
    try:
        got = _codex_account(binary)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        got = None
        why = type(exc).__name__
    else:
        why = "无回应"
    if got is not None:
        return got
    try:
        r = procs.run([binary, "login", "status"], timeout=60, env=env("codex", procs.child_env()))
    except (OSError, subprocess.TimeoutExpired, procs.Stopped) as exc:
        return signed_out(f"没能查询 Codex 登录状态（{why}；{type(exc).__name__}）")
    if r.returncode != 0:
        return signed_out()
    said = (r.stdout + r.stderr).decode("utf-8", "replace")
    return dict(signed_out(), signed_in=True, method="ChatGPT 账户" if "chatgpt" in said.lower() else "API 密钥")


def _codex_account(binary: str) -> dict | None:
    """account/read over Codex's app-server protocol (JSON lines on its stdin and stdout). It answers only while its
    input stays open, so this reads replies until that one arrives and then ends the process."""
    requests = [
        {"id": 0, "method": "initialize",
         "params": {"clientInfo": {"name": "research_desk", "title": "Research Desk", "version": __version__}}},
        {"method": "initialized"},
        {"id": 1, "method": "account/read", "params": {"refreshToken": False}},
    ]
    with procs.talk([binary, "app-server"], env=env("codex", procs.child_env())) as child:
        timer = threading.Timer(APP_SERVER_TIMEOUT, child.kill)  # a stuck reply ends the read below
        timer.start()
        try:
            child.stdin.write("".join(json.dumps(m) + "\n" for m in requests).encode())
            child.stdin.flush()
            for line in child.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict) or msg.get("id") != 1:
                    continue
                result = msg.get("result")
                if not isinstance(result, dict):
                    return None
                account = result.get("account")
                if not isinstance(account, dict):
                    return signed_out()
                if account.get("type") == "apiKey":
                    return dict(signed_out(), signed_in=True, method="API 密钥")
                plan = _plan(account.get("planType"))
                return dict(signed_out(), signed_in=True, method="ChatGPT 账户",
                            plan=f"ChatGPT {plan}" if plan else None, email=_text(account.get("email")))
        finally:
            timer.cancel()
    return None


def _agy_status(binary: str) -> dict:
    """`agy login --status` in the desk's folder: exit code 0 and the account's address when signed in. Then the
    models that account may use (`agy models`), which say whether each Gemini card can run."""
    e = env("antigravity", procs.child_env())
    try:
        r = procs.run([binary, "login", "--status"], timeout=60, env=e)
    except (OSError, subprocess.TimeoutExpired, procs.Stopped) as exc:
        return signed_out(f"没能查询 Antigravity 登录状态（{type(exc).__name__}）")
    prune()
    if r.returncode != 0:
        return signed_out()
    said = (r.stdout + r.stderr).decode("utf-8", "replace")
    email = re.search(r"[\w.%+-]+@[\w-]+(\.[\w-]+)+", said)
    return dict(signed_out(), signed_in=True, method="API 密钥" if re.search(r"api.?key", said, re.I) else "Google 账户",
                email=_text(email.group(0)) if email else None, models=_agy_models(binary, e))


def _agy_models(binary: str, e: dict[str, str]) -> list[str] | None:
    """The model ids `agy models` lists (one per line, a tab before its name), such as gemini-4-hydrogen-high.
    None when it cannot say: then no card is held back for it."""
    with _LOCK:
        hit = _MODELS.get(binary)
        if hit and time.monotonic() - hit[0] < MODELS_TTL:
            return hit[1]
    try:
        r = procs.run([binary, "models"], timeout=90, env=e)
    except (OSError, subprocess.TimeoutExpired, procs.Stopped):
        return None
    lines = r.stdout.decode("utf-8", "replace").splitlines() if r.returncode == 0 else []
    got = [ln.split("\t", 1)[0].strip() for ln in lines if "\t" in ln and ln.split("\t", 1)[0].strip()]
    if not got:
        return None
    with _LOCK:
        _MODELS[binary] = (time.monotonic(), got)
    return got


def usage(binary: str | None) -> dict | None:
    """The quota of the desk's Antigravity login (`agy usage --json`): {"groups": [{name, description, buckets:
    [{window, remaining_fraction, reset_time, ...}]}], "updated"}. Kept USAGE_TTL seconds, one check at a time; None
    when the desk is not signed in or agy cannot say."""
    if not binary:
        return None
    with _LOCK:
        hit = _USAGE.get(binary)
        if hit and time.monotonic() - hit[0] < USAGE_TTL:
            return hit[1]
    if not status("antigravity", binary)["signed_in"]:
        return None
    if not _USAGE_GATE.acquire(blocking=False):  # another request is asking right now: answer with what is known
        return hit[1] if hit else None
    try:
        got = None
        try:
            r = procs.run([binary, "usage", "--json"], timeout=60, env=env("antigravity", procs.child_env()))
            data = json.loads(r.stdout.decode("utf-8", "replace") or "{}") if r.returncode == 0 else {}
            command = data.get("command") if isinstance(data, dict) else None
            groups = (command.get("data") or {}).get("groups") if isinstance(command, dict) else None
            if isinstance(groups, list):
                got = {"groups": [g for g in groups if isinstance(g, dict)], "updated": _now()}
        except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired, procs.Stopped):
            got = None
        with _LOCK:
            _USAGE[binary] = (time.monotonic(), got)
        return got
    finally:
        _USAGE_GATE.release()


def usage_changed() -> None:
    """A desk call used some of the quota: the panel asks agy again next time."""
    with _LOCK:
        _USAGE.clear()


def _agy_data() -> Path:
    return home("antigravity") / ".gemini" / "antigravity-cli"


def drop_conversation(run_id) -> None:
    """agy keeps every run as a conversation (conversations/<id>.db, about half a megabyte, and brain/<id>/): the desk
    deletes the one its call made, in its own folder only."""
    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        return
    data = _agy_data()
    for f in (data / "conversations").glob(run_id + ".db*"):
        _remove(f)
    _remove(data / "brain" / run_id)


def prune(days: float = 1.0) -> None:
    """At most once an hour: what desk calls left in agy's folder for more than a day (a conversation a stopped call
    could not delete, agy's log of each run, its notes on each workspace)."""
    now = time.time()
    with _LOCK:
        if now - _PRUNED[0] < 3600:
            return
        _PRUNED[0] = now
    data = _agy_data()
    for sub in ("conversations", "brain", "implicit", "log"):
        try:
            entries = list((data / sub).iterdir())
        except OSError:
            continue
        for p in entries:
            try:
                if now - p.lstat().st_mtime > days * 86400:
                    _remove(p)
            except OSError:
                pass


def _remove(p: Path) -> None:
    """A file or a folder of agy's; never follows a link or a junction out of the desk's folder."""
    try:
        info = p.lstat()
    except OSError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return
    try:
        if stat.S_ISDIR(info.st_mode):
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------------------------------------------- sign in and out
def signin_command(kind: str, binary: str) -> list[str]:
    return [binary, "auth", "login", "--claudeai"] if kind == "claude_cli" else [binary, "login"]


def manual_command(kind: str, binary: str) -> str:
    """The same login for a PowerShell window of your own, if the desk's window does not show up. agy finds its home
    folder through USERPROFILE, which the rest of that window needs back afterwards."""
    def q(value) -> str:
        return "'" + str(value).replace("'", "''") + "'"
    if kind == "antigravity":
        return (f"$h = $env:USERPROFILE; try {{ $env:USERPROFILE = {q(home(kind))}; & {q(binary)} login }} "
                "finally { $env:USERPROFILE = $h }")
    var = "CLAUDE_CONFIG_DIR" if kind == "claude_cli" else "CODEX_HOME"
    args = "auth login --claudeai" if kind == "claude_cli" else "login"
    return f"$env:{var} = {q(home(kind))}; & {q(binary)} {args}; Remove-Item Env:{var}"


def start_signin(kind: str, binary: str) -> None:
    """Open the CLI's own login in a console window of its own (signin.py): the CLI opens the browser, you sign in
    there and the CLI stores the login in the desk's folder. The desk only learns whether the command succeeded.
    The window is not put in a job object: closing a job would also close a browser the CLI happened to start."""
    if os.name != "nt":
        raise AgentError("请在终端运行：" + manual_command(kind, binary))
    with _LOCK:
        cur = _SIGNIN.get(kind)
        if cur and cur["proc"].poll() is None:
            raise AgentError(f"{CLI[kind]} 的登录窗口已经打开。在那个窗口和浏览器里完成登录，或者关掉它再点「登录」。")
        from .i18n import lang  # the language of the page that asked: the window speaks it too
        title = f"Research Desk · sign in to {CLI[kind]}" if lang() == "en" else f"研究台 · 登录 {CLI[kind]}"
        argv = [sys.executable, "-m", "desk.signin", title, "--", *signin_command(kind, binary)]
        flags = subprocess.CREATE_NEW_CONSOLE
        # The window says where the login goes and whose own CLI it leaves alone.
        e = env(kind, procs.child_env(RESEARCH_DESK_LOGIN_DIR=str(home(kind)), RESEARCH_DESK_LOGIN_CLI=CLI[kind],
                                      RESEARCH_DESK_LANG=lang()))
        try:  # outside any job the desk itself runs in, so stopping the desk leaves the window alone
            proc = subprocess.Popen(argv, cwd=str(config.ROOT), env=e,
                                    creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB)
        except OSError:
            proc = subprocess.Popen(argv, cwd=str(config.ROOT), env=e, creationflags=flags)
        _SIGNIN[kind] = dict(proc=proc, started=_now(), ended=None, code=None)


def signin_state(kind: str) -> dict | None:
    """The last sign-in window for this CLI: {running, ok, message, started, ended}. Noticing that it closed tells
    the rest of the desk that the login may have changed."""
    with _LOCK:
        cur = _SIGNIN.get(kind)
        if not cur:
            return None
        code = cur["proc"].poll()
        closed = code is not None and cur["code"] is None
        if closed:
            cur.update(code=code, ended=_now())
    if closed:
        _changed(kind)
    if cur["code"] is None:
        return dict(running=True, ok=None, message="登录窗口已打开：在那个窗口和浏览器里完成登录，这里会自动更新。",
                    started=cur["started"], ended=None)
    ok = cur["code"] == 0
    return dict(running=False, ok=ok, started=cur["started"], ended=cur["ended"],
                message="登录窗口已关闭。" if ok else "登录没有完成（原因在那个窗口里）。可以再点一次「登录」。")


def logout(kind: str, binary: str) -> tuple[bool, str]:
    """The CLI's own logout in the desk's folder. Your own Claude Code, Codex or Antigravity stays signed in."""
    cmd = [binary, "auth", "logout"] if kind == "claude_cli" else [binary, "logout"]
    detail = ""
    try:
        r = procs.run(cmd, timeout=60, env=env(kind, procs.child_env()))
        if r.returncode:
            detail = diagnostic(r.stderr or r.stdout or b"", 200)
    except (OSError, subprocess.TimeoutExpired, procs.Stopped) as exc:
        detail = type(exc).__name__
    finally:
        _changed(kind)
    if status(kind, binary, refresh=True)["signed_in"]:
        return False, f"研究台没能退出 {CLI[kind]} 登录" + (f"：{detail}" if detail else "。")
    return True, f"研究台已退出 {CLI[kind]} 登录。你自己电脑上的 {CLI[kind]} 不受影响。"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
