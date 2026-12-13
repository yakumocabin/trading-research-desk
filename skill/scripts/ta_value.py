"""Valuation and quant tools for the trading-agents skill: no model, no key.

The arithmetic of dcf, wacc, beta, risk, portfolio, optimize and indicators is TradingAgents v1's own
(dist/compute, run by ta_compute.mjs on Node). v1's comps math lives in its Tauric-bound tool layer, so
comps is ported here with the same rules; scenarios, reverse DCF and the input gathering are new.
Data: Yahoo Finance (all markets). Values are present-day.

  python ta_value.py inputs  SYMBOL [--rf 4.2] [--erp 5]
  python ta_value.py dcf     SYMBOL --stages 5:10,5:5 --tg 2.5 [--discount 9 | --rf --erp --beta] [--base-fcf X]
                                    [--flows a,b,c] [--net-debt X] [--shares X] [--mid-year]
  python ta_value.py reverse SYMBOL [--years 10] [--tg 2.5] [--discount 9]   growth the price implies
  python ta_value.py comps   SYMBOL --peers A,B,C[,...]
  python ta_value.py scenarios SYMBOL --cases cases.json
  python ta_value.py risk    SYMBOL [--bench SPY] [--days 365]
  python ta_value.py compare A,B,C [--bench SPY] [--days 365]
  python ta_value.py portfolio A:0.4,B:0.6 [--bench SPY] [--optimize min_variance|max_sharpe|risk_parity] [--max-weight 0.4]
  python ta_value.py indicators SYMBOL [--names rsi,macd,sma:50:200,bollinger,atr,adx,stochastic] [--days 420]
"""

from __future__ import annotations

import argparse
import json
from datetime import date

from ta_common import (
    benchmark_for,
    compute,
    fmt,
    fx_rate,
    info,
    line,
    num,
    price_series,
    risk_free_pct,
    run_dir,
    series_only,
    ttm,
    yahoo_statement,
)

# ---- inputs ----------------------------------------------------------------------------------


