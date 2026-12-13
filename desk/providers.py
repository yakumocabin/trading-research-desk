"""Configured model sources and shared, non-generating availability probes."""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit

from . import agents, keystore, procs, quota, sandbox
from .config import settings
from .privacy import diagnostic, redact

VENDORS = {"claude": "Claude", "gpt": "GPT", "gemini": "Gemini", "deepseek": "DeepSeek",
           "qwen": "通义千问", "kimi": "Kimi", "glm": "智谱", "other": "其他"}
_CACHE: dict[tuple, tuple[float, bool, str]] = {}
_LOCK = threading.RLock()
# Sources whose last test proved them unusable: provider name -> ("key" | "model", reason). "key" is the credential the
# source shares with others (an API key, or the desk's login for a CLI). Having one is not the same as having a
# working one, so a source that failed its test is shown as unavailable until the credential changes or a later test
# passes. Kept in memory only; network errors never land here because they may be temporary.
_FAILED: dict[str, tuple[str, str]] = {}
# A Claude login token saved the old way (`claude setup-token`, before the desk had its own login: agents.py). It is
# used only while the desk is not signed in to Claude Code, handed only to the claude child process, never to
# os.environ. New tokens are no longer taken; the 模型来源 page offers to delete it.
CLAUDE_TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
# What a CLI says when its login is missing, rejected or expired.
_AUTH = re.compile(r"401|unauthori[sz]ed|invalid.{0,20}(key|token)|oauth|expired|/login|not logged in|log ?in again|"
                   r"not signed in|authenticat|credential|refresh token", re.I)
