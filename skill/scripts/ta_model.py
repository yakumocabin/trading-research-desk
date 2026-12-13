"""A driver-based three-statement model with a DCF, written to Excel with live formulas.

TradingAgents v1 has no financial model (only a staged DCF), so this is new. History comes from Yahoo's
annual statements (any market, in the reporting currency); forecast years run on drivers you can change in
the workbook (blue cells). The income statement, cash flow and balance sheet are linked so the balance
sheet balances by construction (check row = 0); the DCF discounts unlevered free cash flow at WACC, and the
sensitivity grid recomputes from the same flows. The script also computes every value itself, prints a
summary, and cross-checks the DCF against TradingAgents v1's dcf.

  python ta_model.py SYMBOL [--years 5] [--growth 8,7,6,5,4] [--ebit-margin 30] [--gross-margin 45]
                            [--da-pct 3] [--capex-pct 4] [--nwc-pct 5] [--tax 20] [--payout 30]
                            [--wacc 8.5 | --rf 4.2 --erp 5] [--tg 2.5] [--out model.xlsx]
Percent inputs are in percent (8 is 8%). Defaults come from the last three fiscal years.
"""

from __future__ import annotations

import argparse
import json
from statistics import mean

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ta_common import compute, fmt, line, run_dir, yahoo_statement
from ta_value import gather

BLUE = Font(color="0000CC")
BOLD = Font(bold=True)
HEAD = PatternFill("solid", fgColor="DDE5F0")
INPUT = PatternFill("solid", fgColor="FFF7D6")
EQ = "Shareholders' equity"
M = 1e6  # model units: millions of the reporting currency


def history(symbol: str, n: int = 4) -> list[dict]:
    inc = yahoo_statement(symbol, "income", "annual")
    bal = yahoo_statement(symbol, "balance", "annual")
    cf = yahoo_statement(symbol, "cashflow", "annual")
    if inc is None or bal is None or cf is None:
        raise SystemExit(f"NO_DATA_AVAILABLE: Yahoo lacks annual statements for {symbol}")
    years = []
    for c in range(min(n, inc.shape[1], bal.shape[1], cf.shape[1])):
        g = lambda df, *names: line(df, *names, col=c)  # noqa: E731
        rev = g(inc, "Total Revenue", "Operating Revenue")
        if rev is None:
            continue
        cur_assets = g(bal, "Current Assets")
        cash = g(bal, "Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents") or 0.0
        cur_liab = g(bal, "Current Liabilities")
        cur_debt = g(bal, "Current Debt And Capital Lease Obligation", "Current Debt") or 0.0
        years.append({
            "period": inc.columns[c].strftime("%Y-%m-%d"),
            "revenue": rev,
            "gross_profit": g(inc, "Gross Profit"),
            "ebit": g(inc, "Operating Income", "EBIT"),
            "da": g(cf, "Depreciation And Amortization", "Depreciation Amortization Depletion", "Reconciled Depreciation"),
            "interest": abs(g(inc, "Interest Expense", "Interest Expense Non Operating") or 0.0),
            "tax_rate": g(inc, "Tax Rate For Calcs"),
            "net_income": g(inc, "Net Income Common Stockholders", "Net Income"),
            "shares": g(inc, "Diluted Average Shares", "Basic Average Shares"),
            "capex": g(cf, "Capital Expenditure") or 0.0,
            "dividends": g(cf, "Cash Dividends Paid", "Common Stock Dividend Paid") or 0.0,
            "cash": cash,
            "nwc": (cur_assets - cash) - (cur_liab - cur_debt) if cur_assets is not None and cur_liab is not None else None,
            "ppe": g(bal, "Net PPE") or 0.0,
            "debt": g(bal, "Total Debt") or 0.0,
            "equity": g(bal, "Stockholders Equity", "Common Stock Equity"),
        })
    years.reverse()  # oldest first
    if len(years) < 2:
        raise SystemExit("need at least two fiscal years of statements")
    return years


