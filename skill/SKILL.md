---
name: trading-agents
description: Stock and company research in the style of TradingAgents (TauricResearch) v0.7.1 and v1, for US, Hong Kong and China A-shares, with no external LLM and no API key. Free data (Yahoo Finance, SEC EDGAR, CNINFO 巨潮, HKEXnews, StockTwits, Polymarket); TradingAgents v1's own compute code for DCF, WACC, beta, risk, indicators and portfolio optimization; comparable-company, scenario and reverse-DCF valuation; a three-statement Excel financial model. Claude plays the four v1 specialists (Equity, Macro, Quant, Risk), runs v1's 16 research methods, and keeps v0.7.1's bull-vs-bear debate, trader and risk-committee flow to reach a Buy/Overweight/Hold/Underweight/Sell rating. Use when the user asks to analyze a stock or company (e.g. "分析一下 NVDA", "茅台值多少钱", "看看腾讯财报", "600519 做个 DCF", "可比公司估值", "搭个财务模型", "多空辩论 TSLA", "should I buy AAPL"), to read filings or earnings, judge the market or a sector, value a company, build a model, assess risk or a portfolio, or invokes /trading-agents.
---

# TradingAgents (Claude plays every role)

Research Desk's copy of the trading-agents skill: the desk runs these scripts in its data and compute
stages. Paths below are relative to the Research Desk folder; the TradingAgents code the scripts need is
bundled in `vendor\` (see `vendor\README.md`).

Two versions of TradingAgents merged, with nothing external but free data:

- **v1 (1.0.2)** gives the four specialists, the 16 research methods and the compute code (DCF, WACC,
  beta, returns/risk, indicators, portfolio risk and optimization), run locally from
  `vendor\tradingagents-1.0.2\compute.mjs` by `scripts\ta_compute.mjs` on Node.
- **v0.7.1** gives the data layer (`vendor\tradingagents-0.7.1`) and the
  decision pipeline: bull vs bear debate → research manager → trader → risk debate → portfolio manager.
- **New here** (v1 has them only behind its paid data or not at all): comparables on Yahoo data,
  scenario and reverse DCF, filings text for A-shares and HK, and a three-statement Excel model.

Read `references/specialists.md` before playing a specialist, `references/methods.md` before running a
method, `references/roles.md` before the debate and decision roles.

## Tools

```powershell
$PY = ".venv\Scripts\python.exe"   # from the Research Desk folder
$S  = "skill\scripts"
```

| Script | Commands |
|---|---|
| `& $PY "$S\ta_data.py"` — data | `bundle SYMBOL` (everything the specialists need, to files) · `profile` · `estimates` · `statement --kind income\|balance\|cashflow [--freq quarterly] [--periods N]` · `income-statement` / `balance-sheet` / `cashflow` (US: SEC as filed) · `insider` · `stock` · `indicators` · `snapshot` · `news` · `global-news` · `stocktwits` · `reddit` · `markets [--groups us,sectors,cn,hk,global]` · `filings SYMBOL` · `filing-text URL --section mdna\|risk\|business\|index [--part N] [--find 词]` · `macro` (FRED key) · `polymarket` · `bars` |
| `& $PY "$S\ta_value.py"` — valuation and quant | `inputs` · `dcf --stages 5:8,5:4 --tg 2.5 [--discount\|--rf\|--erp\|--beta\|--base-fcf\|--flows]` · `reverse` · `comps --peers A,B,C` · `scenarios --cases f.json` · `risk` · `compare A,B,C` · `portfolio A:0.5,B:0.5 [--optimize min_variance\|max_sharpe\|risk_parity]` · `indicators [--names rsi,macd,sma:50:200,...]` |
| `& $PY "$S\ta_model.py" SYMBOL` — model | three-statement + DCF Excel workbook with live formulas; `--growth 8,7,6,5,4 --ebit-margin --capex-pct --nwc-pct --wacc --tg ...` |
| `node "$S\ta_compute.mjs" <cmd> <json>` | the raw v1 functions: `wacc dcf scenarios risk beta portfolio optimize indicators correlate calc` |

`--date YYYY-MM-DD` on `ta_data.py` serves nothing after that date (v0.7.1 rule). Valuation, profiles
and estimates are present-day only. Outputs go to `~\.tradingagents\skill_runs\SYMBOL\DATE\`.

**Symbols (Yahoo):** `AAPL` · `0700.HK` · `600519.SS` (Shanghai) · `000858.SZ` (Shenzhen) · `.BJ` ·
`BTC-USD` · indices `^GSPC ^HSI 000001.SS`. Map a Chinese name to its code and say which you used.
Benchmarks: SPY (US), ^HSI (HK), 510300.SS CSI 300 ETF (A-shares; Yahoo has no history for 000300.SS).

**Market differences to respect:**
- US: SEC statements as filed, 10-K/10-Q text, consensus and StockTwits are richest.
- HK: HKEXnews annual/interim report PDFs; many HK companies report in CNY or USD while trading in HKD —
  the valuation scripts convert at Yahoo's FX rate and say so.
- A-shares: CNINFO 年报/半年报/季报 PDFs; Yahoo statements; consensus and social data are thin;
  **no free CNY risk-free rate — pass `--rf`** (current China 10-year government bond yield, from news
  or the user) and name its source.

## Choosing the mode

1. **A method** — when the user asks for one thing: 财报研读 (earnings-review, filing-review),
   估值 (dcf-valuation, relative-valuation, scenario-analysis), 财务模型 (financial-model),
   市场判断 (market-brief, macro-outlook, sector-review, technical-analysis), comparison, risk,
   portfolio, snapshot, earnings preview, thesis review. Run that method from `methods.md`; play the
   specialist it belongs to. Don't run the whole debate unless asked.
2. **Full analysis / decision** — when the user asks for a view, a rating, "该不该买", "全面分析",
   "多空辩论", or a trading plan. Run the pipeline below.

## Decision pipeline

**0. Set up.** Ticker, date (default today), horizon (default 6–12 months), the user's position if
any, debate rounds (default 1 bull + 1 bear) and risk rounds (default 1 each). Answer in the user's
language. Ask only if the ticker is ambiguous or a needed input (e.g. CNY risk-free rate) is missing
and can't be found.

**1. Data.** `ta_data.py bundle SYMBOL` once (prices and indicators, statements, profile, estimates,
news, social). Fetch the rest as each specialist needs it.

**2. Specialists** (`specialists.md`; the v0.7.1 analyst standards in `roles.md` §1–4 apply), each
report saved to the run folder:
- `report_equity.md` — business, results (statements + filing MD&A), valuation: `ta_value.py inputs`,
  `dcf`, `reverse`, `comps`, and `scenarios` (bull/base/bear). Ends with a valuation table.
- `report_quant.md` — trend, momentum, levels (`indicators`, `snapshot`), returns/risk vs benchmark,
  sentiment and positioning (band, score 0–10, confidence).
- `report_macro.md` — the backdrop that bears on this company (`markets`, news, rates, FX, policy).
- `report_risk.md` — price, balance-sheet and event risks, each with what would show it early.

**3. Investment debate** — Bull opens, Bear replies, N rounds (`roles.md` §5–6) → `debate_investment.md`.
**4. Research Manager** (§7) → `plan_research.md` with a rating.
**5. Trader** (§8) → `plan_trader.md`: action, entry and stop as absolute prices (snapshot, ATR), sizing.
**6. Risk debate** — Aggressive → Conservative → Neutral, M rounds (§9–11) → `debate_risk.md`.
**7. Thesis check** — when the view is strong or the evidence mixed, run thesis-review (pre-mortem,
variant perception vs consensus and the reverse DCF) before the decision.
**8. Portfolio Manager** (§12) → `decision.md`: rating, executive summary, thesis, what would change it.
**9. Report** → `complete_report.md` (decision first, then specialists, debates, valuation tables).
In chat: rating and horizon, 3–5 line summary, fair-value range (DCF / comps / scenarios vs price),
trader levels, main bull and bear points, data gaps, report path; then a one-line reminder that this
is research, not investment advice.

## Discipline

One mind plays every role, so guard against the pipeline collapsing into one opinion:

- **Stay in lane.** Each role uses only its inputs and tools. Specialists describe and measure; debaters
  argue; managers judge. Don't form the final view before step 4.
- **Real rebuttals.** A debate turn that doesn't answer the opponent's specific claims is rewritten.
- **Judge on merits.** Conflict alone is not a reason for Hold; weigh evidence, not speaking order.
- **Numbers.** Every figure comes from a tool output or an exact computation (`calc`, Python), with its
  period, source and date. Exact prices from `snapshot`. Missing data is said to be missing — never
  estimated or filled in.
- **Valuation honesty.** State every assumption with its source; show the sensitivity grid and the
  terminal share; prefer a range to a point; check WACC and growth for sense (a regression beta with low
  R² falls back to 1.0 — say so). The financial model's defaults are three-year averages: challenge them
  against the filings and consensus before relying on them.
- **Keep chat short while working** (one line per stage); long text goes in the files.
