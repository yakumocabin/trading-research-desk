"""Ground: run the trading-agents skill's data and valuation scripts, register each output as a source.

Every file a role may cite becomes a source S# (sources.json). The scripts (skill/scripts, with the TradingAgents code
in vendor/) run with [paths] ta_python, by default the desk's own Python, exactly as the skill runs them.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date
from pathlib import Path

from . import procs
from .store import _write_json
from .config import path, skill_scripts

TOOLS = Path(__file__).resolve().parent / "tools"


def market_of(symbol: str) -> str:
    s = symbol.upper()
    if s.endswith((".SS", ".SZ", ".BJ")):
        return "A"
    if s.endswith(".HK"):
        return "HK"
    return "US"


BENCH = {"A": "510300.SS", "HK": "^HSI", "US": "SPY"}
BENCH_ZH = {"510300.SS": "沪深 300 ETF", "^HSI": "恒生指数", "SPY": "标普 500 ETF"}
MARKET_ZH = {"A": "A 股", "HK": "港股", "US": "美股"}
MARKET_GROUPS = {"A": "cn,hk,global", "HK": "hk,cn,global", "US": "us,sectors,global"}
CURRENCY = {"A": "CNY", "HK": "HKD", "US": "USD"}


def _env():
    return procs.child_env(PYTHONIOENCODING="utf-8", PYTHONUTF8="1")  # the data scripts need no model key


def run_py(python: str, args: list[str], timeout: int = 600, cwd: Path | None = None) -> tuple[int, str]:
    try:
        r = procs.run([python, *args], timeout=timeout, cwd=str(cwd or skill_scripts()),
                           env=_env())
    except subprocess.TimeoutExpired:
        return 124, f"TIMEOUT after {timeout}s"
    out = (r.stdout or b"").decode("utf-8", "replace")
    err = (r.stderr or b"").decode("utf-8", "replace")
    return r.returncode, out if r.returncode == 0 else (out + "\n" + err[-3000:])


def ta(args: list[str], timeout: int = 600) -> tuple[int, str]:
    script = args[0]
    return run_py(str(path("ta_python")), [str(skill_scripts() / script), *args[1:]], timeout)


def desk_py(args: list[str], timeout: int = 300) -> tuple[int, str]:
    return run_py(str(path("ta_python")), args, timeout, cwd=TOOLS)


class Ground:
    """Holds the run and writes ground/<name>.md files, each registered as a source."""

    def __init__(self, run):
        self.run = run
        s = run.state()["spec"]
        self.spec = s
        self.symbol = s["symbol"]
        self.date = s.get("date") or date.today().isoformat()
        self.market = market_of(self.symbol)
        self.gdir = run.dir / "ground"
        self.gdir.mkdir(exist_ok=True)

    def save(self, name: str, text: str, title: str, origin: str, kind: str = "数据") -> str:
        # A re-run with other output (Build fetches the peers again for the valuation's own peer set) gets its own
        # file and source: overwriting would change what the earlier [S#] citations point at.
        f, n = self.gdir / f"{name}.md", 1
        while f.exists() and f.read_text(encoding="utf-8", errors="replace") != text:
            n += 1
            f = self.gdir / f"{name}-{n}.md"
        f.write_text(text, encoding="utf-8")
        return self.run.add_source(title, origin, self.date, file=f"ground/{f.name}", kind=kind)

    def step(self, label: str, fn):
        self.run.event("ground", "tool", f"运行：{label}")
        token = procs.current_owner.set(self.run.id)
        try:
            if self.run.state().get("cancel"):
                raise procs.Stopped("已被你停止")
            return fn()
        except procs.Stopped:
            raise
        except Exception as e:  # noqa: BLE001
            self.run.warn(f"{label} 失败：{type(e).__name__}: {e}")
            return None
        finally:
            procs.current_owner.reset(token)

    # ---- data ----
    def bundle(self):
        args = ["ta_data.py", "bundle", self.symbol]
        if self.date != date.today().isoformat():
            args += ["--date", self.date]
        code, out = ta(args, timeout=900)
        src_dir = Path.home() / ".tradingagents" / "skill_runs" / self.symbol.upper().replace("/", "_") / self.date
        titles = {"market": ("行情、技术指标与核验快照", "Yahoo Finance 日线（前复权）+ stockstats 指标，ta_data.py bundle"),
                  "fundamentals": ("基本面、三表、公司概况与一致预期", "Yahoo Finance，ta_data.py bundle"),
                  "news": ("公司与宏观新闻", "Yahoo Finance 新闻，ta_data.py bundle"),
                  "social": ("社交情绪（StockTwits / Reddit / 新闻标题）", "ta_data.py bundle")}
        ids = {}
        for g, (title, origin) in titles.items():
            f = src_dir / f"{g}.md"
            if f.exists():
                shutil.copyfile(f, self.gdir / f"{g}.md")
                ids[g] = self.run.add_source(title, origin, self.date, file=f"ground/{g}.md")
        if not ids:
            self.run.warn(f"数据包没有生成文件（exit {code}）：{out[-400:]}")
        return ids

    def simple(self, name: str, args: list[str], title: str, origin: str, kind: str = "数据", timeout=600):
        code, out = ta(args, timeout)
        if code != 0 or not out.strip():
            self.run.warn(f"{title}：没有取到（{out.strip()[-200:] or f'exit {code}'}）")
            return None
        return self.save(name, out, title, origin, kind)

    def statements(self):
        ids = []
        for kind, zh in (("income", "利润表"), ("balance", "资产负债表"), ("cashflow", "现金流量表")):
            sid = self.simple(f"statement_{kind}", ["ta_data.py", "statement", self.symbol, "--kind", kind,
                                                    "--freq", "annual", "--periods", "4"],
                              f"{zh}（年度，近 4 期）", "Yahoo Finance，ta_data.py statement")
            if sid:
                ids.append(sid)
        return ids

    def markets(self):
        return self.simple("markets", ["ta_data.py", "markets", "--groups", MARKET_GROUPS[self.market]],
                           "跨市场概览：指数、利率、汇率、商品", "Yahoo Finance，ta_data.py markets")

    def filings(self):
        return self.simple("filings", ["ta_data.py", "filings", self.symbol],
                           "定期报告清单", {"A": "CNINFO 巨潮资讯", "HK": "HKEXnews", "US": "SEC EDGAR"}[self.market]
                           + "，ta_data.py filings")

    def risk(self):
        return self.simple("risk", ["ta_value.py", "risk", self.symbol, "--bench", BENCH[self.market]],
                           f"收益与风险（对 {BENCH_ZH[BENCH[self.market]]}）", "TradingAgents v1 计算代码，ta_value.py risk",
                           kind="计算")

    def indicators(self):
        return self.simple("indicators", ["ta_value.py", "indicators", self.symbol],
                           "技术指标（RSI、MACD、均线、布林、ATR、ADX、KDJ）", "TradingAgents v1 计算代码，ta_value.py indicators",
                           kind="计算")

    def prices(self):
        out = self.gdir / "prices.json"
        code, msg = run_py(str(path("ta_python")), [str(TOOLS / "price_series.py"), str(skill_scripts()), self.symbol,
                                                     BENCH[self.market], self.date, str(out)], timeout=300, cwd=TOOLS)
        if code != 0:
            self.run.warn(f"价格序列没有取到：{msg[-200:]}")
            return None
        return out

    def rf_args(self) -> list[str]:
        rf = self.run.state()["spec"].get("rf")       # fresh: the web researcher may have filled it in
        return ["--rf", str(rf)] if rf not in (None, "") else []

    def inputs(self):
        if self.market != "US" and not self.rf_args():
            self.run.warn(f"{CURRENCY[self.market]} 没有无风险利率，DCF 输入跳过（在规格卡填 rf，或让网络检索补上）")
            return None
        return self.simple("valuation_inputs", ["ta_value.py", "inputs", self.symbol, *self.rf_args()],
                           "DCF 输入与 WACC", "Yahoo Finance + TradingAgents v1 wacc，ta_value.py inputs", kind="计算")

    # ---- valuation tools on the Equity specialist's setup ----
    def peers(self, peers: list[str]):
        if not peers:
            return None, None
        out = self.gdir / "peers.json"
        code, msg = run_py(str(path("ta_python")), [str(TOOLS / "peer_metrics.py"), ",".join([self.symbol, *peers]), str(out)],
                           timeout=600, cwd=TOOLS)
        if code != 0:
            self.run.warn(f"同业指标没有取到：{msg[-200:]}")
            return None, None
        sid = self.save("peers", msg, f"同业指标（{len(peers)} 家）", "Yahoo Finance，peer_metrics.py")
        return sid, out

    def comps(self, peers: list[str]):
        if not peers:
            return None
        return self.simple("valuation_comps", ["ta_value.py", "comps", self.symbol, "--peers", ",".join(peers)],
                           "可比公司估值", "Yahoo Finance，ta_value.py comps", kind="计算")

    def dcf(self, setup: dict):
        d = setup.get("dcf") or {}
        stages = ",".join(f"{int(s['years'])}:{float(s['growth_pct'])}" for s in d.get("stages", [])) or "5:8,5:4"
        args = ["ta_value.py", "dcf", self.symbol, "--stages", stages, "--tg", str(d.get("tg", 2.5)), *self.rf_args()]
        if d.get("discount_pct"):
            args += ["--discount", str(d["discount_pct"])]
        return self.simple("valuation_dcf", args, "DCF 估值与敏感性", "TradingAgents v1 dcf，ta_value.py dcf", kind="计算")

    def reverse(self, setup: dict):
        d = setup.get("dcf") or {}
        args = ["ta_value.py", "reverse", self.symbol, "--tg", str(d.get("tg", 2.5)), *self.rf_args()]
        if d.get("discount_pct"):
            args += ["--discount", str(d["discount_pct"])]
        return self.simple("valuation_reverse", args, "反向 DCF：现价隐含的增长", "TradingAgents v1 dcf，ta_value.py reverse",
                           kind="计算")

    def scenarios(self, setup: dict):
        cases = setup.get("scenarios") or []
        if not cases:
            return None
        f = self.gdir / "scenario_cases.json"
        _write_json(f, [{k: v for k, v in c.items() if k != "story"} for c in cases])
        return self.simple("valuation_scenarios", ["ta_value.py", "scenarios", self.symbol, "--cases", str(f), *self.rf_args()],
                           "情景估值（熊 / 基准 / 牛）", "TradingAgents v1 scenarios，ta_value.py scenarios", kind="计算")

    def residual_income(self, setup: dict, peers_json: Path | None):
        ri = dict(setup.get("ri") or {})
        if not ri:
            return None, None
        ri["symbol"] = self.symbol
        # data inputs the tool can read itself: price from the verified closes, book value from Yahoo
        me = {}
        if peers_json and Path(peers_json).exists():
            me = next((r for r in json.loads(Path(peers_json).read_text(encoding="utf-8")).get("rows", [])
                       if r.get("symbol") == self.symbol), {})
        if ri.get("price") is None:
            pj = self.gdir / "prices.json"
            closes = json.loads(pj.read_text(encoding="utf-8")).get(self.symbol, {}).get("close") if pj.exists() else None
            ri["price"] = round(closes[-1], 2) if closes else me.get("price")
        if ri.get("b0") is None and me.get("bvps"):
            ri["b0"], ri["b0_note"] = me["bvps"], "Yahoo bookValue (peer_metrics)"
        missing = [k for k in ("price", "b0") if ri.get(k) is None]
        if missing:
            self.run.warn(f"剩余收益模型缺少 {missing}，没有运行")
            return None, None
        spec = self.gdir / "ri_spec.json"
        _write_json(spec, ri)
        prefix = self.gdir / "valuation_ri"
        args = ["ri_model.py", str(spec)] + ([str(peers_json)] if peers_json else []) + [str(prefix)]
        code, out = desk_py(args)
        if code != 0:
            self.run.warn(f"剩余收益模型失败：{out[-300:]}")
            return None, None
        sid = self.run.add_source("剩余收益模型：情景、敏感性与同业回归", "ri_model.py（由 600036 报告的银行估值脚本通用化）",
                                  self.date, file="ground/valuation_ri.md", kind="计算")
        return sid, json.loads((self.gdir / "valuation_ri.json").read_text(encoding="utf-8"))
