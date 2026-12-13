"""Shared helpers for the trading-agents skill scripts (data, valuation, model).

Free sources only: Yahoo Finance (all markets), SEC EDGAR (US filers), CNINFO (A-shares),
HKEXnews (Hong Kong). The v1 compute functions run through ta_compute.mjs on Node.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The TradingAgents v0.7.1 data layer bundled with Research Desk (vendor/); TRADINGAGENTS_REPO points at another copy.
REPO = Path(os.environ.get("TRADINGAGENTS_REPO") or HERE.parents[1] / "vendor" / "tradingagents-0.7.1")
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
OUT_ROOT = Path(os.environ.get("TA_SKILL_OUT", Path.home() / ".tradingagents" / "skill_runs"))
NODE = os.environ.get("TA_NODE", "node")

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import logging  # noqa: E402

logging.basicConfig(level=logging.ERROR, format="[%(levelname)s] %(name)s: %(message)s")
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

import yfinance as yf  # noqa: E402


# ---- markets and symbols --------------------------------------------------------------

def market_of(symbol: str) -> str:
    s = symbol.upper()
    if s.endswith((".SS", ".SZ", ".BJ")):
        return "cn"
    if s.endswith(".HK"):
        return "hk"
    if "." not in s and "-" not in s and "=" not in s and not s.startswith("^"):
        return "us"
    return "other"


def benchmark_for(symbol: str) -> str:
    # A shares: the CSI 300 ETF, since Yahoo keeps no daily history for the 000300.SS index.
    return {"cn": "510300.SS", "hk": "^HSI", "us": "SPY"}.get(market_of(symbol), "SPY")


def run_dir(symbol: str, d: str | None = None) -> Path:
    p = OUT_ROOT / symbol.upper().replace("/", "_").replace("^", "") / (d or date.today().isoformat())
    p.mkdir(parents=True, exist_ok=True)
    return p


# ---- numbers --------------------------------------------------------------------------

def num(x):
    """A finite float, or None."""
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def fmt(x, digits=2):
    if x is None:
        return "n/a"
    if abs(x) >= 1e9:
        return f"{x / 1e9:,.{digits}f}B"
    if abs(x) >= 1e6:
        return f"{x / 1e6:,.{digits}f}M"
    return f"{x:,.{digits}f}"


# ---- Yahoo ----------------------------------------------------------------------------

_INFO: dict[str, dict] = {}
_FX: dict[str, float | None] = {}

# When a company reports in one currency and trades in another (HK-listed Chinese companies, ADRs), Yahoo's
# enterpriseValue, enterpriseToRevenue, enterpriseToEbitda and priceToSalesTrailing12Months mix the two: market cap
# in the trading currency plus debt less cash, or over revenue or EBITDA, in the reporting currency. Checked
# 2026-12-13: Yahoo gave PDD an enterprise value of -322bn (USD market cap less CNY cash) where it is about +63bn USD,
# and HSBC an EV/Revenue of 26.3 instead of 3.4. Price, market cap, per-share values (EPS, book value) and the P/E and
# P/B ratios are in the trading currency; statement totals (revenue, EBITDA, cash flows, debt, cash) and the analysts'
# EPS and revenue estimates are in the reporting currency.
MIXED = ("enterpriseValue", "enterpriseToRevenue", "enterpriseToEbitda", "priceToSalesTrailing12Months")


def one_currency(i: dict) -> dict:
    """Yahoo's profile with the mixed-currency fields recomputed in the trading currency (or left out without a rate)."""
    cur, fin = i.get("currency"), i.get("financialCurrency")
    if not cur or not fin or cur.upper() == fin.upper():
        return i
    i = dict(i)
    r = fx_rate(fin, cur)
    if r is None:
        for k in MIXED:
            i.pop(k, None)
        i["_currency_note"] = (f"no {fin}->{cur} exchange rate: enterprise value, EV/Revenue, EV/EBITDA and price to "
                               f"sales are left out, since Yahoo's own mix {cur} market values with {fin} statement totals")
        return i
    mc, rev, ebitda = num(i.get("marketCap")), num(i.get("totalRevenue")), num(i.get("ebitda"))
    debt, cash = num(i.get("totalDebt")), num(i.get("totalCash"))
    ev = mc + ((debt or 0.0) - (cash or 0.0)) * r if mc and (debt is not None or cash is not None) else None
    i.update({
        "enterpriseValue": ev,
        "enterpriseToRevenue": ev / (rev * r) if ev is not None and rev else None,
        "enterpriseToEbitda": ev / (ebitda * r) if ev is not None and ebitda and ebitda > 0 else None,
        "priceToSalesTrailing12Months": mc / (rev * r) if mc and rev else None,
        "_fx": r,
        "_currency_note": (f"enterprise value, EV/Revenue, EV/EBITDA and price to sales recomputed in {cur} at "
                           f"{r:.4f} {cur}/{fin}: Yahoo's own mix {cur} market values with {fin} statement totals"),
    })
    return i


