"""TradingAgents data tools as a command line, for the trading-agents skill.

Wraps the data layer of TradingAgents v0.7.1 (tradingagents.dataflows) with no
LLM involved: every command prints the same text the original agents' tools
returned. Dates are clamped to the analysis date (--date), as in the original,
so nothing after that date is served.

Run from the Research Desk folder with the desk's Python, e.g.
  .venv\\Scripts\\python.exe skill\\scripts\\ta_data.py bundle NVDA --date 2026-12-10
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

# The TradingAgents v0.7.1 data layer bundled with Research Desk (vendor/); TRADINGAGENTS_REPO points at another copy.
REPO = Path(os.environ.get("TRADINGAGENTS_REPO") or Path(__file__).resolve().parents[2] / "vendor" / "tradingagents-0.7.1")
sys.path.insert(0, str(REPO))

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import logging  # noqa: E402

logging.basicConfig(level=logging.ERROR, format="[%(levelname)s] %(name)s: %(message)s")

from tradingagents.dataflows.date_window import as_of, as_of_window  # noqa: E402
from tradingagents.dataflows.errors import NoMarketDataError, VendorUnavailableError  # noqa: E402
from tradingagents.dataflows.router import (  # noqa: E402
    no_data_available,
    route_to_vendor,
    vendor_unavailable,
)

DEFAULT_INDICATORS = [
    "close_50_sma", "close_200_sma", "close_10_ema",
    "macd", "macds", "macdh", "rsi",
    "boll", "boll_ub", "boll_lb", "atr", "vwma",
]
OUT_ROOT = Path(os.environ.get("TA_SKILL_OUT", Path.home() / ".tradingagents" / "skill_runs"))


def _days_back(d: str, n: int) -> str:
    return (datetime.strptime(d, "%Y-%m-%d") - timedelta(days=n)).strftime("%Y-%m-%d")


def _safe(fn, *args, **kwargs) -> str:
    """Call a data function; report failures as text instead of a traceback."""
    try:
        out = fn(*args, **kwargs)
        return out if isinstance(out, str) else str(out)
    except VendorUnavailableError as e:
        return vendor_unavailable(getattr(fn, "__name__", "call"), e)
    except NoMarketDataError as e:
        return no_data_available(e)
    except Exception as e:  # keep a bundle going when one source fails
        return f"DATA_UNAVAILABLE: {type(e).__name__}: {e}. Do not estimate or fabricate values."


# ---- one function per original tool -------------------------------------------------

def stock(symbol, start, end, d):
    try:
        start, end = as_of_window(start, end, d)
    except ValueError as e:
        return str(e)
    return _safe(route_to_vendor, "get_stock_data", symbol, start, end)


def indicators(symbol, names, d, lookback):
    d = as_of(d, d)
    parts = []
    for ind in names:
        parts.append(_safe(route_to_vendor, "get_indicators", symbol, ind.strip().lower(), d, lookback))
    return "\n\n".join(parts)


def snapshot(symbol, d, lookback):
    from tradingagents.dataflows.vendors.yahoo.snapshot import build_verified_market_snapshot
    return _safe(build_verified_market_snapshot, symbol, d, lookback)


def fundamentals(symbol, d):
    return _safe(route_to_vendor, "get_fundamentals", symbol, d)


def _keep_recent_rows(text: str, periods: int) -> str:
    """SEC EDGAR returns every period since ~2007; keep only the last ``periods`` dated rows."""
    import re
    lines = text.splitlines()
    dated = [i for i, ln in enumerate(lines) if re.match(r"^\d{4}-\d{2}-\d{2},", ln)]
    if len(dated) <= periods:
        return text
    drop = set(dated[:-periods])
    kept = [ln for i, ln in enumerate(lines) if i not in drop]
    kept.insert(dated[0], f"(... {len(drop)} older periods omitted; showing the latest {periods} ...)")
    return "\n".join(kept)


def statement(kind, symbol, freq, d, periods=12):
    return _keep_recent_rows(_safe(route_to_vendor, f"get_{kind}", symbol, freq, d), periods)


def insider(symbol, d):
    return _safe(route_to_vendor, "get_insider_transactions", symbol, d)


def news(symbol, start, end, d):
    try:
        start, end = as_of_window(start, end, d)
    except ValueError as e:
        return str(e)
    return _safe(route_to_vendor, "get_news", symbol, start, end)


def global_news(d, lookback, limit):
    return _safe(route_to_vendor, "get_global_news", d, lookback, limit)


def macro(indicator, d, lookback):
    return _safe(route_to_vendor, "get_macro_indicators", indicator, d, lookback)


def polymarket(topic, limit, d):
    return _safe(route_to_vendor, "get_prediction_markets", topic, limit, d)


def stocktwits(symbol, start, end):
    from tradingagents.dataflows.vendors.stocktwits import fetch_stocktwits_messages
    return _safe(fetch_stocktwits_messages, symbol, limit=30, start_date=start, end_date=end)


def reddit(symbol, start, end):
    from tradingagents.dataflows.vendors.reddit import fetch_reddit_posts, subreddits_for
    subs = subreddits_for(symbol)
    head = "Subreddits searched: " + ", ".join(f"r/{s}" for s in subs) + "\n\n"
    return head + _safe(fetch_reddit_posts, symbol, subs, start_date=start, end_date=end)


# ---- bundle: everything the four analysts need, saved to files -------------------------

def bundle(symbol, d, analysts, price_days, news_days, freq, macro_list, topics):
    out = OUT_ROOT / symbol.upper().replace("/", "_") / d
    out.mkdir(parents=True, exist_ok=True)
    week_ago = _days_back(d, news_days)
    jobs: dict[str, list[tuple[str, callable]]] = {
        "market": [
            ("stock_data", lambda: stock(symbol, _days_back(d, price_days), d, d)),
            ("indicators", lambda: indicators(symbol, DEFAULT_INDICATORS, d, 30)),
            ("verified_snapshot", lambda: snapshot(symbol, d, 30)),
        ],
        "fundamentals": [
            ("fundamentals", lambda: fundamentals(symbol, d)),
            ("balance_sheet", lambda: statement("balance_sheet", symbol, freq, d)),
            ("cashflow", lambda: statement("cashflow", symbol, freq, d)),
            ("income_statement", lambda: statement("income_statement", symbol, freq, d)),
            ("insider_transactions", lambda: insider(symbol, d)),
            # Present-day only: Yahoo keeps no history of profiles or consensus.
            *([("profile", lambda: __import__("ta_sources").profile(symbol)),
               ("estimates", lambda: __import__("ta_sources").estimates(symbol))]
              if d == date.today().isoformat() else []),
        ],
        "news": [
            ("company_news", lambda: news(symbol, week_ago, d, d)),
            ("global_news", lambda: global_news(d, None, None)),
            *[(f"macro_{m}", (lambda m=m: macro(m, d, None))) for m in macro_list],
            *[(f"polymarket_{t.replace(' ', '_')}", (lambda t=t: polymarket(t, 6, d))) for t in topics],
        ],
        "social": [
            ("news_headlines", lambda: news(symbol, _days_back(d, 7), d, d)),
            ("stocktwits", lambda: stocktwits(symbol, _days_back(d, 7), d)),
            ("reddit", lambda: reddit(symbol, _days_back(d, 7), d)),
        ],
    }
    summary = []
    for group in analysts:
        sections = []
        for name, job in jobs[group]:
            print(f"  fetching {group}/{name} ...", file=sys.stderr, flush=True)
            text = job()
            flag = "UNAVAILABLE" if text.startswith(("DATA_UNAVAILABLE", "NO_DATA_AVAILABLE")) else "ok"
            summary.append(f"{group}/{name}: {flag} ({len(text)} chars)")
            sections.append(f"## {name}\n\n{text.strip()}\n")
        path = out / f"{group}.md"
        path.write_text(f"# {group} data for {symbol} as of {d}\n\n" + "\n".join(sections), encoding="utf-8")
        summary.append(f"  -> {path}")
    return f"Bundle for {symbol} as of {d} written to {out}\n" + "\n".join(summary)


# ---- CLI ------------------------------------------------------------------------------

def main(argv=None):
    today = date.today().isoformat()
    p = argparse.ArgumentParser(description="TradingAgents data tools (no LLM).")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, help_):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--date", default=today, help="analysis date yyyy-mm-dd (default today); no data after it")
        return sp

    s = add("stock", "OHLCV price history"); s.add_argument("symbol"); s.add_argument("--start"); s.add_argument("--end")
    s = add("indicators", "technical indicators (stockstats names)"); s.add_argument("symbol")
    s.add_argument("--names", default=",".join(DEFAULT_INDICATORS)); s.add_argument("--lookback", type=int, default=30)
    s = add("snapshot", "verified OHLCV + indicator snapshot (source of truth for exact numbers)"); s.add_argument("symbol")
    s.add_argument("--lookback", type=int, default=30)
    s = add("fundamentals", "company overview / key ratios"); s.add_argument("symbol")
    for k in ("balance_sheet", "cashflow", "income_statement"):
        s = add(k.replace("_", "-"), k.replace("_", " ")); s.add_argument("symbol")
        s.add_argument("--freq", choices=["annual", "quarterly"], default="quarterly")
    s = add("insider", "insider transactions"); s.add_argument("symbol")
    s = add("news", "company news"); s.add_argument("symbol"); s.add_argument("--start"); s.add_argument("--end")
    s = add("global-news", "macro / world news"); s.add_argument("--lookback", type=int); s.add_argument("--limit", type=int)
    s = add("macro", "FRED macro series (needs FRED_API_KEY)"); s.add_argument("indicator"); s.add_argument("--lookback", type=int)
    s = add("polymarket", "prediction-market odds"); s.add_argument("topic"); s.add_argument("--limit", type=int, default=6)
    s = add("stocktwits", "StockTwits messages, past 7 days"); s.add_argument("symbol")
    s = add("reddit", "Reddit posts, past 7 days"); s.add_argument("symbol")
    # ---- v1-style data, free sources (ta_sources.py) ----
    s = add("profile", "company profile, valuation multiples, analyst targets (Yahoo, today)"); s.add_argument("symbol")
    s = add("estimates", "consensus EPS/revenue, revisions, targets, ratings, earnings surprises (Yahoo)"); s.add_argument("symbol")
    s = add("statement", "full Yahoo statement for any market"); s.add_argument("symbol")
    s.add_argument("--kind", choices=["income", "balance", "cashflow"], required=True)
    s.add_argument("--freq", choices=["annual", "quarterly"], default="annual")
    s.add_argument("--periods", type=int, default=4)
    s = add("bars", "daily bars as JSON (for ta_compute.mjs)"); s.add_argument("symbol")
    s.add_argument("--days", type=int, default=365); s.add_argument("--out", help="write JSON here instead of stdout")
    s = add("markets", "cross-asset overview: indices, yields, FX, commodities, sectors")
    s.add_argument("--groups", default="us,sectors,cn,hk,global", help="any of us,sectors,cn,hk,global")
    s = add("filings", "list periodic reports: SEC (US), CNINFO (A-share), HKEXnews (HK)"); s.add_argument("symbol")
    s.add_argument("--forms", help="SEC forms, e.g. 10-K,10-Q"); s.add_argument("--limit", type=int, default=12)
    s.add_argument("--since", help="earliest date yyyy-mm-dd (A-share/HK; default 3 years)")
    s = add("filing-text", "read a filing (HTML or PDF) by section, in parts"); s.add_argument("url")
    s.add_argument("--section", default="mdna", choices=["mdna", "risk", "business", "index"])
    s.add_argument("--part", type=int, default=1); s.add_argument("--find", help="show passages around a phrase instead")

    s = add("bundle", "fetch everything the analysts need into markdown files"); s.add_argument("symbol")
    s.add_argument("--analysts", default="market,fundamentals,news,social")
    s.add_argument("--price-days", type=int, default=365)
    s.add_argument("--news-days", type=int, default=7)
    s.add_argument("--freq", choices=["annual", "quarterly"], default="quarterly")
    s.add_argument("--macro", default="", help="comma list of FRED aliases, e.g. cpi,fed_funds_rate,10y_treasury")
    s.add_argument("--topics", default="", help="comma list of Polymarket topics, e.g. 'Fed rate cut'")

    a = p.parse_args(argv)
    d = a.date
    if a.cmd == "stock":
        r = stock(a.symbol, a.start or _days_back(d, 365), a.end or d, d)
    elif a.cmd == "indicators":
        r = indicators(a.symbol, a.names.split(","), d, a.lookback)
    elif a.cmd == "snapshot":
        r = snapshot(a.symbol, d, a.lookback)
    elif a.cmd == "fundamentals":
        r = fundamentals(a.symbol, d)
    elif a.cmd in ("balance-sheet", "cashflow", "income-statement"):
        r = statement(a.cmd.replace("-", "_"), a.symbol, a.freq, d)
    elif a.cmd == "insider":
        r = insider(a.symbol, d)
    elif a.cmd == "news":
        r = news(a.symbol, a.start or _days_back(d, 7), a.end or d, d)
    elif a.cmd == "global-news":
        r = global_news(d, a.lookback, a.limit)
    elif a.cmd == "macro":
        r = macro(a.indicator, d, a.lookback)
    elif a.cmd == "polymarket":
        r = polymarket(a.topic, a.limit, d)
    elif a.cmd == "stocktwits":
        r = stocktwits(a.symbol, _days_back(d, 7), d)
    elif a.cmd == "reddit":
        r = reddit(a.symbol, _days_back(d, 7), d)
    elif a.cmd in ("profile", "estimates", "statement", "bars", "markets", "filings", "filing-text"):
        import json as _json

        import ta_sources as src
        if a.cmd == "profile":
            r = src.profile(a.symbol)
        elif a.cmd == "estimates":
            r = src.estimates(a.symbol)
        elif a.cmd == "statement":
            r = src.statement_full(a.symbol, a.kind, a.freq, a.periods)
        elif a.cmd == "bars":
            data = src.bars(a.symbol, a.days, d)
            if a.out:
                Path(a.out).write_text(_json.dumps(data), encoding="utf-8")
                r = f"{len(data['dates'])} bars {data['dates'][0]}..{data['dates'][-1]} written to {a.out}"
            else:
                r = _json.dumps(data)
        elif a.cmd == "markets":
            r = src.markets([g.strip() for g in a.groups.split(",") if g.strip()], d)
        elif a.cmd == "filings":
            r = src.filings(a.symbol, a.forms.split(",") if a.forms else None, a.limit, a.since)
        else:
            r = src.filing_text(a.url, a.section, a.part, a.find)
    elif a.cmd == "bundle":
        split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
        r = bundle(a.symbol, d, split(a.analysts), a.price_days, a.news_days, a.freq,
                   split(a.macro), split(a.topics))
    print(r)


if __name__ == "__main__":
    main()
