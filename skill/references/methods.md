# Research methods (TradingAgents v1's 16 built-in skills)

Rewritten from `specs/skills/*/SKILL.md` of TradingAgents v1.0.2 for this skill's free tools. Each method
says what a good answer looks like, the commands that feed it, and what the free data cannot give.
Commands use `$PY` and `$S` as defined in `specialists.md`. Save outputs in the run folder
(`~\.tradingagents\skill_runs\SYMBOL\DATE\`); `ta_value.py` and `ta_model.py` save there themselves.

| v1 tool | Here |
|---|---|
| quote, profile | `ta_data.py profile` (Yahoo, today) · `snapshot` for a past date |
| price_history | `ta_data.py stock` · `bars --out f.json` |
| statements | `ta_data.py statement --kind ... [--freq quarterly]` (Yahoo, all markets) · `income-statement/balance-sheet/cashflow` (SEC as filed, US) |
| filings, filing_section | `ta_data.py filings` + `filing-text URL --section mdna|risk|business|index --part N --find X` |
| estimates | `ta_data.py estimates` |
| comps | `ta_value.py comps --peers` |
| dcf | `ta_value.py dcf` (v1 dcf + wacc) · `reverse` · `ta_model.py` |
| returns_risk, beta | `ta_value.py risk` · `compare` |
| technicals, indicators | `ta_value.py indicators` (v1) · `ta_data.py indicators/snapshot` (stockstats) |
| portfolio_risk, optimize_portfolio | `ta_value.py portfolio [--optimize]` |
| calc | `node $S\ta_compute.mjs calc` with `{"expression": "...", "values": {...}}` |
| markets, macro_series | `ta_data.py markets` · `macro` (FRED key) · `global-news` |
| prediction_markets | `ta_data.py polymarket` |
| news, article | `ta_data.py news` (Yahoo headlines; no per-article sentiment annotations) |
| ownership | `ta_data.py insider` · `profile` (insider / institutional %) |
| screen | not available free — choose peers yourself and give the reason |
| recall_memory, record_decision | the run folders of earlier analyses, if any |

---

## Companies

### company-snapshot — a quick picture of one stock
Good when the pieces fit and each figure carries its date: what the company is (sector, size), where
the price stands and how it moved, how the market values it, what analysts expect, what comes next.
**Run:** `profile`, `estimates`, `ta_value.py risk` (1 and 3-month moves, volatility), `news`.
A reason for a move comes only from a headline that states it, cited; otherwise "cause unreported".
For a view rather than a picture, use full-analysis.

### earnings-preview — what the next report needs to show
Expectations and the recent record side by side. **Run:** `estimates` (next date, EPS and revenue
consensus, revisions, targets; Yahoo's `earnings_history` adds past surprises where covered), the last
four quarters from `statement --kind income --freq quarterly` (revenue, gross margin, operating income,
EPS vs a year earlier, growth computed exactly), `ta_value.py risk --days 100` (move into the report),
`news` (guidance, products, demand). What the report needs to show is an inference, marked as one. No
options-implied move is available.

### earnings-review — what the latest quarter showed and why
Numbers and drivers together: the change against the year before, and management's own account.
**Run:** `filings` (latest 10-Q/10-K, 季报/半年报/年报, interim report), `statement` for that period and the
year-earlier one (revenue, margins, EPS, operating cash flow, capex, FCF; changes computed), then
`filing-text --section mdna` part by part for drivers, guidance and named risks — quote management's words.
`estimates` for the current consensus, `news` for how results were received. Beat/miss only from a news
item that states it (or Yahoo's surprise table where it covers the quarter).

### filing-review — what a company discloses and what changed
Each point rests on the text, quoted or closely paraphrased and cited (form, period, filing date, URL).
**Run:** `filings`; take the latest filing the question needs and the same form a year earlier;
`filing-text --section risk` and `--section mdna` on both, part by part. Report risks added, removed or
reworded with new weight; changes in what drives results, guidance and liquidity. Name the sections and
parts read: a part left unread is a gap in the comparison, not evidence nothing changed. Chinese reports:
the risk discussion usually sits in 管理层讨论与分析 under 可能面对的风险 — use `--find 风险`.

### full-analysis — one company from every discipline, weighed into a view
This is the **decision pipeline** in SKILL.md: the four specialists, the bull/bear debate, research
manager, trader, risk debate, portfolio manager. The answer reads as a research report: investment
summary, business and results, valuation (dcf + comps + scenario-analysis), the risks that would change
the view, macro and market context, each resting on cited evidence; what was missing is part of it.
When the evidence is mixed or the view strong, run thesis-review before the final call. A rating means
something only with its horizon.

## Valuation

### dcf-valuation — intrinsic value from discounted cash flow
The assumptions are the substance: each with its value and where it came from, so the reader can change
one in their head and see what follows. **Run:** `ta_value.py inputs SYMBOL` (market cap, debt, cash,
shares, base FCF — TTM where quarters exist — beta vs benchmark over 2 years, Blume-adjusted, risk-free,
WACC via v1), then `ta_value.py dcf SYMBOL --stages Y:G,Y:G --tg T` with stages grounded in recent
growth (`inputs` history, `estimates`). Then `ta_value.py reverse` for what the price implies.
- Risk-free: automatic for USD/HKD (US 10-year). For CNY and others **give `--rf`** — the current 10-year
  government bond yield, found in news or stated by the user; say where it came from.
- ERP 4–6% (default 5). Cost of debt: interest over debt, or risk-free + spread.
- Terminal growth at or below long-run nominal growth (2–3%; lower for low-growth economies).
- If beta's regression is unusable (low R²) the tool uses 1.0 and says so; judge whether a sector beta or
  `--discount` fits better. Sanity-check WACC (developed-market large caps usually 6–10%).
- Read the sensitivity grid and the terminal share of EV: a DCF is a range under its assumptions, not a
  price target. Negative FCF needs explicit `--flows`, justified or flagged.
- For a fuller model (three statements, drivers by year, Excel to hand to someone): `ta_model.py`.

### relative-valuation — priced against comparable companies
Peers chosen for a reason the reader can judge, multiples that fit the business, gaps explained.
**Run:** `profile` (sub-industry, size), choose 3–8 peers of the same sub-industry and comparable size
(no screener: name them and the reason), `ta_value.py comps SYMBOL --peers ...`; peers' growth and
margins (in the comps table, `profile`, `statement`) explain part of a gap — a higher multiple can be
earned by faster growth. Earnings multiples for profitable firms, sales for loss-makers, book for
financials. Values at the median say where the company sits in its group, not what the group is worth.

### scenario-analysis — the range a view lives in
Bull, base and bear, each resting on a few drivers that genuinely differ (growth, margins, the
multiple, rates, an event's outcome). Base = what the evidence supports most; bull and bear = plausible
changes in those drivers, not extremes. **Run:** write a cases JSON and `ta_value.py scenarios SYMBOL
--cases file.json`. A case is a DCF (`stages`, `terminal_growth_pct`, optional `discount_pct`,
`base_fcf`, or `flows`) or a multiple (`{"multiple": 20, "metric": "forward_eps"|"trailing_eps"|"book"|
"ebitda"|"revenue"}`), each with an optional `probability` (all summing to 1 gives a weighted value).
The skew between cases often says more than the base. Probabilities only when the evidence supports
them. Each case names the signs that would show it unfolding (a margin print, guidance, a rate decision).

```json
[{"name": "bear", "probability": 0.25, "stages": [{"years": 5, "growth_pct": -2}, {"years": 5, "growth_pct": 2}], "terminal_growth_pct": 1.5},
 {"name": "base", "probability": 0.5, "stages": [{"years": 5, "growth_pct": 5}, {"years": 5, "growth_pct": 3}], "terminal_growth_pct": 2},
 {"name": "bull", "probability": 0.25, "stages": [{"years": 5, "growth_pct": 10}, {"years": 5, "growth_pct": 5}], "terminal_growth_pct": 2.5},
 {"name": "peer P/E", "multiple": 20, "metric": "forward_eps"}]
```

### financial-model (added; not in v1) — a driver-based three-statement model
`ta_model.py SYMBOL [--growth 8,7,6,5,4] [--ebit-margin X] [--gross-margin X] [--da-pct X] [--capex-pct X]
[--nwc-pct X] [--tax X] [--payout X] [--wacc X | --rf X] [--tg X]` writes an Excel workbook with live
formulas: Assumptions (blue inputs: drivers per year, WACC, g, FX, price, shares), Model (income
statement, cash flow, balance sheet linked; check row = 0), DCF on unlevered FCF with a WACC × g grid,
raw Yahoo history, notes. Defaults are three-year averages — challenge each one against the filings and
consensus, then rerun with explicit drivers. The script cross-checks its DCF against v1's dcf.
Not suited as-is to banks and insurers.

## Markets

### market-brief — what moved in the latest session and why
Largest moves first, each with its reason. **Run:** `ta_data.py markets` (indices, yields, FX,
commodities, US sector ETFs, A-share and HK indices), `global-news`, `news SYMBOL` for the two or three
largest movers. No free gainers/losers list. The session date goes with the figures; during a session
the move is "so far". A cause comes from a news item, cited; otherwise unreported.

### macro-outlook — the economy and what markets expect of it
Each figure with its period and when it became known; market-implied expectations beside the data
they anticipate. **Run:** `markets` (yields and curve slope from ^IRX/^FVX/^TNX/^TYX, dollar, VIX,
commodities), `macro cpi|core_pce|unemployment|fed_funds_rate|yield_curve|real_gdp` (FRED key) or news
for releases, `polymarket "Fed rate cut"`, `global-news`. The outlook is an inference, marked as one,
with the releases ahead that would confirm or change it. For China/HK: indices, USD/CNY, and policy news.

### sector-review — one sector against the market
Price performance, fundamentals and valuation kept apart, then read together (a sector can rally on
rising multiples while earnings stall). **Run (US):** `ta_value.py compare XLK,SPY` (or the sector's
ETF), `ta_value.py indicators XLK --names sma:50:200,rsi`, `markets --groups sectors` for the latest
ranking, then the leaders: `profile` and `comps` for 3–5 of its largest companies. **A-shares / HK:**
use a sector ETF where one exists on Yahoo, or a basket of the leaders through `compare`. An ETF's
largest holdings drive much of its return. No free screener ranks a sector by fundamentals.

### performance-comparison — instruments side by side
Like with like: same dates, windows and measures for every instrument. **Run:** `ta_value.py compare
A,B,C --bench SPY` (returns over windows, volatility, drawdown, Sharpe, beta — v1 code on shared dates),
plus `profile`/`statement` for companies. A missing figure is said in its place; the period goes with the
figures (a ranking can reverse over another window). Cheapness against an industry is relative-valuation.

### technical-analysis — how the price has behaved
Indicators that measure different things weighed together, each explained by its definition.
**Run:** `ta_value.py indicators SYMBOL --names rsi,macd,sma:50:200,bollinger,atr,adx,stochastic`
(v1: latest values, window facts, dated crossings), `ta_data.py snapshot` (exact levels), `stock` for
highs/lows and turning levels, `ta_value.py risk` for scale. Indicators describe what happened;
agreement between trend, momentum and volume weighs more than any one reading. RSI 70/30 means most
beside the trend. A level is a price where trading turned before, stated with its dates. A crossing is an
event on a date, not a signal. What the price does next is an inference, marked as one.

## Risk

### risk-assessment — what could go wrong with holding it
Fit the instrument; separate price risk, balance-sheet risk and event risk (ETFs, futures, crypto have no
balance sheet). **Run:** `ta_value.py risk SYMBOL` (volatility 20d vs year, deepest drawdown with dates
and recovery, VaR and expected shortfall, Sortino, Calmar, beta with its standard error),
`statement --kind balance` and `cashflow` (debt vs cash, interest cover, FCF, and their change),
`estimates` (next earnings date), `filing-text --section risk`, `news`. Historical measures describe
their window, not the future. Portfolio context: portfolio-review.

### portfolio-review — holdings as one position
Shows where the risk actually sits. **Run:** `ta_value.py portfolio A:w,B:w,... --bench SPY` (weights by
value; share counts × `profile` price, computed): volatility, drawdown, VaR/ES, correlations, each
holding's share of variance, effective number of holdings by weight and by risk, beta. Alternatives:
`--optimize min_variance|risk_parity|max_sharpe [--max-weight 0.4]` — min-variance and risk parity rest
on the covariance alone; max-Sharpe also on noisy mean returns: analysis of the window, not advice.
Holdings in different markets share fewer dates; a short history shortens the window for all.

### thesis-review — test a view by arguing the other side
- **Devil's advocate:** play the specialist whose discipline the thesis leans on most, build the
  strongest case against it from the same evidence, reaching its view independently.
- **Pre-mortem:** a year later the position has lost a third of its value — what most likely happened?
- **Variant perception:** what the consensus believes (`estimates`, ratings, targets, what the price
  implies via `ta_value.py reverse`) and where the thesis differs; agreeing with consensus is no edge.
- End with the thesis-breaking risks: the few developments that would make the view wrong, how likely,
  what would show them early. Weigh honestly: a point conceded, a point answered, a point unsettled.