# What a CLI says when the login works but its quota is used up for now.
_SPENT = re.compile(r"rate.?limit|usage limit|limit (reached|exceeded)|quota|resource.?exhausted|\b429\b", re.I)
# Effort (思考强度), set per position in the org page, lowest first. Claude (CLI --effort, API output_config.effort)
# and the OpenAI API (reasoning_effort) have the first five; Codex (model_reasoning_effort) also has ultra, maximum
# reasoning that may hand parts of the work to sub-agents. Codex's persistent ("keep working on long-running tasks")
# does not fit a desk call, so it is left out.
LEVELS = ("low", "medium", "high", "xhigh", "max", "ultra")
_FIVE = {lv: lv for lv in LEVELS[:5]} | {"ultra": "max"}
# DeepSeek has none/low/high/max and maps medium and xhigh to high itself (API docs, 2026-12-12).
_DEEPSEEK = {"low": "low", "medium": "high", "high": "high", "xhigh": "high", "max": "max", "ultra": "max"}
# Gemini through Antigravity: each model comes in Low, Medium, High and XHigh (`agy models`, 2026-12-13).
_AGY = {"low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "xhigh", "ultra": "xhigh"}
# Each vendor's own names for its levels: the Claude app's effort menu (its Extra is xhigh in the API and the CLI), GPT's
# in its Chinese apps (极高 is OpenAI's Chinese name for Extra high), DeepSeek's API values, Antigravity's model menu.
# Another vendor shows the level ids.
EFFORT_NAMES = {
    "claude": {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra", "max": "Max"},
    "gpt": {"low": "轻度", "medium": "中", "high": "高", "xhigh": "极高", "max": "最高", "ultra": "Ultra"},
    "deepseek": {"low": "low", "high": "high", "max": "max"},
    "gemini": {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "XHigh"},
}


class ProviderError(RuntimeError):
    pass


def key_changed(env: str) -> None:
    with _LOCK:
        for kind in ("openai_compat", "anthropic_api"):
            _CACHE.pop((kind, env), None)
        for name, p in _REGISTRY.items():
            if p.key_env == env and (p.secret or p.kind == "claude_cli"):  # the old Claude token, too
                _FAILED.pop(name, None)


def _login_changed(kind: str) -> None:
    """The desk signed in or out of a CLI (agents.py): earlier test results for its sources no longer hold."""
    with _LOCK:
        for name, p in _REGISTRY.items():
            if p.kind == kind:
                _FAILED.pop(name, None)


agents.on_change(_login_changed)


def _http_message(exc: urllib.error.HTTPError, key: str, limit: int) -> str:
    with exc:
        body = exc.read(16000).decode("utf-8", "replace")
    try:
        error = json.loads(body)
        if isinstance(error, dict):
            error = error.get("error", error)
        if isinstance(error, dict):
            error = error.get("message", "")
        if isinstance(error, str):
            body = error
    except ValueError:
        pass
    return diagnostic(body.replace(key, "[已隐藏]"), limit)


def _label(model: str) -> str:
    if model.startswith("gpt-"):
        return "GPT-" + "-".join(p.capitalize() for p in model[4:].split("-"))
    if model.startswith("claude-"):
        return "Claude " + re.sub(r"(\d+) (\d+)$", r"\1.\2", model[7:].replace("-", " ").title())
    return model


def find_claude_bin(cfg_bin: str = "") -> str | None:
    if cfg_bin and Path(cfg_bin).exists():
        return cfg_bin
    if os.environ.get("CLAUDE_BIN") and Path(os.environ["CLAUDE_BIN"]).exists():
        return os.environ["CLAUDE_BIN"]
    w = shutil.which("claude")
    if w:
        return w
    base = os.environ.get("LOCALAPPDATA", "")
    found = glob.glob(os.path.join(base, "Claude-Data", "*", "claude-code", "*", "*", "claude.exe"))

    def ver(p):
        try:
            return tuple(int(x) for x in Path(p).parent.parent.name.split("."))
        except ValueError:
            return (0,)
    return max(found, key=ver) if found else None


def find_agy_bin(cfg_bin: str = "") -> str | None:
    """Antigravity's CLI. Its installer puts agy.exe in %LOCALAPPDATA%\\agy\\bin and adds that to your PATH, which a
    desk started before the install does not see yet."""
    if cfg_bin and Path(cfg_bin).exists():
        return cfg_bin
    w = shutil.which("agy")
    if w:
        return w
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
    return str(local) if os.environ.get("LOCALAPPDATA") and local.is_file() else None


class Provider:
    def __init__(self, name: str, cfg: dict):
        self.name, self.cfg = name, cfg
        self.kind = cfg["kind"]
        self.model = cfg.get("model", "")
        inferred = {"claude_cli": "claude", "anthropic_api": "claude", "codex": "gpt",
                    "antigravity": "gemini"}.get(self.kind)
        self.vendor = cfg.get("vendor") or inferred or next(
            (v for v in VENDORS if self.model.lower().startswith(v)), "other")
        self.family = {"claude": "anthropic", "gpt": "openai"}.get(self.vendor, self.vendor)
        self.label = cfg.get("label") or _label(self.model) or VENDORS.get(self.vendor, name)
        self.agent = self.kind in agents.KINDS
        # Sources with an API key the user can type into the UI.
        self.secret = self.kind in ("openai_compat", "anthropic_api")
        # Claude Code, Codex and Antigravity sign in to folders of the desk's own (agents.py).
        self.managed = self.kind in agents.KINDS
        self.key_env = CLAUDE_TOKEN_ENV if self.kind == "claude_cli" else cfg.get(
            "api_key_env", "ANTHROPIC_API_KEY" if self.kind == "anthropic_api" else "OPENAI_API_KEY")
        self.how_to_enable = {
            "claude_cli": "在「模型来源」页点「登录」，用你的 Claude 账户登录研究台（要装有 Claude 桌面版或 Claude Code）。",
            "codex": "在「模型来源」页点「登录」，用你的 ChatGPT 账户登录研究台（要装有 Codex CLI）。",
            "antigravity": "在「模型来源」页点「登录」，用你的 Google 账户登录研究台（要装有 Antigravity CLI，agy）。",
        }.get(self.kind, f"在「模型来源」页填写 API 密钥，或设置环境变量 {self.key_env}。")
        self.timeout = int(cfg.get("timeout_s", 1200))

    def binary(self) -> str | None:
        if self.kind == "claude_cli":
            return find_claude_bin(self.cfg.get("bin", ""))
        if self.kind == "antigravity":
            return find_agy_bin(self.cfg.get("bin", ""))
        return shutil.which(self.cfg.get("bin") or "codex")

    def available(self, refresh: bool = False) -> tuple[bool, str]:
        ok, why = self._reachable(refresh)
        failed = _FAILED.get(self.name) if self.group else None
        return (False, failed[1]) if ok and failed else (ok, why)

    @property
    def group(self) -> str | None:
        """Sources that share this one's credential, so that a test proving it bad fails them all: every source of
        the same CLI (the desk's one login for it), every source reading the same API key."""
        if self.managed:
            return "login:" + self.kind
        return "key:" + self.key_env if self.secret else None

    def _reachable(self, refresh: bool) -> tuple[bool, str]:
        binary = self.binary() if self.agent else None
        if self.managed:  # agents.status keeps its own short cache, and every sign-in or logout clears it
            if not binary:
                return False, self.how_to_enable
            got = agents.status(self.kind, binary, refresh)
            if got["signed_in"] and self.kind == "antigravity" and not self._agy_has_model(got.get("models")):
                listed = sorted({m.rsplit("-", 1)[0] for m in got["models"]})
                return False, (f"研究台登录的 Google 账户在 Antigravity 里用不了 {self.model}"
                               f"（能用的：{'、'.join(listed[:6])}）。")
            if got["signed_in"]:
                return True, "可用"
            if self.kind == "claude_cli" and self._saved_token():
                return True, "可用（旧令牌）"
            return False, got["error"] or self.how_to_enable
        key = (self.kind, binary if self.agent else self.key_env)
        with _LOCK:
            cached = _CACHE.get(key)
            if cached and not refresh and time.monotonic() - cached[0] < (600 if cached[1] else 300):
                return cached[1:]
        try:
            ok = self._probe()
        except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
            ok = False
        why = "可用" if ok else self.how_to_enable
        with _LOCK:
            _CACHE[key] = time.monotonic(), ok, why
        return ok, why

    def _probe(self) -> bool:
        return bool(keystore.get(self.key_env))  # every CLI has a login of the desk's own, checked by agents.status

    def _agy_has_model(self, models) -> bool:
        """Whether the models `agy models` listed for the desk's account include this source's, in some effort level.
        True when agy could not say."""
        if not isinstance(models, list):
            return True
        return any(m == self.model or m.startswith(self.model + "-") for m in models)

    def _agy_model(self, effort: str | None) -> str:
        """agy names a model and its effort level together, such as gemini-4-hydrogen-high; a model listed without
        levels goes by its own name."""
        level = _AGY.get(effort or str(self.cfg.get("reasoning") or "high"), "high")
        models = agents.status(self.kind, self.binary()).get("models")
        if isinstance(models, list) and self.model in models and f"{self.model}-{level}" not in models:
            return self.model
        return f"{self.model}-{level}"

    def _saved_token(self) -> str | None:
        """The old Claude login token, if one was saved (or set in the environment) before the desk had its own."""
        try:
            return keystore.get(CLAUDE_TOKEN_ENV) if self.kind == "claude_cli" else None
        except (OSError, ValueError):
            return None

    def legacy_token(self) -> str | None:
        """The old token, while the desk has no Claude Code login of its own; afterwards it is not used at all."""
        token = self._saved_token()
        if token and agents.status(self.kind, self.binary())["signed_in"]:
            return None
        return token

    def login_info(self) -> dict | None:
        """The desk's own login for this CLI (agents.py), for the 模型来源 page: who is signed in, the old token if
        one is left, the state of a sign-in window, and the same login as a command for your own terminal."""
        if not self.managed:
            return None
        binary = self.binary()
        signin = agents.signin_state(self.kind)  # noticing that a sign-in window closed checks the login again
        got = agents.status(self.kind, binary)
        legacy = None
        if self.kind == "claude_cli":
            k = keystore.status(CLAUDE_TOKEN_ENV)
            legacy = {x: k.get(x) for x in ("set", "source", "tail", "saved_at", "error")} if k.get("set") else None
        return dict(got, cli=agents.CLI[self.kind], account=agents.ACCOUNT[self.kind], found=bool(binary),
                    using="desk" if got["signed_in"] else "legacy" if legacy else None, legacy=legacy,
                    signin=signin, command=agents.manual_command(self.kind, binary) if binary else None)

    @property
    def effort_map(self) -> dict[str, str]:
        """The level this source runs at for each level a position asks for; empty when it takes no effort setting.
        A source's own `efforts` list (e.g. ["low", "high"]; [] turns it off) maps each level to the nearest listed
        one at or above it."""
        listed = self.cfg.get("efforts")
        if listed is not None:
            ok = [lv for lv in LEVELS if lv in (listed or ())]
            return {lv: next((o for o in ok if LEVELS.index(o) >= i), ok[-1]) for i, lv in enumerate(LEVELS)} if ok else {}
        if self.kind == "codex":
            return {lv: lv for lv in LEVELS}
        if self.kind in ("claude_cli", "anthropic_api") or (self.kind == "openai_compat" and self.vendor == "gpt"):
            return dict(_FIVE)
        if self.kind == "openai_compat" and self.vendor == "deepseek":
            return dict(_DEEPSEEK)
        if self.kind == "antigravity":
            return dict(_AGY)
        return {}  # Qwen and other compatible APIs: the model's own default

    @property
    def efforts(self) -> list[str]:
        """The levels this source really has, lowest first."""
        got = set(self.effort_map.values())
        return [lv for lv in LEVELS if lv in got]

    @property
    def effort_names(self) -> dict[str, str]:
        """What this source's vendor calls each level it has."""
        names = EFFORT_NAMES.get(self.vendor, {})
        return {lv: names.get(lv, lv) for lv in self.efforts}

    def effort_for(self, level: str | None) -> str | None:
        return self.effort_map.get(level) if level else None

    def describe(self) -> dict:
        login = self.login_info()  # first: it may notice a finished sign-in, which availability then reflects
        ok, why = self.available()
        web = bool(self.cfg.get("web") or self.cfg.get("search"))
        return {"id": self.name, "name": self.name, "kind": self.kind, "agent": self.agent, "vendor": self.vendor,
                "model": self.model, "label": self.label, "family": self.family, "available": ok, "status": why,
                "web": web, "web_search": web, "how_to_enable": self.how_to_enable,
                "key": keystore.status(self.key_env) if self.secret else None, "login": login,
                "sandbox": self.sandbox_status(), "efforts": self.efforts, "effort_names": self.effort_names}

    @property
    def runs_code(self) -> bool:
        """A Codex source with a writable sandbox runs its own code as the engineer; any other model holding the post
        writes code that the desk runs in the same sandbox (engineer.py)."""
        return self.kind == "codex" and self.cfg.get("sandbox") == "workspace-write"

    def sandbox_kind(self) -> str | None:
        if self.kind != "codex":
            return None
        return "engineer" if self.runs_code else "reader"

    def sandbox_cfg(self, kind: str) -> dict:
        return sandbox.engineer_settings(self.cfg) if kind == "engineer" else self.cfg

    def sandbox_status(self, refresh: bool = False) -> dict | None:
        """The last sandbox check for this Codex source; refresh runs it again (a few seconds, no model call)."""
        kind, binary = self.sandbox_kind(), self.binary() if self.kind == "codex" else None
        if not kind or not binary:
            return None
        cfg = self.sandbox_cfg(kind)
        got = sandbox.check(kind, cfg, binary, refresh=True) if refresh else sandbox.cached(kind, cfg, binary)
        if got is None:
            return None
        detail = got[1] + ("；网页搜索由 OpenAI 那边执行，不受沙盒影响" if got[0] and self.cfg.get("search") else "")
        return {"kind": kind, "ok": got[0], "detail": detail}

    def complete(self, prompt: str, system: str = "", workdir: Path | None = None, owner: str | None = None,
                 write: bool = False, reads=(), effort: str | None = None) -> str:
        """write: an approved compute task. Only then may a Codex source write its task folder and use the network its
        profile allows (see sandbox.py); chat, pipeline and review calls always run read-only, whoever holds the
        position. reads: more folders the engineer may read, such as the run's ground data. effort: the position's
        level (LEVELS), mapped to what this source has; None leaves the source's own default."""
        try:
            prompt, system = redact(prompt), redact(system)
            level = self.effort_for(effort)
            if not self.agent:
                return redact(self._api(prompt, system, level))
            binary = self.binary()
            if not binary:
                raise ProviderError(self.how_to_enable)
            return redact(self._cli(binary, prompt, system, workdir, owner, write=write, reads=reads, effort=level))
        except (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError, subprocess.TimeoutExpired) as exc:
            raise ProviderError(f"{self.label} 调用失败（{type(exc).__name__}）") from None

    def _api_base(self) -> str:
        if self.kind == "anthropic_api":
            base = self.cfg.get("base_url", "https://api.anthropic.com").rstrip("/")
            return base if base.endswith("/v1") else base + "/v1"
        return self.cfg["base_url"].rstrip("/")

    def _api_headers(self, key: str) -> dict:
        if self.kind == "anthropic_api":
            return {"x-api-key": key, "anthropic-version": "2023-06-01"}
        return {"Authorization": f"Bearer {key}"}

    def check_login(self) -> dict:
        """The CLIs keep their own logins (the desk never sees them). A one-word reply at the lowest effort proves the
        login and the model work, for a sliver of quota."""
        binary = self.binary()
        if not binary:
            return dict(ok=False, message=self.how_to_enable, models=[])
        if self.managed and not agents.status(self.kind, binary)["signed_in"] and not self._saved_token():
            return dict(ok=False, message=f"研究台还没有登录 {agents.CLI[self.kind]}：在「模型来源」页点「登录」。", models=[])
        if self.kind == "claude_cli":
            return self._check_claude(binary)
        ok, proved = False, None
        try:
            self._cli(binary, "只回复两个字母：OK", "", None, None, timeout=180, effort=self.effort_for("low"))
            ok, proved, message = True, "ok", f"登录有效，{self.label} 可以使用。"
        except (ProviderError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            said = diagnostic(str(exc), 240)
            message = f"{self.label} 测试没有通过：{said}"
            if _SPENT.search(said):  # temporary: nothing is marked
                message = f"登录有效，但额度暂时用完了：{said.split('：', 1)[-1]}"
            elif self.managed and _AUTH.search(message):
                proved = "key"  # the desk's login for this CLI was rejected: every source of that CLI is unusable
            elif self.kind == "antigravity" and re.search(r"invalid model|not recognized as a known model", said, re.I):
                proved = "model"  # this model only: the account may use others
        message = redact(message)
        if self.managed:
            self._remember(proved, message)
        return dict(ok=ok, message=message, models=[])

    def check_key(self) -> dict:
        if not self.secret:
            raise ProviderError("这个来源用登录，没有 API 密钥可填。")
        key = keystore.get(self.key_env)
        if not key:
            return dict(ok=False, message="还没有填写密钥。", models=[])
        base = self._api_base()
        ok, models, proved = False, [], None  # proved: what the test showed for sure ("ok", "key", "model")
        try:
            req = urllib.request.Request(base + "/models", headers=self._api_headers(key))
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    rows = json.load(resp)["data"]
            except urllib.error.HTTPError as exc:
                detail = _http_message(exc, key, 160)
                if exc.code in (401, 403):
                    message, proved = f"密钥无效或没有权限（HTTP {exc.code}）。" + detail, "key"
                else:
                    message = f"{self.label} 返回 HTTP {exc.code}：{detail}"
            else:
                if not isinstance(rows, list):
                    raise ValueError()
                # Gemini's compatible API lists its models as models/<id>.
                models = [row["id"].removeprefix("models/") for row in rows
                          if isinstance(row, dict) and isinstance(row.get("id"), str)]
                ok = not models or self.model in models
                proved = "ok" if ok else "model"
                message = (f"密钥有效，{self.model} 可以使用。" if ok else
                           f"密钥有效，但模型 {self.model} 不在可用列表里（可用：{'、'.join(models[:8])}）。")
        except (OSError, HTTPException) as exc:
            message = f"连不上 {urlsplit(base).hostname}（{type(exc).__name__}）。"
        except (KeyError, ValueError, TypeError):
            message = f"{self.label} 返回了无效的模型列表。"
        message = redact(message.replace(key, "[已隐藏]"))
        self._remember(proved, message)
        return dict(ok=ok, message=message, models=[redact(model.replace(key, "[已隐藏]")) for model in models[:20]])

    def _check_claude(self, binary: str) -> dict:
        """Claude Code has no free way to prove a login works, so this asks the source's own model for a one-word
        reply."""
        token = self.legacy_token()  # only to keep it out of the message
        what = "旧令牌" if token else "登录"
        ok, proved = False, None
        try:
            self._cli(binary, "只回复两个字母：OK", "", None, None, timeout=180, effort=self.effort_for("low"))
            ok, proved, message = True, "ok", f"{what}有效，{self.label} 可以使用。"
        except ProviderError as exc:
            message = str(exc)
            said = message.split("：", 1)[-1]  # Claude's own words, without "<this model> 退出（1）"
            if _AUTH.search(message):
                proved, message = "key", f"{what}无效或已过期：" + said  # shown on every Claude card
            elif re.search(r"usage credits|requires? credits|not (included|available) (in|on|with) your "
                           r"(plan|subscription)", message, re.I):
                # The login works, but this model is billed outside the subscription: only this source is unusable.
                proved, message = "model", (f"{what}有效，但 {self.label} 要用另外购买的用量额度（usage credits）。"
                                            "可以在 claude.ai 的用量设置里开通，或把它担任的岗位换成别的 Claude 模型。")
            elif re.search(r"rate.?limit|usage limit|limit (reached|exceeded)", message, re.I):
                message = f"{what}有效，但额度暂时用完了：" + said  # temporary: nothing is marked
        except (OSError, subprocess.TimeoutExpired, procs.Stopped) as exc:
            message = f"{self.label} 测试失败（{type(exc).__name__}）。"
        message = redact(message.replace(token, "[已隐藏]") if token else message)
        self._remember(proved, message)
        return dict(ok=ok, message=message, models=[])

    def _remember(self, proved: str | None, message: str) -> None:
        """A rejected key or login fails every source that shares it; a retired model fails only this source."""
        if proved is None:
            return
        with _LOCK:
            peers = [p.name for p in registry().values() if p.group and p.group == self.group]
            for name in peers:
                if proved == "key":
                    _FAILED[name] = ("key", message)
                elif _FAILED.get(name, ("",))[0] == "key":  # the key works after all
                    del _FAILED[name]
            if proved == "model":
                _FAILED[self.name] = ("model", message)
            elif proved == "ok":
                _FAILED.pop(self.name, None)

    def _api(self, prompt: str, system: str, effort: str | None = None) -> str:
        key = keystore.get(self.key_env)
        if not key:
            raise ProviderError(self.how_to_enable)
        messages = [{"role": "user", "content": prompt}]
        body = {"model": self.model, "messages": messages}
        headers = {"Content-Type": "application/json", **self._api_headers(key)}
        anthropic = self.kind == "anthropic_api"
        if anthropic:
            url = self._api_base() + "/messages"
            # Thinking counts toward max_tokens and cannot be turned off on Claude Opus 5.5, so the top levels get room.
            body["max_tokens"] = self.cfg.get("max_tokens", 32000 if effort in ("xhigh", "max") else 16000)
            if effort:  # Claude Opus 5.5 runs at medium when this is left out
                body["output_config"] = {"effort": effort}
            if system:
                body["system"] = system
        else:
            url = self._api_base() + "/chat/completions"
            if effort or "reasoning" in self.cfg:
                body["reasoning_effort"] = effort or self.cfg["reasoning"]
            if system:
                messages.insert(0, {"role": "system", "content": system})
            if "max_tokens" in self.cfg:
                body["max_tokens"] = self.cfg["max_tokens"]
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.load(resp)
        except urllib.error.HTTPError as exc:
            detail = _http_message(exc, key, 200)
            raise ProviderError(f"{self.label} 请求失败（HTTP {exc.code}）：{detail}") from None
        cut = data.get("stop_reason") == "max_tokens" if anthropic else data["choices"][0].get("finish_reason") == "length"
        if cut:
            raise ProviderError(f"{self.label} 的回复超过 max_tokens 上限，被截断了。可以调低这个岗位的思考强度，"
                                "或在 config.toml 里给这个来源调高 max_tokens。")
        if anthropic:
            content = "".join(b["text"] for b in data["content"] if b.get("type") == "text").strip()
        else:
            content = (data["choices"][0]["message"].get("content") or "").strip()
            if not content:
                raise ProviderError(f"{self.label} 没有返回正文")
        return content.replace(key, "[已隐藏]")

    def child_env(self) -> dict[str, str]:
        """The environment for this CLI: the server's, without anyone's keys or tokens. Claude Code, Codex and
        Antigravity run against the desk's own login folders (agents.py), so an API key in the server's environment
        cannot bill a desk call and your own settings and plugins stay out. Until the desk signs in to Claude Code,
        the old saved token still works: only this child gets it, never os.environ."""
        env = agents.env(self.kind, procs.child_env())
        token = self.legacy_token() if self.kind == "claude_cli" else None
        if token:
            env[CLAUDE_TOKEN_ENV] = token
        return env

    def _cli(self, binary: str, prompt: str, system: str, workdir: Path | None, owner: str | None,
             timeout: float | None = None, write: bool = False, reads=(), effort: str | None = None) -> str:
        env = self.child_env()
        text = (system + "\n\n" if system else "") + prompt
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "answer.txt"
            wd = Path(workdir) if workdir else Path(tmp) / "work"  # a call without a folder gets an empty one
            wd.mkdir(parents=True, exist_ok=True)
            if self.kind == "codex":
                # The desk's own config replaces the user's (see sandbox.py), so the reasoning level is always set.
                cmd = [binary] + (["--search"] if self.cfg.get("search") else []) + [
                    "exec", "-m", self.model, "--skip-git-repo-check", "--ephemeral", "-C", str(wd), "-o", str(output),
                    "-c", f'model_reasoning_effort="{effort or self.cfg.get("reasoning") or "high"}"',
                    *agents.store_args()]  # exec skips the desk's config.toml (--ignore-user-config): say it here
                kind = "engineer" if write else "reader"
                scfg = self.sandbox_cfg(kind)
                ok, why = sandbox.check(kind, scfg, binary)
                if ok:
                    try:
                        cmd += sandbox.exec_args(kind, scfg, wd, reads)
                    except sandbox.SandboxError as exc:
                        raise ProviderError(f"{self.label} 沙盒配置无效：{exc}") from None
                elif write:
                    raise ProviderError(f"执行端沙盒不可用，计算没有运行：{why}")
                else:  # no MXC here: plain read-only, still without the user's plugins, MCP servers and rules
                    cmd += ["--ignore-user-config", "--ignore-rules", "-c", 'approval_policy="never"', "-s", "read-only"]
                cmd.append("-")
            elif self.kind == "claude_cli":
                web = self.cfg.get("web", False)
                cmd = [binary, "-p", "--output-format", "stream-json", "--verbose", "--model", self.model,
                       "--tools", "WebSearch,WebFetch" if web else "", "--no-session-persistence",
                       "--strict-mcp-config", "--max-turns", "8" if web else "1"]
                if web:
                    cmd += ["--allowedTools", "WebSearch,WebFetch"]
                if effort:  # set explicitly, so your own Claude Code effort setting does not leak into desk calls
                    cmd += ["--effort", effort]
                if system:
                    cmd += ["--system-prompt", system]
                text = prompt
            else:
                # agy -p takes the prompt only as an argument, too short for a study's material: it goes on stdin as
                # one JSON line instead. The desk's agent has no tools (or web search only) and its settings deny
                # every tool action (agents.py); the desk deletes the conversation agy keeps of the run afterwards.
                cmd = [binary, "--input-format", "stream-json", "--output-format", "stream-json",
                       "--model", self._agy_model(effort), *agents.agy_args(bool(self.cfg.get("web"))),
                       "--disable-slash-commands"]
                text = json.dumps({"event": "user", "message": {"content": text}}, ensure_ascii=False) + "\n"
            try:
                r = procs.run(cmd, input=text.encode(), timeout=timeout or self.timeout, cwd=wd, owner=owner, env=env)
            finally:
                if write:
                    shutil.rmtree(wd / ".tmp", ignore_errors=True)
            result, error = (None, "")
            if self.kind == "antigravity":
                run = None
                for line in r.stdout.splitlines():
                    try:
                        event = json.loads(line)
                        if event.get("event") == "init":
                            run = event.get("conversation_id") or run
                        elif event.get("event") == "result":
                            res = event["result"]
                            run = res.get("conversation_id") or run
                            if res.get("status") == "SUCCESS":
                                result = res.get("response")
                            else:  # agy's own words: a bad model name, a missing login, a used-up quota
                                error = str(res.get("error") or res.get("response") or res.get("status") or "")
                    except (ValueError, AttributeError, TypeError, KeyError):
                        continue
                agents.drop_conversation(run)
                agents.usage_changed()
            if self.kind == "claude_cli":
                for line in r.stdout.splitlines():
                    try:
                        event = json.loads(line)
                        if event.get("type") == "result":
                            if event.get("is_error"):  # Claude reports failures such as a bad login here, not on stderr
                                error = str(event.get("result") or event.get("error") or "")
                            else:
                                result = event.get("result")
                        if event.get("type") == "rate_limit_event":
                            quota.remember_claude(event)
                    except (ValueError, AttributeError, TypeError, OverflowError, OSError):
                        continue
            if r.returncode:
                raise ProviderError(f"{self.label} 退出（{r.returncode}）：{diagnostic(error or r.stderr or b'', 300)}")
            if self.kind == "codex":
                return output.read_text(encoding="utf-8").strip()
            if error or not isinstance(result, str) or not result.strip():
                who = "Claude" if self.kind == "claude_cli" else self.label
                raise ProviderError(f"{who} 未返回正文{('：' + diagnostic(error, 300)) if error else ''}")
            return result.strip()


_REGISTRY: dict[str, Provider] = {}


def registry() -> dict[str, Provider]:
    with _LOCK:
        if not _REGISTRY:
            for name, cfg in settings().get("providers", {}).items():
                if cfg.get("kind") in ("codex", "claude_cli", "antigravity", "openai_compat", "anthropic_api"):
                    _REGISTRY[name] = Provider(name, cfg)
        return _REGISTRY


def sandbox_binary() -> str | None:
    """The Codex CLI that runs the engineer sandbox, whichever model holds the post."""
    for p in registry().values():
        if p.kind == "codex" and p.binary():
            return p.binary()
    return shutil.which("codex")


def gemini_usage() -> dict | None:
    """The quota of the desk's Antigravity login, for the sidebar (agents.usage); None without an Antigravity source."""
    binary = next((p.binary() for p in registry().values() if p.kind == "antigravity"), None)
    return agents.usage(binary) if binary else None


def refresh_all() -> list[dict]:
    agents.forget()
    with _LOCK:
        _CACHE.clear()
        sources = list(registry().values())
    logins = {(p.kind, p.binary()) for p in sources if p.managed}
    probes = {}  # each distinct sandbox check once, not once per Codex source
    for p in sources:
        kind, binary = p.sandbox_kind(), p.binary() if p.kind == "codex" else None
        if kind and binary:
            cfg = p.sandbox_cfg(kind)
            try:
                probes.setdefault(sandbox.key(kind, cfg, binary), (kind, cfg, binary))
            except sandbox.SandboxError:
                pass  # describe() reports the bad setting
    binary = sandbox_binary()
    if binary:  # the sandbox the desk runs another model's code in (engineer.py)
        try:
            cfg = sandbox.engineer_settings()
            probes.setdefault(sandbox.key("engineer", cfg, binary), ("engineer", cfg, binary))
        except sandbox.SandboxError:
            pass
    jobs = [lambda job=job: sandbox.check(*job, refresh=True) for job in probes.values()]
    jobs += [lambda kind=kind, binary=binary: agents.status(kind, binary, refresh=True) for kind, binary in logins if binary]
    if jobs:  # a few seconds each, side by side and outside the lock so running studies keep calling models meanwhile
        with ThreadPoolExecutor(len(jobs)) as pool:
            list(pool.map(lambda job: job(), jobs))
    return [p.describe() for p in sources]
