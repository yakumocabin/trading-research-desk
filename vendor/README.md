# Bundled third-party code

Research Desk's data and compute stages run the scripts in `skill\scripts`, which need parts of
[TradingAgents](https://github.com/TauricResearch/TradingAgents) by Tauric Research. Those parts are
bundled here so the desk runs without a separate TradingAgents checkout. Both are under the Apache
License 2.0; each folder keeps its `LICENSE`.

| Folder | What | Source |
|---|---|---|
| `tradingagents-0.7.1` | The Python data layer: `tradingagents/__init__.py`, `tradingagents/default_config.py` and `tradingagents/dataflows/` (Yahoo Finance, SEC EDGAR, FRED, Polymarket, StockTwits, Reddit). Copied unmodified. | tag `v0.7.1`, commit `c4544913a14ed3df5f1ed7b9e8483270ce20682a` |
| `tradingagents-1.0.2` | The compute functions (`waccOf`, `dcfOf`, `riskOf`, `relativeOf`, `portfolioRiskOf`, `optimizeOf`, `indicatorsOf`, `correlate`, `evaluate`) from the compiled `dist/compute` modules, bundled into one ES module, `compute.mjs`. | tag `v1.0.2`, commit `647ae8b7dde9571767a466cae08fe4290ef58f22` |

The data layer needs only the packages in `requirements.txt` (pandas, yfinance, stockstats and a few
more), not TradingAgents' LLM frameworks. `compute.mjs` needs Node.js and nothing else.

To rebuild `compute.mjs`: in a TradingAgents v1.0.2 checkout run `npm ci` and `npm run build`, write an
entry file that re-exports the nine functions above from `dist/compute/*.js`, and bundle it with the Bun
the project ships (`node_modules/@oven/bun-windows-x64/bin/bun.exe` on Windows):

```
bun build entry.mjs --target=node --format=esm --outfile=compute.mjs
```

The bundle holds the modules named in its `// ../TradingAgents-v1/dist/...` comments. Run with the same
inputs, it gives the same output as the original `dist/compute` modules for every command of
`skill\scripts\ta_compute.mjs`.
