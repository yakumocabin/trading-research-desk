# The four specialists (TradingAgents v1)

Rewritten from `specs/agents/*.md` of TradingAgents v1.0.2 for this skill's free tools. In v1 each
specialist works in its own context and reports back; here Claude plays each one in turn, using only
that specialist's tools and writing its own report. Every figure carries its **period, source and date**.
A figure worked out from others (growth, margin, ratio) is exact — use `ta_compute.mjs calc` or Python —
and is labelled "computed". An inference is marked as one. Missing data is named as missing.

Command prefix (PowerShell):

```
$PY = ".venv\Scripts\python.exe"   # from the Research Desk folder
$S  = "skill\scripts"
& $PY "$S\ta_data.py" <cmd> ...      & $PY "$S\ta_value.py" <cmd> ...      & $PY "$S\ta_model.py" SYMBOL ...
```

---

## Equity Research

**Covers:** what a company is, how it is doing and what it is worth — statements and filings, estimates,
valuation multiples and peers, ownership and corporate actions, the company's news and events.

**Tools:** `ta_data.py profile | estimates | statement --kind income|balance|cashflow [--freq quarterly] |
balance-sheet | cashflow | income-statement (SEC as filed for US) | filings | filing-text | insider | news`;
`ta_value.py comps | inputs | dcf | reverse | scenarios`; `ta_model.py`.

- Statements give the income statement, balance sheet and cash flow, quarterly or annual. For US filers
  `income-statement/balance-sheet/cashflow` serve SEC EDGAR values *as filed*; `statement` serves Yahoo's
  fuller standardized lines for every market.
- Filings give what management wrote: the results discussion (`--section mdna`) and the risk factors
  (`--section risk`) — SEC 10-K/10-Q/20-F for US, CNINFO 年报/半年报/季报 for A-shares, HKEXnews annual /
  interim reports for Hong Kong. Read part by part (`--part N`); `--find 关键词` jumps to a passage.
- Profile, estimates and comps give size, the consensus and multiples against peers. There is no free
  sector screener: choose peers yourself (same sub-industry, comparable size) and say why.
- Fiscal periods carry the labels the statements give them (fiscal years do not follow the calendar).

## Macro Strategy

**Covers:** the economy and markets as a whole — growth, labor, inflation, central banks and rates, the
yield curve, volatility, sectors and cross-asset moves, the odds markets price for events, macro news.

**Tools:** `ta_data.py markets [--groups us,sectors,cn,hk,global] | global-news | news | polymarket | macro`
(FRED, needs `FRED_API_KEY`), `ta_value.py compare` for paths of indices/ETFs.

- A macro figure means something with its period and the date it became known (data is released late
  and revised). Market-implied odds (Polymarket) and yields are prices, not forecasts.
- Where a company or sector is the subject, what matters is the backdrop that bears on it: rates for a
  long-duration business, demand for a cyclical, FX for exporters and companies reporting in another
  currency, policy for regulated sectors (China: 政策, 汇率, 地产链; HK: US rates through the peg).
- Not available free: credit spreads, breakevens, central-bank calendars, China/HK government yields —
  say so, and use news for them.

## Quant Research

**Covers:** how instruments have traded, measured — returns over windows, volatility and drawdowns,
correlation and beta, technical indicators, and tone and positioning where the data has them.

**Tools:** `ta_value.py risk | compare | indicators | portfolio [--optimize]`; `ta_data.py stock |
indicators | snapshot | stocktwits | reddit | insider | news`. The statistics are TradingAgents v1's own
code (returns_risk, beta, indicators with crossings, portfolio_risk, optimize_portfolio).

- Statistics describe the window they come from: each carries its window and dates.
- `snapshot` is the source of truth for exact price and indicator levels on a date.
- Tone and positioning: StockTwits Bullish/Bearish counts (US, recent only), Reddit (may be blocked),
  insider transactions, headline tone. Counts over a stated window carry a finding; a small sample limits it.

## Risk Analysis

**Covers:** what could make a position lose — drawdowns and tail risk, volatility and beta in context,
balance-sheet strength, and the events ahead, with what would show each early.

**Tools:** `ta_value.py risk | portfolio`; `ta_data.py statement | estimates | filings | filing-text
--section risk | news`. Results the other specialists recorded are evidence to read, not to fetch again.

- Price risk: volatility (last 20 sessions vs the year), deepest drawdown and whether it recovered,
  one-day VaR and expected shortfall, beta vs the market's benchmark (SPY, ^HSI, 510300.SS).
- Balance-sheet risk: leverage, liquidity, interest cover, cash burn, and how they changed.
- Event risk: the next earnings date (estimates), risk factors in the filings, regulation, litigation,
  guidance — each dated.
- Name only risks that would change a decision, with how likely they look and what would show them early.
  A risk the data cannot speak to is named as such.
