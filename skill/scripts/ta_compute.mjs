// TradingAgents v1 compute functions, run locally: no model, no key, no network.
//
// Imports TradingAgents v1.0.2's compute functions, bundled with Research Desk in
// vendor/tradingagents-1.0.2/compute.mjs (TA_V1 = a TradingAgents v1 checkout uses its dist/compute instead), and
// runs one of them on JSON input, printing JSON. Usually called by ta_value.py, which fetches the data.
//
//   node ta_compute.mjs <command> <input.json | ->
//
// Commands and their input (rates in percent a year: 9 is 9%):
//   wacc       {risk_free_pct, beta, equity_risk_premium_pct, cost_of_debt_pct, tax_rate_pct, equity_value, debt_value}
//   dcf        {flows? | base + stages:[{years, growth_pct}], terminal_growth_pct, discount_pct, net_debt,
//               shares?, market_cap?, mid_year?, grid?:{discount_pcts, growth_pcts}}
//              (grid defaults to discount ±1 and terminal growth ±0.5, as the v1 dcf tool does)
//   scenarios  {cases:[{name, probability?, ...dcf input}]}   one dcf per case, then the spread between them
//   risk       {series:{label, dates, values, perYear}, risk_free_pct?}
//   beta       {asset: series, benchmark: series, risk_free_pct?}
//   portfolio  {holdings:[{series, weight}], benchmark?: series, risk_free_pct?}
//   optimize   {series:[series], method: min_variance|max_sharpe|risk_parity, max_weight?, risk_free_pct?}
//   indicators {bars:{dates, highs, lows, closes}, requests:[{name, periods?}], from?}
//              names: sma ema rsi macd bollinger atr adx stochastic roc
//   correlate  {series:[{label, dates?, values}], of: returns|levels}
//   calc       {expression, values:{name: number | number[]}}

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const V1 = process.env.TA_V1;
const BUNDLE = new URL("../../vendor/tradingagents-1.0.2/compute.mjs", import.meta.url);
const load = (name) =>
  import(V1 ? pathToFileURL(join(V1, "dist", "compute", `${name}.js`)).href : BUNDLE.href);

const [command, source = "-"] = process.argv.slice(2);
if (!command) {
  console.error("usage: node ta_compute.mjs <command> <input.json | ->");
  process.exit(2);
}
const raw = source === "-" ? readFileSync(0, "utf8") : readFileSync(source, "utf8");
const input = JSON.parse(raw.replace(/^\uFEFF/, ""));

const round = (x, d = 2) => (x === null || x === undefined ? x : Math.round(x * 10 ** d) / 10 ** d);

function withGrid(inp) {
  if (inp.grid) return inp;
  const r = inp.discount_pct;
  const g = inp.terminal_growth_pct;
  return {
    ...inp,
    grid: {
      discount_pcts: [r - 1, r, r + 1].map((x) => Number(x.toFixed(2))),
      growth_pcts: [g - 0.5, g, g + 0.5].map((x) => Number(x.toFixed(2))),
    },
  };
}

async function run() {
  switch (command) {
    case "wacc": {
      const { waccOf } = await load("valuation");
      return waccOf(input);
    }
    case "dcf": {
      const { dcfOf } = await load("valuation");
      return dcfOf(withGrid(input));
    }
    case "scenarios": {
      // v1 has scenario analysis only as a method (a prompt); the arithmetic here is one v1 dcf per case.
      const { dcfOf } = await load("valuation");
      const cases = input.cases.map((one) => {
        const { name, probability, ...rest } = one;
        const result = dcfOf({ ...rest, grid: undefined });
        return { name, probability: probability ?? null, inputs: rest, result };
      });
      const ok = cases.filter((c) => !("error" in c.result));
      const per = ok.every((c) => c.result.per_share !== null);
      const pick = (c) => (per ? c.result.per_share : c.result.equity_value);
      const values = ok.map(pick);
      const base = ok.find((c) => /base/i.test(c.name)) ?? ok[Math.floor(ok.length / 2)];
      const probs = ok.map((c) => c.probability);
      const weighted =
        probs.every((p) => typeof p === "number") && Math.abs(probs.reduce((a, b) => a + b, 0) - 1) < 0.011
          ? ok.reduce((sum, c) => sum + pick(c) * c.probability, 0)
          : null;
      const price = input.price ?? null;
      return {
        measure: per ? "value per share" : "equity value",
        cases: cases.map((c) =>
          "error" in c.result
            ? { name: c.name, error: c.result.error }
            : {
                name: c.name,
                probability: c.probability,
                value: pick(c),
                vs_price_pct: per && price ? round((pick(c) / price - 1) * 100, 1) : null,
                vs_market_cap_pct: c.result.vs_market_cap_pct,
                enterprise_value: c.result.enterprise_value,
                terminal_share_pct: c.result.terminal_share_pct,
                notes: c.result.notes,
              },
        ),
        range: values.length ? { low: Math.min(...values), high: Math.max(...values) } : null,
        skew:
          base && values.length >= 3
            ? {
                upside_from_base: round(Math.max(...values) - pick(base)),
                downside_from_base: round(pick(base) - Math.min(...values)),
              }
            : null,
        probability_weighted: weighted === null ? null : round(weighted),
        notes:
          weighted === null
            ? ["no probability-weighted value: give every case a probability, summing to 1"]
            : [],
      };
    }
    case "risk": {
      const { riskOf } = await load("risk");
      return riskOf(input.series, input.risk_free_pct ?? 0);
    }
    case "beta": {
      const { relativeOf } = await load("risk");
      return relativeOf(input.asset, input.benchmark, input.risk_free_pct ?? 0);
    }
    case "portfolio": {
      const { portfolioRiskOf } = await load("portfolio");
      return portfolioRiskOf(input.holdings, {
        ...(input.benchmark ? { benchmark: input.benchmark } : {}),
        riskFreePct: input.risk_free_pct ?? 0,
      });
    }
    case "optimize": {
      const { optimizeOf } = await load("optimize");
      return optimizeOf(input.series, {
        method: input.method ?? "min_variance",
        ...(input.max_weight ? { maxWeight: input.max_weight } : {}),
        riskFreePct: input.risk_free_pct ?? 0,
      });
    }
    case "indicators": {
      const { indicatorsOf } = await load("indicators");
      const from = input.from ?? Math.max(0, input.bars.dates.length - 63);
      const { results } = indicatorsOf(input.bars, input.requests, from);
      return { from: input.bars.dates[from], to: input.bars.dates.at(-1), results };
    }
    case "correlate": {
      const { correlate } = await load("correlation");
      return correlate(input.series, input.of ?? "returns");
    }
    case "calc": {
      const { evaluate } = await load("expression");
      return evaluate(input.expression, input.values ?? {});
    }
    default:
      return { error: `unknown command ${command}` };
  }
}

const out = await run();
process.stdout.write(`${JSON.stringify(out, null, 2)}\n`);
process.exit(out && typeof out === "object" && "error" in out ? 1 : 0);
