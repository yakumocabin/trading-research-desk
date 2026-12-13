"""Position metadata, assignment precedence and vendor-constrained availability.

A new desk starts with no model in any position: you choose each one on the 组织 page (data/org.json). A project can
override a position, and config.toml [org] can preset one; precedence is project > org.json > config.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from threading import RLock

from . import config
from .providers import LEVELS, VENDORS, registry
from .roles import ROLES
from .store import ROLE_PREFIX, STAGES, STAGE_ZH, Run, _write_json

_LOCK = RLock()
DEFAULT_EFFORT = "high"  # every position until you change it in the org page
NOT_SET = "还没有安排模型：到「组织」页给这个岗位选一个。"
# Until 2026-12-13 a new desk came with these holders and backups (config.example.toml [org]).
# adopt_legacy_defaults() keeps them for a desk that was set up before then.
_CLAUDE_ROLES = ["director", "research_manager", "portfolio_manager", "equity", "quant", "macro", "risk", "bull",
                 "bear", "trader", "thesis", "commander", "aggressive", "conservative", "neutral"]
_LEGACY = {**dict.fromkeys(_CLAUDE_ROLES[:12], "claude_opus"), **dict.fromkeys(_CLAUDE_ROLES[12:], "claude_sonnet"),
           "web_researcher": "claude_sonnet_web", "reviewer": "gpt_astra", "challenger": "gpt_sol",
           "engineer": "codex_engineer"}
_LEGACY_BACKUPS = {**{r: ["claude_api_opus"] for r in _CLAUDE_ROLES}, "web_researcher": [], "reviewer": ["gpt_sol"],
                   "challenger": ["gpt_astra"], "engineer": []}
ORG_VERSION = 2  # data/org.json "version": 2 = positions start empty; the legacy holders were adopted if needed
UNITS = [
    ("research", "研究组", ["director", "web_researcher", "equity", "quant", "macro", "risk"]),
    ("debate", "多空辩论", ["bull", "bear", "research_manager"]),
    ("committee", "投委会", ["trader", "aggressive", "conservative", "neutral", "thesis", "portfolio_manager"]),
    ("review", "复核组", ["reviewer", "challenger"]),
    ("support", "执行与助理", ["engineer", "commander"]),
]
_EXTRA = {"engineer": ("执行端", "Engineer", None, "写代码、跑计算、取数据，不做投资判断", "", "support"),
          "commander": ("总助理", "Commander", None, "照看所有覆盖项目和你的一天", "", "support")}
POSITIONS = {}
for unit, _, members in UNITS:
    for role in members:
        zh, en, stage, duty, _, group = (ROLES | _EXTRA)[role]
        channel = {"review": "verify", "support": "research" if role == "engineer" else "all"}.get(unit, unit)
        POSITIONS[role] = dict(name=zh, en=en, stage=stage, duty=duty, group=group, unit=unit, channel=channel,
                               prefix=(ROLE_PREFIX | {"engineer": "EN", "commander": "CM"})[role])


def channel_for(role_id: str) -> str:
    if "~resp" in role_id or "~ruling" in role_id:
        return "verify"
    return POSITIONS.get(re.split("[#~]", role_id)[0], {}).get("channel", "all")


def meta() -> dict:
    from . import __version__
    desc = ["问题、标的、同业和方法", "行情、财报、公告和外部事实", "估值设定，四位专家分析",
            "多空辩论、研究经理裁决、交易方案", "风控辩论、论点检验、组合经理决策", "机器核对、独立复核、异议裁决、定稿"]
    channels = [dict(id="all", name="全员", members=list(POSITIONS), lead="portfolio_manager")]
    for key, name, lead in [("research", "研究", "director"), ("debate", "多空", "research_manager"),
                            ("committee", "投委", "portfolio_manager"), ("verify", "复核", "reviewer")]:
        channels.append(dict(id=key, name=name, lead=lead, members=[r for r in POSITIONS if channel_for(r) == key]))
    return dict(version=__version__, positions=POSITIONS, channels=channels,
                stages=[dict(id=s, name=s.title(), zh=STAGE_ZH[s].split()[1], desc=d) for s, d in zip(STAGES, desc)],
                units=[dict(id=i, name=n, positions=p) for i, n, p in UNITS],
                vendors={k: {"name": v} for k, v in VENDORS.items()})


def _saved() -> dict:
    file = config.DATA / "org.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def adopt_legacy_defaults() -> int:
    """Once, when the server starts: a desk set up before positions started empty (it has data/org.json or a run)
    keeps the holders and backups it ran with, written into org.json for every position you had not set yourself.
    A new desk is only marked, so its positions stay empty. Returns how many holders were written."""
    with _LOCK:
        file = config.DATA / "org.json"
        saved = _saved()
        if saved.get("version", 1) >= ORG_VERSION:
            return 0
        runs = Path(config.settings()["paths"]["runs_dir"])
        written = 0
        if file.exists() or any(runs.glob("*/run.json")):
            cfg = config.settings()["org"]
            for role, holder in _LEGACY.items():
                entry = dict(saved.get(role, {}))
                if not entry.get("holder") and not cfg.get(role):  # a preset in config.toml still holds it
                    entry["holder"] = holder
                    written += 1
                if "backups" not in entry and role not in cfg["backups"]:
                    entry["backups"] = list(_LEGACY_BACKUPS[role])  # the backups it had (same vendor only, as ever)
                if entry:
                    saved[role] = entry
        saved["version"] = ORG_VERSION
        config.DATA.mkdir(exist_ok=True, parents=True)
        _write_json(file, saved)
        return written


def assignment(role: str, project: dict | None = None) -> tuple[str, list[str], str]:
    """(holder, eligible backups, source). holder is "" while no model holds the position (source "none")."""
    defaults = config.settings()["org"]
    saved = _saved().get(role, {})
    override = (project or {}).get("holders", {}).get(role)
    holder = override or saved.get("holder") or defaults.get(role) or ""
    source = "project" if override else "org" if saved.get("holder") else "default" if holder else "none"
    if not holder:
        return "", [], source
    backups = saved.get("backups", defaults["backups"].get(role, []))
    pool = registry()
    return holder, [b for b in dict.fromkeys(backups) if b != holder and holder in pool and b in pool
                    and pool[b].vendor == pool[holder].vendor], source


def effort(role: str) -> str:
    """The position's effort level. Its holder and backups each run at the nearest level they have."""
    level = _saved().get(role, {}).get("effort")
    return level if level in LEVELS else DEFAULT_EFFORT