def info(symbol: str) -> dict:
    if symbol not in _INFO:
        try:
            _INFO[symbol] = one_currency(yf.Ticker(symbol).info or {})
        except Exception as e:  # Yahoo throttles or the symbol is unknown
            _INFO[symbol] = {"_error": f"{type(e).__name__}: {e}"}
    return _INFO[symbol]


def fx_rate(src: str | None, dst: str | None) -> float | None:
    """Units of dst per one unit of src, from Yahoo's latest close; 1 when the currencies match."""
    if not src or not dst or src.upper() == dst.upper():
        return 1.0
    pair = f"{src.upper()}{dst.upper()}=X"
    if pair not in _FX:
        try:
            h = yf.Ticker(pair).history(period="5d", auto_adjust=False)
            _FX[pair] = num(h["Close"].dropna().iloc[-1]) if not h.empty else None
        except Exception:
            _FX[pair] = None
    return _FX[pair]


def price_series(symbol: str, days: int = 365, end: str | None = None, label: str | None = None) -> dict:
    """Daily adjusted closes (plus highs/lows) as the v1 compute functions take them."""
    end_dt = datetime.strptime(end, "%Y-%m-%d") if end else datetime.now()
    start = (end_dt - timedelta(days=days + 7)).strftime("%Y-%m-%d")
    stop = (end_dt + timedelta(days=1)).strftime("%Y-%m-%d")
    h = yf.Ticker(symbol).history(start=start, end=stop, auto_adjust=True)
    if h is None or h.empty:
        raise RuntimeError(f"no price history for {symbol}")
    h = h.dropna(subset=["Close"])
    dates = [ix.strftime("%Y-%m-%d") for ix in h.index]
    crypto = symbol.upper().endswith(("-USD", "-USDT", "-EUR"))
    clean = lambda col: [None if v is None or not math.isfinite(float(v)) else round(float(v), 6) for v in h[col]]  # noqa: E731
    return {
        "label": label or symbol,
        "dates": dates,
        "values": clean("Close"),
        "highs": clean("High"),
        "lows": clean("Low"),
        "volumes": [int(v) if v == v else None for v in h["Volume"]],
        "perYear": 365 if crypto else 252,
    }


def series_only(s: dict) -> dict:
    return {k: s[k] for k in ("label", "dates", "values", "perYear")}


def risk_free_pct(currency: str | None) -> tuple[float | None, str]:
    """A risk-free rate for the currency, with where it came from. Yahoo has US yields only."""
    if (currency or "USD").upper() in ("USD", "HKD"):  # HKD is pegged to USD
        try:
            h = yf.Ticker("^TNX").history(period="10d")
            v = num(h["Close"].dropna().iloc[-1])
            if v is not None:
                return round(v, 3), f"US 10-year Treasury yield (^TNX, {h.index[-1]:%Y-%m-%d})"
        except Exception:
            pass
        return None, "US 10-year yield unavailable from Yahoo; give --rf"
    return None, f"no free {currency} government yield source; give --rf (the 10-year government bond yield, in percent)"


# ---- v1 compute bridge ----------------------------------------------------------------

def compute(command: str, payload: dict) -> dict:
    """Run one v1 compute function (dist/compute) through ta_compute.mjs."""
    proc = subprocess.run(
        [NODE, str(HERE / "ta_compute.mjs"), command, "-"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if not proc.stdout.strip():
        raise RuntimeError(f"ta_compute {command} failed: {proc.stderr.strip()[:800]}")
    return json.loads(proc.stdout)


# ---- statements from Yahoo (every market) ---------------------------------------------

STATEMENT_ATTR = {
    ("income", "annual"): "income_stmt",
    ("income", "quarterly"): "quarterly_income_stmt",
    ("balance", "annual"): "balance_sheet",
    ("balance", "quarterly"): "quarterly_balance_sheet",
    ("cashflow", "annual"): "cashflow",
    ("cashflow", "quarterly"): "quarterly_cashflow",
}


def yahoo_statement(symbol: str, kind: str, freq: str = "annual"):
    """A Yahoo statement as a DataFrame: line items as rows, period ends as columns, newest first."""
    df = getattr(yf.Ticker(symbol), STATEMENT_ATTR[(kind, freq)])
    if df is None or df.empty:
        return None
    df = df.loc[:, sorted(df.columns, reverse=True)]
    return df


def line(df, *names, col=0):
    """The first of the named lines with a value in column ``col`` (0 = newest)."""
    if df is None:
        return None
    for n in names:
        if n in df.index and col < df.shape[1]:
            v = num(df.loc[n].iloc[col])
            if v is not None:
                return v
    return None


def ttm(symbol: str, kind: str, *names):
    """Sum of the last four quarters of a flow line (income or cash flow), or None."""
    q = yahoo_statement(symbol, kind, "quarterly")
    if q is None or q.shape[1] < 4:
        return None
    vals = [line(q, *names, col=i) for i in range(4)]
    return sum(vals) if all(v is not None for v in vals) else None