def gather(symbol: str, rf: float | None = None, erp: float = 5.0, beta: float | None = None) -> dict:
    """Everything a DCF needs, in the trading currency, each with where it came from."""
    i = info(symbol)
    if not i or i.get("_error"):
        raise SystemExit(f"DATA_UNAVAILABLE: no Yahoo profile for {symbol}")
    cur, fin = i.get("currency"), i.get("financialCurrency") or i.get("currency")
    fx = fx_rate(fin, cur)
    if fx is None:
        raise SystemExit(f"DATA_UNAVAILABLE: no {fin}->{cur} rate to convert the statements")
    src: dict[str, str] = {}
    notes: list[str] = []
    price = num(i.get("currentPrice")) or num(i.get("regularMarketPrice"))
    shares = num(i.get("impliedSharesOutstanding")) or num(i.get("sharesOutstanding"))
    src["shares"] = "Yahoo implied shares (all classes)" if i.get("impliedSharesOutstanding") else "Yahoo shares outstanding"
    mcap = num(i.get("marketCap")) or (price * shares if price and shares else None)

    bq = yahoo_statement(symbol, "balance", "quarterly")
    ba = yahoo_statement(symbol, "balance", "annual")
    bal = bq if bq is not None else ba
    debt = line(bal, "Total Debt")
    cash = line(bal, "Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents")
    when = bal.columns[0].strftime("%Y-%m-%d") if bal is not None else "n/a"
    src["net debt"] = f"balance sheet {when} (total debt incl. leases less cash and short-term investments), {fin}"
    if debt is None:
        debt = 0.0
        notes.append("no total debt line: debt taken as 0")
    if cash is None:
        cash = 0.0
        notes.append("no cash line: cash taken as 0")

    cfa = yahoo_statement(symbol, "cashflow", "annual")
    inc = yahoo_statement(symbol, "income", "annual")
    hist = []
    if cfa is not None:
        for c in range(min(4, cfa.shape[1])):
            ocf = line(cfa, "Operating Cash Flow", col=c)
            capex = line(cfa, "Capital Expenditure", col=c)
            rev = line(inc, "Total Revenue", "Operating Revenue", col=c) if inc is not None and c < inc.shape[1] else None
            hist.append({
                "period": cfa.columns[c].strftime("%Y-%m-%d"),
                "revenue": rev,
                "operating_cash_flow": ocf,
                "capex": capex,
                "fcf": ocf + capex if ocf is not None and capex is not None else None,
            })
    ttm_ocf = ttm(symbol, "cashflow", "Operating Cash Flow")
    ttm_capex = ttm(symbol, "cashflow", "Capital Expenditure")
    if ttm_ocf is not None and ttm_capex is not None:
        base = ttm_ocf + ttm_capex
        src["base FCF"] = f"trailing four quarters: operating cash flow less capex, {fin}"
    elif hist and hist[0]["fcf"] is not None:
        base = hist[0]["fcf"]
        src["base FCF"] = f"last fiscal year ({hist[0]['period']}): operating cash flow less capex, {fin}"
    else:
        base = None
        notes.append("no free cash flow: give --base-fcf or --flows")

    revs = [h["revenue"] for h in hist if h["revenue"]]
    growth = [round((revs[k] / revs[k + 1] - 1) * 100, 1) for k in range(len(revs) - 1)]

    interest = line(inc, "Interest Expense", "Interest Expense Non Operating")
    tax = line(inc, "Tax Rate For Calcs")
    tax_pct = round(tax * 100, 1) if tax is not None and 0 <= tax < 0.6 else 25.0
    src["tax rate"] = "Yahoo effective rate (last fiscal year)" if tax is not None else "assumed 25%"

    if rf is None:
        rf, src["risk-free"] = risk_free_pct(cur)
    else:
        src["risk-free"] = "given (--rf)"
    bench = benchmark_for(symbol)
    rel = None
    if beta is None:
        try:
            rel = compute("beta", {"asset": series_only(price_series(symbol, 730)),
                                   "benchmark": series_only(price_series(bench, 730))})
            if "error" in rel:
                notes.append(f"beta not computed: {rel['error']}")
            else:
                raw, r2 = rel["beta"], rel["r_squared"]
                if r2 < 0.05 or raw < 0.2:
                    beta = 1.0
                    src["beta"] = (f"1.0 (market) — the regression vs {bench} is not usable: raw beta {raw}, "
                                   f"R² {r2}; give --beta to override")
                else:
                    beta = round(0.67 * raw + 0.33, 3)
                    src["beta"] = (f"Blume-adjusted {beta} from raw {raw} (v1 beta vs {bench}, 2 years daily, "
                                   f"s.e. {rel['beta_se']}, R² {r2})")
        except Exception as e:
            notes.append(f"beta not computed ({e})")
    else:
        src["beta"] = "given (--beta)"

    cost_debt = None
    if interest and debt and debt > 0 and (not mcap or debt * fx >= 0.01 * mcap):
        cd = abs(interest) / debt * 100
        if 0.5 <= cd <= 15:
            cost_debt = round(cd, 2)
            src["cost of debt"] = "interest expense / total debt"
    if cost_debt is None and rf is not None:
        cost_debt = round(rf + 1.5, 2)
        src["cost of debt"] = "risk-free + 1.5% spread (assumed)"

    wacc = None
    if rf is not None and beta is not None and mcap:
        wacc = compute("wacc", {
            "risk_free_pct": rf, "beta": beta, "equity_risk_premium_pct": erp, "cost_of_debt_pct": cost_debt,
            "tax_rate_pct": tax_pct, "equity_value": mcap, "debt_value": debt * fx,
        })
        src["ERP"] = f"{erp}% (assumption; 4-6% is the usual range)"
    else:
        notes.append("WACC not computed: give --rf (and --beta if needed) or --discount")
    if fin != cur:
        notes.append(f"statements in {fin}, price in {cur}: cash flows and net debt converted at {fx:.4f} {cur}/{fin}")
    return {
        "symbol": symbol, "name": i.get("longName"), "currency": cur, "reporting_currency": fin, "fx": fx,
        "price": price, "shares": shares, "market_cap": mcap,
        "debt": debt * fx, "cash": cash * fx, "net_debt": (debt - cash) * fx,
        "base_fcf": base * fx if base is not None else None,
        "history": [{k: (v * fx if isinstance(v, float) and k != "period" else v) for k, v in h.items()} for h in hist],
        "revenue_growth_pct": growth, "tax_rate_pct": tax_pct, "risk_free_pct": rf, "beta": beta,
        "erp_pct": erp, "cost_of_debt_pct": cost_debt, "wacc": wacc if wacc and "error" not in wacc else None,
        "sources": src, "notes": notes, "as_of": date.today().isoformat(),
    }


