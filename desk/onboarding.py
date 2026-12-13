"""The 开始使用 page: what a new desk still needs. The programs it runs on this computer, the desk's own logins, which
positions have a model, and a check that data and compute work (Yahoo Finance through skill/scripts, then the bundled
TradingAgents compute code on Node)."""
from __future__ import annotations

import shutil
import sys

from . import agents, ground, org
from .config import settings
from .privacy import diagnostic
from .providers import registry

# How to get each program on Windows. scripts/install.ps1 and README say the same.
INSTALL = {
    "node": "winget install OpenJS.NodeJS.LTS",
    "claude_cli": "npm install -g @anthropic-ai/claude-code（装了 Claude 桌面版就不用再装，它自带 Claude Code）",
    "codex": "npm install -g @openai/codex",
    "antigravity": "到 Google Antigravity 的官网下载安装，装好后的命令是 agy",
}
WHAT = {
    "claude_cli": "用你的 Claude 订阅（Pro 或 Max）。",
    "codex": "用你的 ChatGPT 订阅（Plus 或 Pro）。执行端的沙盒也靠它：不管执行端由谁担任，都要装 Codex。",
    "antigravity": "用你的 Google 账户和 Google AI 订阅，可以不装。",
}


def node_path() -> str | None:
    return shutil.which("node")


def state() -> dict:
    """GET /api/setup."""
    clis = []
    for kind in agents.KINDS:
        p = next((x for x in registry().values() if x.kind == kind), None)
        if p is None:
            continue
        login = p.login_info() or {}
        clis.append(dict(kind=kind, name=agents.CLI[kind], account=agents.ACCOUNT[kind], what=WHAT[kind],
                         install=INSTALL[kind], found=bool(login.get("found")), signed_in=bool(login.get("signed_in"))))
    positions = [org.position(r) for r in org.POSITIONS]
    unset = [p["id"] for p in positions if not p["holder"]]
    down = [p["id"] for p in positions if p["holder"] and not p["available"]]
    node = bool(node_path())
    browser = settings()["paths"]["edge"]
    return dict(python=dict(ok=True, version=sys.version.split()[0]),
                node=dict(ok=node, install=INSTALL["node"]),
                browser=dict(ok=bool(browser), path=browser),
                clis=clis,
                positions=dict(total=len(positions), set=len(positions) - len(unset), unset=unset, unavailable=down),
                ready=node and not unset and not down)


def check() -> dict:
    """POST /api/setup/check: three months of SPY from Yahoo Finance, then its returns and risk computed by the
    bundled TradingAgents code on Node, as the data stage does it. A few seconds; no model call."""
    code, out = ground.ta(["ta_value.py", "risk", "SPY", "--days", "90"], timeout=120)
    if code == 0 and out.strip():
        return dict(ok=True, detail="取到了 Yahoo Finance 的行情，估值和风险计算也正常。")
    hint = "（没有找到 Node.js）" if not node_path() else ""
    return dict(ok=False, detail=f"取数或计算没有成功{hint}：" + diagnostic(out, 600))
