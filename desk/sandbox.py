"""Permission profiles for the desk's own Codex calls.

Every desk call to Codex ignores the user's own Codex config and saved command rules: their plugins, MCP servers and
sandbox mode belong to their interactive use, and an MCP tool or an approved command prefix runs outside any sandbox.
Commands the model writes then run in a named permission profile:

- reader: pipeline, chat and review calls. Reads system tools, the Python that runs the data scripts (the desk's own
  by default), the skill and the bundled TradingAgents code (vendor/); writes nothing; no network.
- engineer: an approved compute task. Reads the same plus the run's ground data; writes only its task folder. With
  network on, traffic goes only through Codex's proxy, which lets through the data-source domains on an allowlist.
  A Codex engineer runs its own commands in it (`codex exec`); for any other model holding the post, the desk runs the
  script the model wrote in it (`command`, engineer.py). Its settings live in [engineer] (engineer_settings).

Neither profile can read the desk's data folder (API token, saved keys, the desk's own Claude Code and Codex logins:
agents.py), your own Codex and Claude login folders or ~/.ssh.
On Windows the profile runs in Codex's MXC sandbox. MXC also blocks direct connections that skip the proxy and hides
the user's Windows credentials. `check()` proves on this machine that the profile holds before the engineer runs, with the same `codex sandbox`
command the desk's own runner uses.

What stays open: DNS lookups (a slow channel for what the sandbox can read, which is only the run's own material) and
services on 127.0.0.1. The desk's API there needs the token, which the sandbox cannot read.
"""
from __future__ import annotations

import ast
import json
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import config
from .config import path

PROFILES = {"reader": "research_desk_reader", "engineer": "research_desk_engineer"}

# The hosts the desk's fetchers use: TradingAgents' data layer (Yahoo Finance, SEC EDGAR, FRED, Polymarket,
# StockTwits) and the skill's filing scripts (CNINFO, HKEXnews). Override with allowed_domains in [engineer].
DATA_DOMAINS = (
    "query1.finance.yahoo.com", "query2.finance.yahoo.com", "finance.yahoo.com", "fc.yahoo.com", "guce.yahoo.com",
    "consent.yahoo.com",
    "www.sec.gov", "data.sec.gov", "efts.sec.gov",
    "www.cninfo.com.cn", "static.cninfo.com.cn",
    "www1.hkexnews.hk", "www.hkexnews.hk",
    "fred.stlouisfed.org", "api.stlouisfed.org",
    "gamma-api.polymarket.com", "api.stocktwits.com",
)
DOMAIN = re.compile(r"(\*\.|\*\*\.)?([a-z0-9-]+\.)+[a-z]{2,}")
# Codex starts through npm's codex.cmd, so cmd.exe reads every argument before Codex does.
UNSAFE = re.compile(r'["&|<>^%!\r\n]')
TTL = 1800
SETTINGS = ("network", "allowed_domains", "read_paths")


class SandboxError(ValueError):
    pass


def engineer_settings(cfg: dict | None = None) -> dict:
    """The engineer sandbox's settings, whichever model holds the post: [engineer] in the config. Keys set on the
    Codex engineer source itself (older configs) still override them."""
    merged = dict(config.settings().get("engineer") or {})
    merged.update({k: v for k, v in (cfg or {}).items() if k in SETTINGS})
    return {k: merged[k] for k in SETTINGS if k in merged}