def show_inputs(g: dict) -> str:
    c = g["currency"]
    rows = [
        ("Price", g["price"]), ("Shares", g["shares"]), ("Market cap", g["market_cap"]),
        ("Total debt", g["debt"]), ("Cash & ST investments", g["cash"]), ("Net debt", g["net_debt"]),
        ("Base FCF", g["base_fcf"]),
    ]
    out = [f"# DCF inputs: {g['symbol']} {g['name'] or ''} ({c}, as of {g['as_of']})", "",
           "| Input | Value |", "|---|---:|"]
    out += [f"| {k} | {fmt(v)} |" for k, v in rows]
    out += [f"| Risk-free | {g['risk_free_pct']}% |", f"| Beta | {g['beta']} |", f"| ERP | {g['erp_pct']}% |",
            f"| Cost of debt (pre-tax) | {g['cost_of_debt_pct']}% |", f"| Tax rate | {g['tax_rate_pct']}% |"]
    if g["wacc"]:
        w = g["wacc"]
        out.append(f"| **WACC** | **{w['wacc_pct']:.2f}%** (Ke {w['cost_of_equity_pct']}%, Kd after tax "
                   f"{w['after_tax_cost_of_debt_pct']}%, E/V {w['equity_weight']}) |")
    out += ["", "History (trading currency):", "", "| Fiscal year end | Revenue | Operating CF | Capex | FCF |",
            "|---|---:|---:|---:|---:|"]
    out += [f"| {h['period']} | {fmt(h['revenue'])} | {fmt(h['operating_cash_flow'])} | {fmt(h['capex'])} | {fmt(h['fcf'])} |"
            for h in g["history"]]
    out += ["", f"Revenue growth by year (newest first): {g['revenue_growth_pct']}", "", "Sources:"]
    out += [f"- {k}: {v}" for k, v in g["sources"].items()]
    out += [f"- note: {n}" for n in g["notes"]]
    return "\n".join(out)


# ---- dcf --------------------------------------------------------------------------------------

def parse_stages(s: str) -> list[dict]:
    out = []
    for part in s.split(","):
        years, g = part.split(":")
        out.append({"years": int(years), "growth_pct": float(g)})
    return out


def discount_of(g: dict, given: float | None) -> float:
    if given is not None:
        return given
    if g["wacc"]:
        return round(g["wacc"]["wacc_pct"], 2)
    raise SystemExit("no discount rate: give --discount, or --rf so WACC can be computed")


def dcf_payload(g: dict, a) -> dict:
    p = {
        "terminal_growth_pct": a.tg,
        "discount_pct": discount_of(g, a.discount),
        "net_debt": a.net_debt if a.net_debt is not None else g["net_debt"],
        "shares": a.shares or g["shares"],
        "market_cap": g["market_cap"],
        "mid_year": bool(a.mid_year),
    }
    if a.flows:
        p["flows"] = [float(x) for x in a.flows.split(",")]
    else:
        p["base"] = a.base_fcf if a.base_fcf is not None else g["base_fcf"]
        p["stages"] = parse_stages(a.stages)
    return p


def show_dcf(g: dict, p: dict, r: dict) -> str:
    if "error" in r:
        return f"DCF error: {r['error']}"
    c = g["currency"]
    out = [f"# DCF: {g['symbol']} ({c}) — TradingAgents v1 dcf", "",
           f"- Discount rate {p['discount_pct']}%, terminal growth {p['terminal_growth_pct']}%, "
           f"{'mid-year' if p['mid_year'] else 'year-end'} discounting",
           f"- Base FCF {fmt(p.get('base'))}" + (f", stages {p['stages']}" if p.get("stages") else f", explicit flows"),
           "", "| Year | FCF | Discount factor | PV |", "|---:|---:|---:|---:|"]
    out += [f"| {f['year']} | {fmt(f['flow'])} | {f['discount_factor']} | {fmt(f['present_value'])} |" for f in r["flows"]]
    ps = r.get("per_share")
    gap = "n/a" if not ps or not g["price"] else f"{(ps / g['price'] - 1) * 100:+.1f}%"
    out += ["", f"- PV of flows {fmt(r['present_value_of_flows'])}; terminal value {fmt(r['terminal_value'])}, "
            f"PV {fmt(r['present_value_of_terminal'])} ({r['terminal_share_pct']}% of EV)",
            f"- Enterprise value {fmt(r['enterprise_value'])} − net debt {fmt(p['net_debt'])} = equity {fmt(r['equity_value'])}",
            f"- **Value per share {ps} {c}** vs price {g['price']} → {gap}"
            f" (equity vs market cap {r.get('vs_market_cap_pct')}%)"]
    grid = r.get("grid")
    if grid and p.get("shares"):
        out += ["", "Value per share by discount rate (rows) and terminal growth (columns):", "",
                "| r \\ g | " + " | ".join(f"{x}%" for x in grid["growth_pcts"]) + " |",
                "|---" * (len(grid["growth_pcts"]) + 1) + "|"]
        for rr, vals in zip(grid["discount_pcts"], grid["equity_values"]):
            out.append(f"| {rr}% | " + " | ".join("n/a" if v is None else f"{v / p['shares']:,.2f}" for v in vals) + " |")
    out += [f"- note: {n}" for n in r.get("notes", [])]
    return "\n".join(out)


