"""Settings: config.toml (optional overrides for config.example.toml) and the API token."""
from __future__ import annotations

import secrets
import tomllib
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config.toml"
DATA = ROOT / "data"
TOKEN_FILE = DATA / "api_token.txt"


def deep_merge(base: dict, overrides: dict) -> dict:
    """Overlay nested tables, replacing lists and scalar values."""
    merged = base.copy()
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merged[key] = deep_merge(base[key], value)
        else:
            merged[key] = value
    return merged


@lru_cache(maxsize=1)
def settings() -> dict:
    base = tomllib.loads((ROOT / "config.example.toml").read_text(encoding="utf-8"))
    cfg = deep_merge(base, tomllib.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {})
    cfg.pop("roles", None)
    p = cfg.setdefault("paths", {})
    p["runs_dir"] = str(Path(p.get("runs_dir") or ROOT / "runs"))
    Path(p["runs_dir"]).mkdir(parents=True, exist_ok=True)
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