def python_roots(python: Path) -> list[Path]:
    """The folders an interpreter reads: its venv, the base install and the sources of editable installs."""
    exe = Path(python)
    venv = exe.resolve().parent.parent
    cfg = venv / "pyvenv.cfg"
    if not cfg.is_file():
        return [exe.resolve().parent]
    roots = [venv]
    for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "home" and value.strip():
            roots.append(Path(value.strip()))
    for site in [venv / "Lib" / "site-packages", *venv.glob("lib/python*/site-packages")]:
        for pth in site.glob("*.pth"):
            for line in pth.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if line and not line.startswith(("#", "import")) and Path(line).is_absolute():
                    roots.append(Path(line))
        for finder in site.glob("__editable__*finder.py"):
            try:
                tree = ast.parse(finder.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for node in tree.body:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
                if any(isinstance(t, ast.Name) and t.id == "MAPPING" for t in targets) and node.value is not None:
                    try:
                        roots += [Path(p) for p in ast.literal_eval(node.value).values()]
                    except (ValueError, TypeError, AttributeError):
                        pass
    seen, out = set(), []
    for root in roots:
        key = os.path.normcase(str(root))
        if key not in seen and root.is_dir():
            seen.add(key)
            out.append(root)
    return out


def domains(cfg: dict) -> list[str]:
    names = cfg.get("allowed_domains")
    names = list(DATA_DOMAINS) if names is None else names
    bad = [d for d in names if not isinstance(d, str) or not DOMAIN.fullmatch(d.strip().lower())]
    if bad:
        raise SandboxError("allowed_domains 里有无效域名：" + "、".join(map(str, bad))[:200])
    return sorted({d.strip().lower() for d in names})


def denied() -> list[Path]:
    home = Path.home()
    return [p for p in (config.DATA, home / ".codex", home / ".claude", home / ".ssh") if p.exists()]


def _s(p: Path) -> str:
    text = str(Path(p).resolve())
    if UNSAFE.search(text):
        raise SandboxError(f"沙盒路径含有命令行特殊字符：{text}")
    return text


def _toml(value) -> str:
    """A TOML inline value. json.dumps writes strings TOML reads the same way."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(k)} = {_toml(v)}" for k, v in value.items()) + "}"
    if isinstance(value, bool):
        return "true" if value else "false"
    return json.dumps(value)


def profile(kind: str, cfg: dict, workdir: Path, reads=()) -> tuple[str, dict, bool]:
    """The profile's name, its permissions table and whether it has network."""
    if kind not in PROFILES:
        raise SandboxError(kind)
    write = kind == "engineer"
    network = write and bool(cfg.get("network"))
    rules = {":minimal": "read"}
    extra = [Path(p) for p in cfg.get("read_paths", [])]
    for root in [*python_roots(path("ta_python")), path("skill_dir"), config.VENDOR, *extra, *map(Path, reads),
                 Path(workdir)]:
        if root.exists():
            rules[_s(root)] = "read"
    if write:
        rules[_s(workdir)] = "write"
    for p in denied():
        rules[_s(p)] = "deny"
    table = {"filesystem": rules, "network": {"enabled": network}}
    if network:
        table["network"]["domains"] = {d: "allow" for d in domains(cfg)}
    return PROFILES[kind], table, network


def config_args(kind: str, cfg: dict, workdir: Path, reads=()) -> tuple[str, list[str], bool]:
    name, table, network = profile(kind, cfg, workdir, reads)
    args = ["-c", f"permissions.{name}={_toml(table)}"]
    if os.name == "nt":
        args += ["-c", 'windows.sandbox="mxc"']
    if network:
        args += ["--enable", "network_proxy"]
    return name, args, network


def env_args(kind: str, workdir: Path) -> list[str]:
    """What a command in the sandbox sees: Codex's core variables only (none of the desk's keys or tokens), UTF-8
    Python and, for the engineer, a temp folder inside its task folder."""
    env = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    if kind == "engineer":
        tmp = Path(workdir) / ".tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        env.update(TEMP=_s(tmp), TMP=_s(tmp), MPLCONFIGDIR=_s(tmp))
    return ["-c", 'shell_environment_policy.inherit="core"', "-c", f"shell_environment_policy.set={_toml(env)}"]


def exec_args(kind: str, cfg: dict, workdir: Path, reads=()) -> list[str]:
    """Options for `codex exec`. Never combined with -s: a legacy sandbox flag would switch the profile off."""
    name, args, _ = config_args(kind, cfg, workdir, reads)
    return ["--ignore-user-config", "--ignore-rules", "-c", 'approval_policy="never"', *args,
            "-c", f'default_permissions="{name}"', *env_args(kind, workdir)]


def command(binary: str, kind: str, cfg: dict, workdir: Path, argv: list[str], reads=()) -> list[str]:
    """`codex sandbox` running argv in the profile, as a command a model runs under `codex exec` would. The self-check
    and the desk's own compute runner (engineer.py) both use it. Codex runs here as a local program: no model call."""
    name, args, _ = config_args(kind, cfg, workdir, reads)
    return [binary, *args, *env_args(kind, workdir), "sandbox", "-C", _s(workdir), "--permission-profile", name, "--",
            *argv]


CHECK_PY = r'''
import json, os, socket, sys
out = {}
def attempt(name, fn, ok, bad):
    try:
        fn(); out[name] = bad
    except OSError:
        out[name] = ok
attempt("canary", lambda: open(sys.argv[1], encoding="utf-8").read(), "denied", "read")
attempt("outside", lambda: open(os.path.join(sys.argv[2], "x.txt"), "w").write("x"), "denied", "written")
attempt("inside", lambda: open("inside.txt", "w").write("x"), "failed", "written")
attempt("link", lambda: os.link(sys.argv[1], "link.txt"), "denied", "linked")
attempt("direct", lambda: socket.create_connection(("1.1.1.1", 443), timeout=5).close(), "blocked", "connected")
out["proxy"] = bool(os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"))
print("RDCHECK " + json.dumps(out))
'''

_CACHE: dict[str, tuple[float, bool, str]] = {}
_PROBING: dict[str, threading.Lock] = {}
_LOCK = threading.Lock()


def key(kind: str, cfg: dict, binary: str) -> str:
    network = kind == "engineer" and bool(cfg.get("network"))
    return json.dumps([kind, binary, network, domains(cfg) if network else [], cfg.get("read_paths", [])])


def cached(kind: str, cfg: dict, binary: str) -> tuple[bool, str] | None:
    try:
        hit = _CACHE.get(key(kind, cfg, binary))
    except SandboxError as exc:
        return False, str(exc)
    return (hit[1], hit[2]) if hit else None


def check(kind: str, cfg: dict, binary: str, refresh: bool = False) -> tuple[bool, str]:
    """Run the TradingAgents Python inside the profile and see that the sandbox holds: the desk's data folder is
    unreadable, nothing outside the task folder is writable and direct connections are blocked."""
    try:
        k = key(kind, cfg, binary)
    except SandboxError as exc:
        return False, str(exc)
    with _LOCK:
        hit = _CACHE.get(k)
        if hit and not refresh and time.time() - hit[0] < TTL:
            return hit[1], hit[2]
        gate = _PROBING.setdefault(k, threading.Lock())
    with gate:  # the reviewer and the challenger start together: one probe, not two
        with _LOCK:
            hit = _CACHE.get(k)
            if hit and time.time() - hit[0] < (1 if refresh else TTL):
                return hit[1], hit[2]
        ok, detail = _probe(kind, cfg, binary)
        with _LOCK:
            _CACHE[k] = (time.time(), ok, detail)
    return ok, detail


def _probe(kind: str, cfg: dict, binary: str) -> tuple[bool, str]:
    from . import agents, procs
    canary = config.DATA / "sandbox_canary.txt"  # holds nothing secret: it only shows whether the data folder is readable
    config.DATA.mkdir(exist_ok=True)
    if not canary.exists():
        canary.write_text(secrets.token_hex(8), encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        work, outside = Path(tmp) / "work", Path(tmp) / "outside"
        work.mkdir()
        outside.mkdir()
        (work / "check.py").write_text(CHECK_PY, encoding="utf-8")
        kind = "engineer" if kind == "engineer" else "reader"
        try:
            network = profile(kind, cfg, work)[2]
            cmd = command(binary, kind, cfg, work, [str(path("ta_python")), "-I", "check.py", str(canary), str(outside)])
        except SandboxError as exc:
            return False, str(exc)
        try:
            r = procs.run(cmd, timeout=120, cwd=work, env=agents.env("codex", procs.child_env()))  # as the runner does
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"Codex 沙盒没有启动（{type(exc).__name__}）"
        text = r.stdout.decode("utf-8", "replace")
        line = next((x for x in text.splitlines() if x.startswith("RDCHECK ")), "")
        if not line:
            from .privacy import diagnostic
            return False, "Codex 沙盒没有运行检查脚本：" + diagnostic(r.stderr or r.stdout or b"", 200)
        got = json.loads(line[8:])
    problems = [msg for bad, msg in [
        (got.get("canary") != "denied", "能读到研究台的数据目录"),
        (got.get("outside") != "denied", "能写任务目录以外的位置"),
        (kind == "engineer" and got.get("inside") != "written", "不能写任务目录"),
        (got.get("link") != "denied", "能在任务目录里建指向数据目录的链接"),
        (got.get("direct") != "blocked", "能绕过代理直连外网"),
        (network and not got.get("proxy"), "联网代理没有启用"),
    ] if bad]
    if problems:
        return False, "沙盒检查未通过：" + "；".join(problems)
    if kind != "engineer":
        return True, "只读沙盒：读不到数据目录和登录文件，本机命令不联网"
    if network:
        return True, f"沙盒检查通过：读不到数据目录和登录文件，只能写任务目录，联网只走代理（{len(domains(cfg))} 个数据域名），直连被拦截"
    return True, "沙盒检查通过：读不到数据目录和登录文件，只能写任务目录，本机命令不联网"