def py_dcf_per_share(flows, r, g, net_debt, shares):
    """The same arithmetic as v1's dcfOf (year-end), for solving the reverse DCF."""
    r, g = r / 100, g / 100
    pv = sum(f / (1 + r) ** (k + 1) for k, f in enumerate(flows))
    tv = flows[-1] * (1 + g) / (r - g) / (1 + r) ** len(flows)
    return (pv + tv - net_debt) / shares


def reverse(g: dict, years: int, tg: float, disc: float) -> str:
    base, price = g["base_fcf"], g["price"]
    if not base or base <= 0 or not price:
        return "Reverse DCF needs a positive base FCF and a price."
    def val(growth):
        flows, f = [], base
        for _ in range(years):
            f *= 1 + growth / 100
            flows.append(f)
        return py_dcf_per_share(flows, disc, tg, g["net_debt"], g["shares"])
    lo, hi = -30.0, 80.0
    if not (val(lo) <= price <= val(hi)):
        return f"The price {price} is outside what {lo}%..{hi}% growth gives at {disc}% / {tg}%."
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if val(mid) < price else (lo, mid)
    return (f"# Reverse DCF: {g['symbol']}\n\nAt a {disc}% discount rate and {tg}% terminal growth, the price "
            f"{price} {g['currency']} implies free cash flow growing **{(lo + hi) / 2:.1f}% a year for {years} years** "
            f"from a base of {fmt(base)}. Compare with revenue growth by year {g['revenue_growth_pct']} and the "
            "consensus (`ta_data.py estimates`).")


# ---- comps (port of v1's comps tool, Yahoo profiles) -----------------------------------------

MULTIPLES = [("trailingPE", "P/E (trailing)"), ("forwardPE", "P/E (forward)"), ("trailingPegRatio", "PEG"),
             ("priceToBook", "Price to book"), ("priceToSalesTrailing12Months", "Price to sales"),
             ("enterpriseToEbitda", "EV/EBITDA"), ("enterpriseToRevenue", "EV/Revenue")]
LEAST_PEERS = 3