def defaults(h: list[dict]) -> dict:
    last3 = h[-3:]
    pct = lambda f: [f(y) for y in last3 if f(y) is not None]  # noqa: E731
    avg = lambda xs, d: round(mean(xs) * 100, 2) if xs else d  # noqa: E731
    growth = [h[k]["revenue"] / h[k - 1]["revenue"] - 1 for k in range(1, len(h))]
    g = mean(growth[-3:]) * 100 if growth else 5.0
    return {
        "growth": max(-10.0, min(30.0, round(g, 2))),
        "gross_margin": avg(pct(lambda y: y["gross_profit"] / y["revenue"] if y["gross_profit"] is not None else None), None),
        "ebit_margin": avg(pct(lambda y: y["ebit"] / y["revenue"] if y["ebit"] is not None else None), 10.0),
        "da_pct": avg(pct(lambda y: y["da"] / y["revenue"] if y["da"] is not None else None), 3.0),
        "capex_pct": avg(pct(lambda y: -y["capex"] / y["revenue"]), 3.0),
        "nwc_pct": round(h[-1]["nwc"] / h[-1]["revenue"] * 100, 2) if h[-1]["nwc"] is not None else 0.0,
        "tax": round(h[-1]["tax_rate"] * 100, 2) if h[-1]["tax_rate"] is not None and 0 <= h[-1]["tax_rate"] < 0.6 else 25.0,
        "payout": avg(pct(lambda y: -y["dividends"] / y["net_income"] if y["net_income"] and y["net_income"] > 0 else None), 0.0),
        "interest_rate": round(h[-1]["interest"] / h[-1]["debt"] * 100, 2) if h[-1]["debt"] > 0 and h[-1]["interest"] else 0.0,
    }


def project(h: list[dict], d: dict, n: int, growth: list[float]) -> list[dict]:
    """Forecast years, computed the same way the workbook's formulas do."""
    out, prev = [], h[-1]
    other = prev["debt"] + prev["equity"] - prev["cash"] - (prev["nwc"] or 0) - prev["ppe"]
    for k in range(n):
        y = {"period": f"F{k + 1}"}
        y["revenue"] = prev["revenue"] * (1 + growth[k] / 100)
        y["gross_profit"] = y["revenue"] * d["gross_margin"] / 100 if d["gross_margin"] is not None else None
        y["ebit"] = y["revenue"] * d["ebit_margin"] / 100
        y["da"] = y["revenue"] * d["da_pct"] / 100
        y["interest"] = prev["debt"] * d["interest_rate"] / 100
        pre = y["ebit"] - y["interest"]
        y["tax"] = pre * d["tax"] / 100
        y["net_income"] = pre - y["tax"]
        y["shares"] = h[-1]["shares"]
        y["capex"] = -y["revenue"] * d["capex_pct"] / 100
        y["nwc"] = y["revenue"] * d["nwc_pct"] / 100
        y["dnwc"] = -(y["nwc"] - (prev["nwc"] or 0))
        y["dividends"] = -y["net_income"] * d["payout"] / 100 if y["net_income"] > 0 else 0.0
        y["cash"] = prev["cash"] + y["net_income"] + y["da"] + y["dnwc"] + y["capex"] + y["dividends"]
        y["ppe"] = prev["ppe"] - y["capex"] - y["da"]
        y["debt"] = prev["debt"]
        y["equity"] = prev["equity"] + y["net_income"] + y["dividends"]
        y["check"] = y["cash"] + y["nwc"] + y["ppe"] + other - y["debt"] - y["equity"]
        y["ufcf"] = y["ebit"] * (1 - d["tax"] / 100) + y["da"] + y["capex"] + y["dnwc"]
        out.append(y)
        prev = y
    return out


def dcf_value(f: list[dict], wacc: float, tg: float, net_debt: float, shares: float, fx: float) -> dict:
    r, g = wacc / 100, tg / 100
    pv = [y["ufcf"] / (1 + r) ** (k + 1) for k, y in enumerate(f)]
    tv = f[-1]["ufcf"] * (1 + g) / (r - g)
    pv_tv = tv / (1 + r) ** len(f)
    ev = sum(pv) + pv_tv
    eq = ev - net_debt
    return {"pv_flows": sum(pv), "tv": tv, "pv_tv": pv_tv, "ev": ev, "equity": eq,
            "per_share_reporting": eq / shares, "per_share": eq / shares * fx, "terminal_share": pv_tv / ev * 100}


