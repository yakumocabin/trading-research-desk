"""Peer metrics from Yahoo (run with the TradingAgents venv): price, P/E, P/B, ROE, dividend yield, market cap.

Price, market cap and the per-share values are in each company's trading currency (the Currency column), so P/E and
P/B compare across currencies; prices and market caps do not.

usage: python peer_metrics.py SYMBOL[,SYMBOL...] OUT.json
"""
import json
import sys
from datetime import date

import yfinance as yf

FIELDS = {"price": ("currentPrice", "regularMarketPrice"), "pe_ttm": ("trailingPE",), "pe_fwd": ("forwardPE",),
          "pb": ("priceToBook",), "roe": ("returnOnEquity",), "div_yield": ("dividendYield",),
          "market_cap": ("marketCap",), "bvps": ("bookValue",), "eps_ttm": ("trailingEps",),
          "beta": ("beta",), "currency": ("currency",), "name": ("longName", "shortName"), "sector": ("sector",),
          "industry": ("industry",)}


def one(sym: str) -> dict:
    try:
        i = yf.Ticker(sym).info or {}
    except Exception as e:  # noqa: BLE001
        return {"symbol": sym, "error": f"{type(e).__name__}: {e}"}
    row = {"symbol": sym}
    for k, keys in FIELDS.items():
        row[k] = next((i.get(x) for x in keys if i.get(x) is not None), None)
    # Yahoo gives dividendYield in percent for some markets and as a fraction for others
    dy = row.get("div_yield")
    if isinstance(dy, (int, float)) and dy > 0.3:
        row["div_yield"] = dy / 100
    return row


def main():
    syms = [s.strip() for s in sys.argv[1].split(",") if s.strip()]
    rows = [one(s) for s in syms]
    out = {"as_of": date.today().isoformat(), "source": "Yahoo Finance (yfinance Ticker.info)", "rows": rows}
    with open(sys.argv[2], "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    lines = [f"# Peer metrics (Yahoo Finance, {out['as_of']})", "",
             "| Symbol | Name | Currency | Price | P/E TTM | P/E fwd | P/B | ROE | Div. yield | Market cap |",
             "|---|---|---|---:|---:|---:|---:|---:|---:|---:|"]

    def f(v, pct=False, d=2):
        if not isinstance(v, (int, float)):
            return "n/a"
        return f"{v * 100:.2f}%" if pct else f"{v:,.{d}f}"
    for r in rows:
        if "error" in r:
            lines.append(f"| {r['symbol']} | {r['error']} | | | | | | | | |")
            continue
        lines.append(f"| {r['symbol']} | {r.get('name') or ''} | {r.get('currency') or ''} | {f(r['price'])} | "
                     f"{f(r['pe_ttm'])} | {f(r['pe_fwd'])} | "
                     f"{f(r['pb'])} | {f(r['roe'], True)} | {f(r['div_yield'], True)} | {f(r['market_cap'], d=0)} |")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
