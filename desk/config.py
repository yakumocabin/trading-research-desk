"""Settings: config.toml (optional overrides for config.example.toml) and the API token."""
from __future__ import annotations

import os
import secrets
import shutil
import sys
import tomllib
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config.toml"
DATA = ROOT / "data"
TOKEN_FILE = DATA / "api_token.txt"
VENDOR = ROOT / "vendor"  # bundled TradingAgents code the skill scripts import (vendor/README.md)


def deep_merge(base: dict, overrides: dict) -> dict:
    """Overlay nested tables, replacing lists and scalar values."""
    merged = base.copy()
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merged[key] = deep_merge(base[key], value)
        else:
            merged[key] = value
    return merged


def _resolve(value: str) -> Path:
    """A configured path: relative ones are taken from the Research Desk folder."""
    p = Path(value).expanduser()
    return p if p.is_absolute() else ROOT / p


def find_browser() -> str:
    """Microsoft Edge, or else Google Chrome, which print reports to PDF; "" when neither is installed."""
    roots = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for root in filter(None, roots):
            if (Path(root) / rel).is_file():
                return str(Path(root) / rel)
    return next(filter(None, map(shutil.which, ("msedge", "chrome", "google-chrome", "chromium"))), "")


@lru_cache(maxsize=1)
def settings() -> dict:
    base = tomllib.loads((ROOT / "config.example.toml").read_text(encoding="utf-8"))
    cfg = deep_merge(base, tomllib.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {})
    cfg.pop("roles", None)
    p = cfg.setdefault("paths", {})
    p["runs_dir"] = str(_resolve(p.get("runs_dir") or "runs"))
    p["skill_dir"] = str(_resolve(p.get("skill_dir") or "skill"))
    # The desk's own Python has the scripts' packages (requirements.txt).
    p["ta_python"] = str(_resolve(p["ta_python"])) if p.get("ta_python") else sys.executable
    p["edge"] = str(_resolve(p["edge"])) if p.get("edge") else find_browser()
    Path(p["runs_dir"]).mkdir(parents=True, exist_ok=True)
    org = cfg.setdefault("org", {})  # no position has a model until you choose one (组织)
    org.setdefault("backups", {})
    return cfg


def path(key: str) -> Path:
    return Path(settings()["paths"][key])


def skill_scripts() -> Path:
    return path("skill_dir") / "scripts"


def api_token() -> str:
    """The bearer token API clients send. Created once; keep data/api_token.txt private."""
    DATA.mkdir(exist_ok=True)
    if not TOKEN_FILE.exists():
        TOKEN_FILE.write_text("rd_" + secrets.token_urlsafe(32), encoding="utf-8")
    return TOKEN_FILE.read_text(encoding="utf-8").strip()