def write_xlsx(path, sym, g, h, f, d, growth, wacc, tg):
    wb = Workbook()
    # ---- Assumptions --------------------------------------------------------------------------
    A = wb.active
    A.title = "Assumptions"
    A["A1"] = f"{sym} {g['name'] or ''} — driver-based model"; A["A1"].font = Font(bold=True, size=13)
    A["A2"] = f"Units: {g['reporting_currency']} millions (statements); per-share values in {g['currency']}. Blue cells are inputs."
    scal = [("WACC %", wacc), ("Terminal growth %", tg), (f"FX ({g['currency']} per {g['reporting_currency']})", g["fx"]),
            (f"Share price ({g['currency']})", g["price"]), ("Shares for valuation (millions)", g["shares"] / M),
            ("Tax rate %", d["tax"]), ("Interest rate on debt %", d["interest_rate"]), ("Dividend payout % of NI", d["payout"])]
    for k, (lab, v) in enumerate(scal):
        A.cell(4 + k, 1, lab); c = A.cell(4 + k, 2, round(v, 6) if v is not None else 0)
        c.font = BLUE; c.fill = INPUT
    wacc_c, tg_c, fx_c, px_c, sh_c, tax_c, ir_c, pay_c = (f"Assumptions!$B${4 + k}" for k in range(8))
    A.cell(13, 1, "Driver by forecast year").font = BOLD
    drivers = [("Revenue growth %", growth), ("Gross margin %", [d["gross_margin"] or 0] * len(f)),
               ("EBIT margin %", [d["ebit_margin"]] * len(f)), ("D&A % of revenue", [d["da_pct"]] * len(f)),
               ("Capex % of revenue", [d["capex_pct"]] * len(f)), ("Net working capital % of revenue", [d["nwc_pct"]] * len(f))]
    for k in range(len(f)):
        A.cell(13, 2 + k, f"F{k + 1}").font = BOLD
    drow = {}
    for j, (lab, vals) in enumerate(drivers):
        A.cell(14 + j, 1, lab); drow[lab] = 14 + j
        for k, v in enumerate(vals):
            c = A.cell(14 + j, 2 + k, round(v, 4)); c.font = BLUE; c.fill = INPUT
    A.column_dimensions["A"].width = 38
    dref = lambda lab, k: f"Assumptions!{get_column_letter(2 + k)}${drow[lab]}"  # noqa: E731

    # ---- Model --------------------------------------------------------------------------------
    W = wb.create_sheet("Model")
    H, N = len(h), len(f)
    col = lambda t: get_column_letter(2 + t)  # noqa: E731  period index t: 0..H+N-1
    W["A1"] = "Fiscal year"; W["A2"] = "Actual / Forecast"
    for t in range(H + N):
        W.cell(1, 2 + t, h[t]["period"] if t < H else f"F{t - H + 1}").font = BOLD
        W.cell(2, 2 + t, "A" if t < H else "F")
        W.cell(1, 2 + t).fill = HEAD
    rows = ["Revenue", "Revenue growth %", "Gross profit", "Gross margin %", "EBIT", "EBIT margin %", "D&A", "Interest expense",
            "Pre-tax income", "Tax", "Net income", "Diluted shares (millions)", "EPS (reporting currency)", "",
            "CASH FLOW", "Net income ", "D&A ", "Change in NWC", "Capex", "Dividends", "Net change in cash", "",
            "BALANCE SHEET", "Cash", "Net working capital", "Net PP&E", "Other net assets (held flat)", "Total net assets",
            "Total debt (held flat)", "Shareholders' equity", "Check (should be 0)", "",
            "UNLEVERED FCF", "NOPAT", "Unlevered free cash flow"]
    R = {}
    for k, lab in enumerate(rows):
        r = 4 + k
        R[lab] = r
        W.cell(r, 1, lab)
        if lab.isupper() or lab in ("Revenue", "Net income", "Check (should be 0)", "Unlevered free cash flow"):
            W.cell(r, 1).font = BOLD
    ref = lambda lab, t: f"{col(t)}{R[lab]}"  # noqa: E731
    for t in range(H + N):
        c = col(t)
        if t < H:
            y = h[t]
            vals = {"Revenue": y["revenue"], "Gross profit": y["gross_profit"], "EBIT": y["ebit"], "D&A": y["da"],
                    "Interest expense": y["interest"], "Net income": y["net_income"],
                    "Diluted shares (millions)": y["shares"], "Capex": y["capex"], "Dividends": y["dividends"],
                    "Cash": y["cash"], "Net working capital": y["nwc"], "Net PP&E": y["ppe"],
                    "Total debt (held flat)": y["debt"], "Shareholders' equity": y["equity"]}
            for lab, v in vals.items():
                if v is not None:
                    W[f"{c}{R[lab]}"] = round(v / M, 3)
            W[f"{c}{R['Pre-tax income']}"] = f"={ref('EBIT', t)}-{ref('Interest expense', t)}"
            W[f"{c}{R['Tax']}"] = f"={ref('Pre-tax income', t)}-{ref('Net income', t)}"
            W[f"{c}{R['Other net assets (held flat)']}"] = (
                f"={ref('Total debt (held flat)', t)}+{ref(EQ, t)}"
                f"-{ref('Cash', t)}-{ref('Net working capital', t)}-{ref('Net PP&E', t)}")
            if t > 0:
                W[f"{c}{R['Change in NWC']}"] = f"=-({ref('Net working capital', t)}-{ref('Net working capital', t - 1)})"
        else:
            k = t - H
            p = t - 1
            W[f"{c}{R['Revenue']}"] = f"={ref('Revenue', p)}*(1+{dref('Revenue growth %', k)}/100)"
            W[f"{c}{R['Gross profit']}"] = f"={ref('Revenue', t)}*{dref('Gross margin %', k)}/100"
            W[f"{c}{R['EBIT']}"] = f"={ref('Revenue', t)}*{dref('EBIT margin %', k)}/100"
            W[f"{c}{R['D&A']}"] = f"={ref('Revenue', t)}*{dref('D&A % of revenue', k)}/100"
            W[f"{c}{R['Interest expense']}"] = f"={ref('Total debt (held flat)', p)}*{ir_c}/100"
            W[f"{c}{R['Pre-tax income']}"] = f"={ref('EBIT', t)}-{ref('Interest expense', t)}"
            W[f"{c}{R['Tax']}"] = f"={ref('Pre-tax income', t)}*{tax_c}/100"
            W[f"{c}{R['Net income']}"] = f"={ref('Pre-tax income', t)}-{ref('Tax', t)}"
            W[f"{c}{R['Diluted shares (millions)']}"] = f"={ref('Diluted shares (millions)', p)}"
            W[f"{c}{R['Capex']}"] = f"=-{ref('Revenue', t)}*{dref('Capex % of revenue', k)}/100"
            W[f"{c}{R['Dividends']}"] = f"=-MAX(0,{ref('Net income', t)})*{pay_c}/100"
            W[f"{c}{R['Net working capital']}"] = f"={ref('Revenue', t)}*{dref('Net working capital % of revenue', k)}/100"
            W[f"{c}{R['Change in NWC']}"] = f"=-({ref('Net working capital', t)}-{ref('Net working capital', p)})"
            W[f"{c}{R['Cash']}"] = f"={ref('Cash', p)}+{ref('Net change in cash', t)}"
            W[f"{c}{R['Net PP&E']}"] = f"={ref('Net PP&E', p)}-{ref('Capex', t)}-{ref('D&A', t)}"
            W[f"{c}{R['Other net assets (held flat)']}"] = f"={ref('Other net assets (held flat)', p)}"
            W[f"{c}{R['Total debt (held flat)']}"] = f"={ref('Total debt (held flat)', p)}"
            W[f"{c}{R[EQ]}"] = (
                f"={ref(EQ, p)}+{ref('Net income', t)}+{ref('Dividends', t)}")
            W[f"{c}{R['NOPAT']}"] = f"={ref('EBIT', t)}*(1-{tax_c}/100)"
            W[f"{c}{R['Unlevered free cash flow']}"] = (
                f"={ref('NOPAT', t)}+{ref('D&A', t)}+{ref('Capex', t)}+{ref('Change in NWC', t)}")
        if t > 0:
            W[f"{c}{R['Revenue growth %']}"] = f"=({ref('Revenue', t)}/{ref('Revenue', t - 1)}-1)*100"
        W[f"{c}{R['Gross margin %']}"] = f"=IFERROR({ref('Gross profit', t)}/{ref('Revenue', t)}*100,\"\")"
        W[f"{c}{R['EBIT margin %']}"] = f"={ref('EBIT', t)}/{ref('Revenue', t)}*100"
        W[f"{c}{R['EPS (reporting currency)']}"] = f"=IFERROR({ref('Net income', t)}/{ref('Diluted shares (millions)', t)},\"\")"
        W[f"{c}{R['Net income ']}"] = f"={ref('Net income', t)}"
        W[f"{c}{R['D&A ']}"] = f"={ref('D&A', t)}"
        if t >= H or t > 0:
            W[f"{c}{R['Net change in cash']}"] = (
                f"={ref('Net income ', t)}+{ref('D&A ', t)}+{ref('Change in NWC', t)}+{ref('Capex', t)}+{ref('Dividends', t)}")
        W[f"{c}{R['Total net assets']}"] = (
            f"={ref('Cash', t)}+{ref('Net working capital', t)}+{ref('Net PP&E', t)}+{ref('Other net assets (held flat)', t)}")
        W[f"{c}{R['Check (should be 0)']}"] = (
            f"=ROUND({ref('Total net assets', t)}-{ref('Total debt (held flat)', t)}-{ref(EQ, t)},3)")
    for t in range(H + N):
        W.column_dimensions[col(t)].width = 13
        for r in range(4, 4 + len(rows)):
            W[f"{col(t)}{r}"].number_format = "#,##0.0"
    W.column_dimensions["A"].width = 34
    W.freeze_panes = "B3"
    W.cell(3, 1, "Historical cash-flow rows are as reported; history's net change in cash is the model's identity, not the reported figure.").font = Font(italic=True, size=8)

    # ---- DCF ----------------------------------------------------------------------------------
    D = wb.create_sheet("DCF")
    D["A1"] = "DCF on unlevered free cash flow (Model sheet), discounted at WACC; Gordon terminal value"; D["A1"].font = BOLD
    D["A3"] = "Forecast year"; D["A4"] = "Year number"; D["A5"] = "Unlevered FCF"; D["A6"] = "Discount factor"; D["A7"] = "Present value"
    for k in range(N):
        c = get_column_letter(2 + k)
        D[f"{c}3"] = f"F{k + 1}"
        D[f"{c}4"] = k + 1
        D[f"{c}5"] = f"=Model!{col(H + k)}{R['Unlevered free cash flow']}"
        D[f"{c}6"] = f"=1/(1+{wacc_c}/100)^{c}4"
        D[f"{c}7"] = f"={c}5*{c}6"
    last = get_column_letter(1 + N)
    rng = lambda r: f"$B${r}:${last}${r}"  # noqa: E731
    lines = [
        ("PV of forecast flows", f"=SUM({rng(7)})"),
        ("Terminal value", f"={last}5*(1+{tg_c}/100)/({wacc_c}/100-{tg_c}/100)"),
        ("PV of terminal value", f"=B10*{last}6"),
        ("Enterprise value", "=B9+B11"),
        ("Terminal share of EV %", "=B11/B12*100"),
        ("Net debt (latest balance sheet)", f"=Model!{col(H - 1)}{R['Total debt (held flat)']}-Model!{col(H - 1)}{R['Cash']}"),
        ("Equity value", "=B12-B14"),
        (f"Value per share ({g['reporting_currency']})", f"=B15/{sh_c}"),
        (f"Value per share ({g['currency']})", f"=B16*{fx_c}"),
        (f"Price ({g['currency']})", f"={px_c}"),
        ("Upside / downside %", "=(B17/B18-1)*100"),
    ]
    for k, (lab, fml) in enumerate(lines):
        D.cell(9 + k, 1, lab); D.cell(9 + k, 2, fml).number_format = "#,##0.00"
    D["A17"].font = BOLD; D["B17"].font = BOLD
    D["A22"] = f"Value per share ({g['currency']}) by WACC (rows) and terminal growth (columns)"; D["A22"].font = BOLD
    rs = [round(wacc + x, 2) for x in (-1.5, -1, -0.5, 0, 0.5, 1, 1.5)]
    gs = [round(tg + x, 2) for x in (-1, -0.5, 0, 0.5, 1)]
    for j, gv in enumerate(gs):
        D.cell(23, 2 + j, gv).font = BLUE
    for i, rv in enumerate(rs):
        D.cell(24 + i, 1, rv).font = BLUE
        for j in range(len(gs)):
            gc = f"{get_column_letter(2 + j)}$23"
            rc = f"$A{24 + i}"
            D.cell(24 + i, 2 + j, (
                f"=IF({rc}<={gc},\"n/a\",(SUMPRODUCT({rng(5)}/(1+{rc}/100)^{rng(4)})"
                f"+{last}5*(1+{gc}/100)/({rc}/100-{gc}/100)/(1+{rc}/100)^{N}-$B$14)/{sh_c}*{fx_c})"
            )).number_format = "#,##0.00"
    D.column_dimensions["A"].width = 40
    for k in range(max(N, len(gs))):
        D.column_dimensions[get_column_letter(2 + k)].width = 16

    # ---- Historical (raw) and Notes -----------------------------------------------------------
    X = wb.create_sheet("Historical (Yahoo)")
    r0 = 1
    for kind in ("income", "balance", "cashflow"):
        df = yahoo_statement(sym, kind, "annual")
        X.cell(r0, 1, f"{kind} statement, {g['reporting_currency']} millions").font = BOLD
        if df is None:
            r0 += 2; continue
        for j, cc in enumerate(df.columns):
            X.cell(r0 + 1, 2 + j, cc.strftime("%Y-%m-%d")).font = BOLD
        for i, (name, row) in enumerate(df.iterrows()):
            X.cell(r0 + 2 + i, 1, str(name))
            for j, v in enumerate(row):
                if v == v and v is not None:
                    X.cell(r0 + 2 + i, 2 + j, round(float(v) / M, 3))
        r0 += df.shape[0] + 4
    X.column_dimensions["A"].width = 48
    Nn = wb.create_sheet("Notes")
    notes = [
        "Sources: Yahoo Finance annual statements and profile; WACC from TradingAgents v1 wacc (CAPM) unless given.",
        f"Driver defaults: averages of the last three fiscal years (growth capped to -10%..30%). Inputs: {json.dumps(d)}",
        "Simplifications: debt and 'other net assets' held flat; shares flat; no buybacks; interest on prior-year debt.",
        "The balance sheet balances by construction (Model check row = 0). Change any blue cell and Excel recalculates.",
        "Not suited as-is to banks and insurers (no working capital or capex concept): use P/B, ROE and dividend models.",
        *[f"WACC input source — {k}: {v}" for k, v in g["sources"].items()],
        *g["notes"],
    ]
    for k, t in enumerate(notes):
        Nn.cell(1 + k, 1, t).alignment = Alignment(wrap_text=True)
    Nn.column_dimensions["A"].width = 120
    wb.save(path)