def position(role: str, project: dict | None = None) -> dict:
    holder, backups, source = assignment(role, project)
    p = registry().get(holder) if holder else None
    ok, why = p.available() if p else (False, "未配置此来源" if holder else NOT_SET)
    level = effort(role)
    out = dict(id=role, **POSITIONS[role], holder=holder, holder_label=p.label if p else holder or "未安排",
               vendor=p.vendor if p else "other", available=ok, status=why, backups=backups,
               default=config.settings()["org"].get(role, ""), source=source,
               effort=level, efforts=p.efforts if p else [], effort_names=p.effort_names if p else {},
               effort_used=p.effort_for(level) if p else None)
    if role == "engineer":  # who runs the code: Codex itself, or the desk for another model (engineer.py)
        from .engineer import describe
        out["runner"] = describe(p)
    return out


def update(role: str, holder: str, backups: list[str]) -> dict:
    """holder "" takes the position's model away (back to config.toml's preset for it, if any)."""
    pool = registry()
    if role not in POSITIONS:
        raise ValueError("未知岗位")
    if not holder:
        _clear(role)
        return position(role)
    if holder not in pool:
        raise ValueError("未知岗位或来源")
    if any(b not in pool or pool[b].vendor != pool[holder].vendor for b in backups):
        raise ValueError("备选必须为同厂商的已配置来源")
    _save(role, holder=holder, backups=list(dict.fromkeys(backups)))
    return position(role)


def set_effort(role: str, level: str) -> dict:
    if role not in POSITIONS:
        raise ValueError("未知岗位")
    if level not in LEVELS:
        raise ValueError("思考强度只能是 " + "、".join(LEVELS))
    _save(role, effort=level)
    return position(role)


def _save(role: str, **fields) -> None:
    with _LOCK:
        saved = _saved()
        saved[role] = {**saved.get(role, {}), **fields}
        config.DATA.mkdir(exist_ok=True, parents=True)
        _write_json(config.DATA / "org.json", saved)


def _clear(role: str) -> None:
    """Forget the saved holder and backups (the effort stays): config.toml's preset applies again, if it has one."""
    with _LOCK:
        saved = _saved()
        saved[role] = {k: v for k, v in saved.get(role, {}).items() if k not in ("holder", "backups")}
        config.DATA.mkdir(exist_ok=True, parents=True)
        _write_json(config.DATA / "org.json", saved)


def preflight(run: Run) -> list[dict]:
    from .projects import get
    state = run.state()
    project = get(state["project"])
    blocked = []
    for role, (_, _, stage, *_) in ROLES.items():
        if state["stages"][stage]["status"] == "done":
            continue
        holder, backups, _ = assignment(role, project)
        if not holder:
            blocked.append({"role": role, "provider": "", "reason": NOT_SET})
            continue
        reasons = []
        for name in [holder, *backups]:
            p = registry().get(name)
            ok, why = p.available() if p else (False, "未配置此来源")
            if ok:
                break
            reasons.append(f"{name}：{why}")
        else:
            blocked.append({"role": role, "provider": holder, "reason": "；".join(reasons)})
    return blocked