def comps(symbol: str, peers: list[str]) -> str:
    names = [symbol] + [p for p in peers if p != symbol]
    profiles = {n: info(n) for n in names}
    me = profiles[symbol]
    price = num(me.get("currentPrice")) or num(me.get("regularMarketPrice"))
    missing = [n for n in names[1:] if not profiles[n] or profiles[n].get("_error") or not profiles[n].get("marketCap")]
    notes = []
    out = [f"# Comparable companies: {symbol} vs {', '.join(names[1:])} (Yahoo, {date.today().isoformat()})", "",
           "| Multiple | " + symbol + " | Peers' median (n) | Range | " + symbol + " at the median | Implied price |",
           "|---|---:|---:|---:|---:|---:|"]
    for key, label in MULTIPLES:
        own = num(me.get(key))
        vals = []
        for n in names[1:]:
            v = num(profiles[n].get(key))
            if v is not None and v > 0:  # a multiple at or below zero says nothing about value
                vals.append((n, v))
                if key == "trailingPE" and v > 100:
                    notes.append(f"{n}'s trailing P/E of {v:.1f} is above 100")
        s = sorted(v for _, v in vals)
        med = None
        if len(s) >= LEAST_PEERS:
            h = len(s) // 2
            med = s[h] if len(s) % 2 else (s[h - 1] + s[h]) / 2
        chg = (med / own - 1) * 100 if med is not None and own and own > 0 else None
        implied = None
        if chg is not None and price:
            if key.startswith("enterpriseTo"):  # EV multiples: move the EV, then subtract net debt
                ev, mcap = num(me.get("enterpriseValue")), num(me.get("marketCap"))
                if ev and mcap:
                    implied = price * (ev * (1 + chg / 100) - (ev - mcap)) / mcap
            else:
                implied = price * (1 + chg / 100)
        out.append(f"| {label} | {'n/a' if own is None else f'{own:.2f}'} | "
                   f"{'n/a' if med is None else f'{med:.2f}'} ({len(s)}) | "
                   f"{f'{s[0]:.2f}–{s[-1]:.2f}' if s else 'n/a'} | "
                   f"{'n/a' if chg is None else f'{chg:+.1f}%'} | {'n/a' if implied is None else f'{implied:,.2f}'} |")
    out += ["", "Peers:", "", "| Peer | Name | Market cap | Currency | Rev growth | Op margin |", "|---|---|---:|---|---:|---:|"]
    for n in names[1:]:
        p = profiles[n]
        rg, om = num(p.get("revenueGrowth")), num(p.get("operatingMargins"))
        out.append(f"| {n} | {p.get('shortName', '')} | {fmt(num(p.get('marketCap')))} | {p.get('currency', '')} | "
                   f"{'n/a' if rg is None else f'{rg * 100:.1f}%'} | {'n/a' if om is None else f'{om * 100:.1f}%'} |")
    if any(r.endswith("(0)") or "(1)" in r or "(2)" in r for r in out):
        notes.append(f"a median needs at least {LEAST_PEERS} peers with a positive multiple; where fewer have one, none is given")
    fixed = [n for n in names if profiles[n] and profiles[n].get("_currency_note")]
    if fixed:
        notes.append(f"{', '.join(fixed)} report in another currency than they trade in: their EV and sales multiples "
                     "are recomputed in the trading currency (Yahoo's own mix the two)")
    curs = {profiles[n].get("currency") for n in names if profiles[n]}
    if len(curs) > 1:
        notes.append("peers trade in different currencies: multiples are unit-free, market caps are not comparable as shown")
    notes.append("values at the peers' median assume the peers are fairly valued: they place the company within its group")
    out += [f"- not read: {m}" for m in missing] + [f"- note: {n}" for n in dict.fromkeys(notes)]
    return "\n".join(out)


# ---- scenarios -------------------------------------------------------------------------------

METRIC = {"trailing_eps": "trailingEps", "forward_eps": "forwardEps", "book": "bookValue"}


def scenarios(g: dict, cases: list[dict]) -> str:
    i = info(g["symbol"])
    price = g["price"]
    dcf_cases, rows = [], []
    for c in cases:
        if "multiple" in c:  # value = a multiple of a per-share metric, or an EV multiple less net debt
            m = c["metric"]
            if m in METRIC:
                base = c.get("metric_value") or num(i.get(METRIC[m]))
                v = c["multiple"] * base if base else None
            elif m in ("ebitda", "revenue"):
                base = c.get("metric_value") or num(i.get("ebitda" if m == "ebitda" else "totalRevenue"))
                v = (c["multiple"] * base * g["fx"] - g["net_debt"]) / g["shares"] if base else None
            else:
                v = None
            rows.append({"name": c["name"], "probability": c.get("probability"), "value": v,
                         "how": f"{c['multiple']}x {m}" + (f" ({fmt(base)})" if base else " (metric unavailable)")})
        else:
            p = {"terminal_growth_pct": c.get("terminal_growth_pct", 2.5),
                 "discount_pct": c.get("discount_pct") or discount_of(g, None),
                 "net_debt": g["net_debt"], "shares": g["shares"], "market_cap": g["market_cap"]}
            if "flows" in c:
                p["flows"] = c["flows"]
            else:
                p["base"] = c.get("base_fcf", g["base_fcf"])
                p["stages"] = c["stages"]
            dcf_cases.append({"name": c["name"], "probability": c.get("probability"), **p})
    if dcf_cases:
        res = compute("scenarios", {"cases": dcf_cases, "price": price})
        for c, r in zip(dcf_cases, res["cases"]):
            how = (f"DCF {c.get('stages') or 'explicit flows'}, r {c['discount_pct']}%, g {c['terminal_growth_pct']}%")
            rows.append({"name": c["name"], "probability": c["probability"], "value": r.get("value"),
                         "how": how + (f" — {r['error']}" if "error" in r else ""),
                         "terminal_share_pct": r.get("terminal_share_pct")})
    order = {c["name"]: k for k, c in enumerate(cases)}
    rows.sort(key=lambda r: order[r["name"]])
    vals = [r["value"] for r in rows if r["value"] is not None]
    out = [f"# Scenarios: {g['symbol']} (price {price} {g['currency']})", "",
           "| Case | Probability | Value per share | vs price | How |", "|---|---:|---:|---:|---|"]
    for r in rows:
        v = r["value"]
        out.append(f"| {r['name']} | {r['probability'] if r['probability'] is not None else '—'} | "
                   f"{'n/a' if v is None else f'{v:,.2f}'} | {'n/a' if v is None or not price else f'{(v / price - 1) * 100:+.1f}%'} | {r['how']} |")
    probs = [r["probability"] for r in rows]
    if vals and all(isinstance(p, (int, float)) for p in probs) and abs(sum(probs) - 1) < 0.011 and len(vals) == len(rows):
        ev = sum(r["value"] * r["probability"] for r in rows)
        out.append(f"\n**Probability-weighted value {ev:,.2f}** ({(ev / price - 1) * 100:+.1f}% vs price)")
    if vals and price:
        up, down = max(vals) - price, price - min(vals)
        out.append(f"\nRange {min(vals):,.2f} – {max(vals):,.2f}; from today's price: upside {up:+,.2f}, downside {-down:+,.2f}"
                   f" (skew {'to the upside' if up > down else 'to the downside'}, ratio {abs(up / down) if down else float('inf'):.2f})")
    return "\n".join(out)