def main(argv=None):
    p = argparse.ArgumentParser(description="Driver-based 3-statement model + DCF to Excel.")
    p.add_argument("symbol")
    p.add_argument("--years", type=int, default=5)
    p.add_argument("--growth", help="revenue growth %% per year, comma list (or one value)")
    for k in ("gross-margin", "ebit-margin", "da-pct", "capex-pct", "nwc-pct", "tax", "payout", "interest-rate"):
        p.add_argument(f"--{k}", type=float)
    p.add_argument("--wacc", type=float); p.add_argument("--rf", type=float); p.add_argument("--erp", type=float, default=5.0)
    p.add_argument("--tg", type=float, default=2.5)
    p.add_argument("--out")
    a = p.parse_args(argv)

    g = gather(a.symbol, a.rf, a.erp)
    h = history(a.symbol)
    d = defaults(h)
    for k in ("gross_margin", "ebit_margin", "da_pct", "capex_pct", "nwc_pct", "tax", "payout", "interest_rate"):
        v = getattr(a, k)
        if v is not None:
            d[k] = v
    if any(y["shares"] is None for y in h):
        for y in h:
            y["shares"] = y["shares"] or g["shares"]
        g["notes"].append("Yahoo's statements carry no share count here: EPS uses today's share count for every year")
    if h[-1]["nwc"] is None:
        h[-1]["nwc"] = h[-1]["revenue"] * d["nwc_pct"] / 100
    growth = [d["growth"]] * a.years
    if a.growth:
        gl = [float(x) for x in a.growth.split(",")]
        growth = (gl + [gl[-1]] * a.years)[: a.years]
    wacc = a.wacc if a.wacc is not None else (round(g["wacc"]["wacc_pct"], 2) if g["wacc"] else None)
    if wacc is None:
        raise SystemExit("no WACC: give --wacc, or --rf so it can be computed")
    f = project(h, d, a.years, growth)
    net_debt = h[-1]["debt"] - h[-1]["cash"]
    shares_rep = g["shares"]  # the valuation share count, as in ta_value
    v = dcf_value(f, wacc, a.tg, net_debt, shares_rep, g["fx"])
    # Cross-check with TradingAgents v1's dcf on the same flows (reporting currency).
    v1 = compute("dcf", {"flows": [y["ufcf"] for y in f], "terminal_growth_pct": a.tg, "discount_pct": wacc,
                         "net_debt": net_debt, "shares": shares_rep})
    out = a.out or str(run_dir(a.symbol) / f"model_{a.symbol.replace('.', '_')}.xlsx")
    write_xlsx(out, a.symbol, g, h, f, d, growth, wacc, a.tg)

    cur, rep = g["currency"], g["reporting_currency"]
    print(f"# Financial model: {a.symbol} {g['name'] or ''} ({rep} millions; per share in {cur})\n")
    print("Drivers: " + ", ".join(f"{k} {v}" for k, v in d.items()) + f"; growth by year {growth}; WACC {wacc}%, g {a.tg}%\n")
    print("| Year | Revenue | EBIT | Net income | EPS | Unlevered FCF | BS check |\n|---|---:|---:|---:|---:|---:|---:|")
    for y in h:
        eps = y["net_income"] / y["shares"] if y["net_income"] and y["shares"] else None
        print(f"| {y['period']} A | {y['revenue'] / M:,.0f} | {(y['ebit'] or 0) / M:,.0f} | {(y['net_income'] or 0) / M:,.0f} | "
              f"{'n/a' if eps is None else f'{eps:.2f}'} | | |")
    for y in f:
        print(f"| {y['period']} | {y['revenue'] / M:,.0f} | {y['ebit'] / M:,.0f} | {y['net_income'] / M:,.0f} | "
              f"{y['net_income'] / y['shares']:.2f} | {y['ufcf'] / M:,.0f} | {y['check'] / M:.3f} |")
    print(f"\nEV {fmt(v['ev'])} (terminal {v['terminal_share']:.1f}%), net debt {fmt(net_debt)}, equity {fmt(v['equity'])} {rep}")
    print(f"**Value per share {v['per_share']:,.2f} {cur}** vs price {g['price']} → {(v['per_share'] / g['price'] - 1) * 100:+.1f}%")
    if "error" not in v1:
        diff = abs(v1["per_share"] * g["fx"] - v["per_share"])
        print(f"Cross-check, TradingAgents v1 dcf on the same flows: {v1['per_share'] * g['fx']:,.2f} {cur} "
              f"({'match' if diff < 0.02 else f'differs by {diff:.2f}'})")
    print(f"\nWorkbook (live formulas, blue cells are inputs): {out}")


if __name__ == "__main__":
    main()