# ---- quant: risk, compare, portfolio, indicators ---------------------------------------------

def show_risk(rk: dict, rel: dict | None) -> str:
    if "error" in rk:
        return f"risk error: {rk['error']}"
    dd = rk.get("max_drawdown") or {}
    out = [f"## {rk['label']}: {rk['from']} → {rk['to']} ({rk['returns']} daily returns) — v1 returns_risk",
           "", "| Window | Return |", "|---|---:|"]
    out += [f"| {w['window']} (from {w['from']}) | {w['return_pct']:+.2f}% |" for w in rk["windows"]]
    out += ["", f"- Total {rk['total_return_pct']}%, annualized {rk['annualized_return_pct']}%",
            f"- Volatility {rk['volatility_pct']}% (last 20 sessions {rk['volatility_20d_pct']}%)",
            f"- Max drawdown {dd.get('depth_pct')}% ({dd.get('peak')} → {dd.get('trough')}, recovered {dd.get('recovered')})",
            f"- 1-day VaR 95% {rk['var_95_1d_pct']}%, expected shortfall {rk['shortfall_95_1d_pct']}%",
            f"- Best day {rk['best_day']}, worst day {rk['worst_day']}",
            f"- Sharpe {rk['sharpe']}, Sortino {rk['sortino']}, Calmar {rk['calmar']}"]
    out += [f"- note: {n}" for n in rk.get("notes", [])]
    if rel and "error" not in rel:
        out += [f"- vs {rel['benchmark']}: beta {rel['beta']} (s.e. {rel['beta_se']}), correlation {rel['correlation']}, "
                f"R² {rel['r_squared']}, alpha {rel['alpha_pct']}%/yr, tracking error {rel['tracking_error_pct']}%",
                "  excess return: " + "; ".join(f"{e['window']} {e['excess_pct']:+.2f}%" for e in rel["excess"])]
    return "\n".join(out)


def risk(symbol, bench, days, rf):
    s, b = price_series(symbol, days), price_series(bench, days)
    rk = compute("risk", {"series": series_only(s), "risk_free_pct": rf})
    rel = compute("beta", {"asset": series_only(s), "benchmark": series_only(b), "risk_free_pct": rf})
    return show_risk(rk, rel)


def compare(symbols, bench, days, rf):
    rows = ["| Instrument | 1 month | 3 months | YTD | 1 year | Volatility | Max DD | Sharpe | Beta |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    b = series_only(price_series(bench, days))
    for sym in symbols:
        s = series_only(price_series(sym, days))
        rk = compute("risk", {"series": s, "risk_free_pct": rf})
        rel = compute("beta", {"asset": s, "benchmark": b, "risk_free_pct": rf})
        if "error" in rk:
            rows.append(f"| {sym} | {rk['error']} |")
            continue
        w = {x["window"]: x["return_pct"] for x in rk["windows"]}
        f = lambda k: "n/a" if w.get(k) is None else f"{w[k]:+.1f}%"  # noqa: E731
        rows.append(f"| {sym} | {f('1 month')} | {f('3 months')} | {f('year to date')} | {f('1 year')} | "
                    f"{rk['volatility_pct']}% | {(rk.get('max_drawdown') or {}).get('depth_pct')}% | {rk['sharpe']} | "
                    f"{rel.get('beta') if 'error' not in rel else 'n/a'} |")
    return f"# Performance comparison ({days} days, beta vs {bench}) — v1 returns_risk and beta\n\n" + "\n".join(rows)


def portfolio(spec, bench, days, rf, method, max_weight):
    holdings = []
    for part in spec.split(","):
        sym, w = part.split(":")
        holdings.append({"series": series_only(price_series(sym.strip(), days)), "weight": float(w)})
    payload = {"holdings": holdings, "risk_free_pct": rf}
    if bench:
        payload["benchmark"] = series_only(price_series(bench, days))
    pr = compute("portfolio", payload)
    if "error" in pr:
        return f"portfolio error: {pr['error']}"
    out = ["# Portfolio risk — v1 portfolio_risk", "", "| Holding | Weight | Share of variance |", "|---|---:|---:|"]
    out += [f"| {h['label']} | {h['weight']:.2%} | {h['variance_share_pct']}% |" for h in pr["holdings"]]
    out += ["", f"- Effective holdings: by weight {pr['effective_holdings']['by_weight']}, by risk {pr['effective_holdings']['by_risk']}",
            "- Correlation matrix: " + json.dumps(pr["correlation"], ensure_ascii=False), "",
            show_risk(pr["risk"] | {"label": "Portfolio"}, pr.get("benchmark"))]
    if method:
        op = compute("optimize", {"series": [h["series"] for h in holdings], "method": method,
                                  "max_weight": max_weight, "risk_free_pct": rf})
        if "error" in op:
            out.append(f"\noptimize error: {op['error']}")
        else:
            pt = op["portfolio"]
            out += ["", f"## {method} weights (v1 optimize_portfolio, Ledoit-Wolf shrinkage {op['shrinkage']}, "
                    f"{op['from']}..{op['to']})", "", "| Holding | Weight | Risk share |", "|---|---:|---:|"]
            out += [f"| {w['label']} | {w['weight']:.2%} | {w['risk_share_pct']}% |" for w in pt["weights"]]
            out.append(f"\nExpected (historical) return {pt['return_pct']}%, volatility {pt['volatility_pct']}%, Sharpe {pt['sharpe']}. "
                       "Analysis of past data, not a recommendation; mean returns are noisy.")
            out += [f"- note: {n}" for n in op.get("notes", [])]
    return "\n".join(out)


def indicators(symbol, names, days):
    s = price_series(symbol, days)
    reqs = []
    for n in names.split(","):
        bits = n.strip().split(":")
        r = {"name": bits[0]}
        if len(bits) > 1:
            r["periods"] = [int(x) for x in bits[1:]]
        reqs.append(r)
    bars = {"dates": s["dates"], "highs": s["highs"], "lows": s["lows"], "closes": s["values"]}
    res = compute("indicators", {"bars": bars, "requests": reqs})
    out = [f"# Indicators: {symbol}, {res['from']} → {res['to']} (facts over this window) — v1 indicators", ""]
    for ind in res["results"]:
        if "error" in ind:
            out.append(f"- {ind['label']}: {ind['error']}")
            continue
        out.append(f"## {ind['label']}\n{ind['definition']}")
        for ln in ind["lines"]:
            lt, fc = ln.get("latest"), ln.get("facts")
            latest = f"{lt['value']:.2f} on {lt['date']}" if lt else "n/a"
            window = ""
            if fc:
                window = (f"; window {fc['start']['value']:.2f} ({fc['start']['date']}) → {fc['end']['value']:.2f}, "
                          f"min {fc['min']['value']:.2f} ({fc['min']['date']}), max {fc['max']['value']:.2f} "
                          f"({fc['max']['date']}), slope/session {fc['slope']:+.3f}")
            out.append(f"- {ln['label']}: {latest}{window}")
        for cr in ind["crossings"]:
            ev = "; ".join(f"{e['date']} {e['event']}" for e in cr["events"][:5])
            out.append(f"- {cr['kind']}: {cr['total']} since {cr['since']}, now {cr['side']}" + (f" — {ev}" if ev else ""))
    return "\n".join(out)


# ---- CLI ----------------------------------------------------------------------------------------

def main(argv=None):
    p = argparse.ArgumentParser(description="Valuation and quant tools (v1 compute, free data, no model).")
    sub = p.add_subparsers(dest="cmd", required=True)

    def val(name, h):
        s = sub.add_parser(name, help=h)
        s.add_argument("symbol")
        s.add_argument("--rf", type=float, help="risk-free rate %% (auto for USD/HKD; required for CNY etc.)")
        s.add_argument("--erp", type=float, default=5.0, help="equity risk premium %% (default 5)")
        s.add_argument("--beta", type=float)
        return s

    val("inputs", "gather DCF inputs and WACC")
    s = val("dcf", "v1 DCF on gathered inputs")
    s.add_argument("--stages", default="5:8,5:4", help="years:growth%%,... (up to two)")
    s.add_argument("--tg", type=float, default=2.5, help="terminal growth %%")
    s.add_argument("--discount", type=float, help="discount rate %% (default: WACC)")
    s.add_argument("--base-fcf", type=float); s.add_argument("--flows")
    s.add_argument("--net-debt", type=float); s.add_argument("--shares", type=float)
    s.add_argument("--mid-year", action="store_true")
    s = val("reverse", "growth the price implies")
    s.add_argument("--years", type=int, default=10); s.add_argument("--tg", type=float, default=2.5)
    s.add_argument("--discount", type=float)
    s = sub.add_parser("comps", help="multiples vs peers"); s.add_argument("symbol"); s.add_argument("--peers", required=True)
    s = val("scenarios", "bull/base/bear cases from a JSON file"); s.add_argument("--cases", required=True)
    for name in ("risk", "indicators"):
        s = sub.add_parser(name); s.add_argument("symbol"); s.add_argument("--bench"); s.add_argument("--rf", type=float, default=0)
        s.add_argument("--days", type=int, default=365 if name == "risk" else 420)
        s.add_argument("--names", default="rsi,macd,sma:50:200,bollinger,atr,adx,stochastic")
    s = sub.add_parser("compare"); s.add_argument("symbols"); s.add_argument("--bench", default="SPY")
    s.add_argument("--days", type=int, default=365); s.add_argument("--rf", type=float, default=0)
    s = sub.add_parser("portfolio"); s.add_argument("spec"); s.add_argument("--bench")
    s.add_argument("--days", type=int, default=365); s.add_argument("--rf", type=float, default=0)
    s.add_argument("--optimize", choices=["min_variance", "max_sharpe", "risk_parity"])
    s.add_argument("--max-weight", type=float)
    a = p.parse_args(argv)

    if a.cmd in ("inputs", "dcf", "reverse", "scenarios"):
        g = gather(a.symbol, a.rf, a.erp, a.beta)
        folder = run_dir(a.symbol)
        (folder / "valuation_inputs.json").write_text(json.dumps(g, indent=2, ensure_ascii=False), encoding="utf-8")
        if a.cmd == "inputs":
            text = show_inputs(g)
        elif a.cmd == "dcf":
            payload = dcf_payload(g, a)
            if payload.get("base") is None and "flows" not in payload:
                raise SystemExit("no base FCF: give --base-fcf or --flows")
            res = compute("dcf", payload)
            (folder / "dcf_result.json").write_text(json.dumps({"inputs": payload, "result": res}, indent=2), encoding="utf-8")
            text = show_inputs(g) + "\n\n" + show_dcf(g, payload, res)
        elif a.cmd == "reverse":
            text = reverse(g, a.years, a.tg, discount_of(g, a.discount))
        else:
            cases = json.loads(open(a.cases, encoding="utf-8-sig").read())
            text = scenarios(g, cases)
        out_file = folder / f"valuation_{a.cmd}.md"
        out_file.write_text(text, encoding="utf-8")
        print(text + f"\n\n(saved to {out_file})")
        return
    if a.cmd == "comps":
        text = comps(a.symbol, [x.strip() for x in a.peers.split(",") if x.strip()])
    elif a.cmd == "risk":
        text = risk(a.symbol, a.bench or benchmark_for(a.symbol), a.days, a.rf)
    elif a.cmd == "indicators":
        text = indicators(a.symbol, a.names, a.days)
    elif a.cmd == "compare":
        text = compare([x.strip() for x in a.symbols.split(",")], a.bench, a.days, a.rf)
    else:
        text = portfolio(a.spec, a.bench, a.days, a.rf, a.optimize, a.max_weight)
    print(text)


if __name__ == "__main__":
    main()
