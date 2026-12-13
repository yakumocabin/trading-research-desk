// ../TradingAgents-v1/dist/compute/series.js
function align(series) {
  for (const one of series) {
    if (one.dates && one.dates.length !== one.values.length) {
      return {
        error: `${one.label} has ${one.dates.length} dates and ${one.values.length} values; give one date per value`
      };
    }
  }
  const undated = series.find((one) => !one.dates);
  if (undated && series.some((one) => one.dates)) {
    return { error: `give dates for every series or for none: ${undated.label} has none` };
  }
  return undated ? byPosition(series) : byDate(series);
}
function simpleReturns(values) {
  return values.slice(1).map((value, i) => value / values[i] - 1);
}
function byDate(series) {
  const maps = series.map((one) => {
    const map = new Map;
    one.values.forEach((value, i) => {
      if (value !== null && Number.isFinite(value))
        map.set(one.dates[i], value);
    });
    return map;
  });
  const [first, ...rest] = maps;
  const dates = [...first?.keys() ?? []].filter((date) => rest.every((map) => map.has(date))).sort();
  return { columns: maps.map((map) => dates.map((date) => map.get(date))), dates };
}
function byPosition(series) {
  const lengths = new Set(series.map((one) => one.values.length));
  if (lengths.size > 1) {
    const counts = series.map((one) => `${one.label} has ${one.values.length}`).join(", ");
    return { error: `series without dates must have as many values each: ${counts}` };
  }
  const gap = series.find((one) => one.values.some((value) => value === null || !Number.isFinite(value)));
  if (gap)
    return { error: `${gap.label} has missing values; give dates so they can be left out` };
  return { columns: series.map((one) => one.values) };
}
function round(value, digits = 2) {
  return Number(value.toFixed(digits));
}

// ../TradingAgents-v1/dist/compute/valuation.js
function waccOf(inputs) {
  const { equity_value: equity, debt_value: debt } = inputs;
  if (!(equity > 0) || debt < 0)
    return { error: "the equity value must be positive and the debt value not negative" };
  const costOfEquity = inputs.risk_free_pct + inputs.beta * inputs.equity_risk_premium_pct;
  const afterTax = inputs.cost_of_debt_pct * (1 - inputs.tax_rate_pct / 100);
  const equityWeight = equity / (equity + debt);
  return {
    cost_of_equity_pct: round(costOfEquity),
    after_tax_cost_of_debt_pct: round(afterTax),
    equity_weight: round(equityWeight, 4),
    debt_weight: round(1 - equityWeight, 4),
    wacc_pct: round(equityWeight * costOfEquity + (1 - equityWeight) * afterTax, 4)
  };
}
var TERMINAL_HEAVY = 75;
function dcfOf(inputs) {
  const flows = projected(inputs);
  if ("error" in flows)
    return flows;
  const checked = rates(inputs.discount_pct, inputs.terminal_growth_pct);
  if (checked)
    return { error: checked };
  const core = value(flows, inputs.discount_pct, inputs.terminal_growth_pct, inputs.net_debt, inputs.mid_year);
  const notes = [];
  const terminalShare = core.present_value_of_terminal / core.enterprise_value * 100;
  if (terminalShare > TERMINAL_HEAVY) {
    notes.push(`the terminal value is ${terminalShare.toFixed(0)}% of the enterprise value: the result rests mostly on the terminal growth and discount rates`);
  }
  if (core.equity_value <= 0)
    notes.push("the enterprise value does not cover the net debt: the equity value is not positive");
  const grid = inputs.grid ? {
    discount_pcts: inputs.grid.discount_pcts,
    growth_pcts: inputs.grid.growth_pcts,
    equity_values: inputs.grid.discount_pcts.map((r) => inputs.grid?.growth_pcts.map((g) => rates(r, g) ? null : round(value(flows, r, g, inputs.net_debt, inputs.mid_year).equity_value, 0)) ?? [])
  } : null;
  return {
    flows: core.flows,
    present_value_of_flows: round(core.present_value_of_flows, 0),
    terminal_value: round(core.terminal_value, 0),
    present_value_of_terminal: round(core.present_value_of_terminal, 0),
    enterprise_value: round(core.enterprise_value, 0),
    terminal_share_pct: round(terminalShare, 1),
    equity_value: round(core.equity_value, 0),
    per_share: inputs.shares && inputs.shares > 0 ? round(core.equity_value / inputs.shares) : null,
    vs_market_cap_pct: inputs.market_cap && inputs.market_cap > 0 ? round((core.equity_value / inputs.market_cap - 1) * 100, 1) : null,
    grid,
    notes
  };
}
function rates(discount, growth) {
  if (discount < 1)
    return `a discount rate of ${discount}% is below 1%: rates are in percent (9 is 9%)`;
  if (growth >= discount)
    return `the terminal growth rate (${growth}%) must be below the discount rate (${discount}%)`;
  return;
}
function projected(inputs) {
  if (inputs.flows?.length)
    return inputs.flows;
  const { base, stages } = inputs;
  if (base === undefined || !stages?.length)
    return { error: "give the flows, or a base flow and growth stages" };
  if (base <= 0)
    return { error: "a base flow at or below zero cannot be grown; give the flows of each year instead" };
  const out = [];
  let flow = base;
  for (const stage of stages) {
    for (let year = 0;year < stage.years; year++) {
      flow *= 1 + stage.growth_pct / 100;
      out.push(flow);
    }
  }
  return out;
}
function value(flows, discount, growth, netDebt, midYear = false) {
  const r = discount / 100;
  const g = growth / 100;
  const discounted = flows.map((flow, i) => {
    const factor = 1 / (1 + r) ** (i + 1 - (midYear ? 0.5 : 0));
    return {
      year: i + 1,
      flow: round(flow, 0),
      discount_factor: round(factor, 6),
      present_value: round(flow * factor, 0),
      exact: flow * factor
    };
  });
  const presentFlows = discounted.reduce((sum, row) => sum + row.exact, 0);
  const last = flows.at(-1);
  const terminal = last * (1 + g) / (r - g);
  const presentTerminal = terminal / (1 + r) ** flows.length;
  const enterprise = presentFlows + presentTerminal;
  return {
    flows: discounted.map(({ exact: _, ...row }) => row),
    present_value_of_flows: presentFlows,
    terminal_value: terminal,
    present_value_of_terminal: presentTerminal,
    enterprise_value: enterprise,
    equity_value: enterprise - netDebt
  };
}
// ../TradingAgents-v1/dist/compute/risk.js
var LEAST = { volatility: 20, var: 100, shortfall: 250, beta: 60 };
var ANNUALIZED_DAYS = 90;
var SPLIT_LIKE = -0.45;
function windowStarts(to) {
  const [year, month, day] = to.split("-").map(Number);
  const back = (months) => {
    const lastDay = new Date(Date.UTC(year, month - 1 - months + 1, 0)).getUTCDate();
    return iso(new Date(Date.UTC(year, month - 1 - months, Math.min(day, lastDay))));
  };
  return [
    ["1 week", iso(new Date(Date.UTC(year, month - 1, day - 7)))],
    ["1 month", back(1)],
    ["3 months", back(3)],
    ["6 months", back(6)],
    ["year to date", iso(new Date(Date.UTC(year - 1, 11, 31)))],
    ["1 year", back(12)]
  ];
}
function riskOf(series, riskFreePct = 0) {
  const aligned = align([series]);
  if ("error" in aligned)
    return aligned;
  const closes = aligned.columns[0];
  const dates = aligned.dates;
  if (closes.length < 2)
    return { error: `${series.label} has ${closes.length} closes; returns need at least 2` };
  if (closes.some((close) => close <= 0)) {
    return { error: `${series.label} has a close at or below zero, so its returns are not defined` };
  }
  const notes = [];
  const daily = simpleReturns(closes);
  const n = daily.length;
  const first = closes[0];
  const last = closes.at(-1);
  const from = dates[0];
  const to = dates.at(-1);
  const span = days(from, to);
  const total = last / first - 1;
  const windows = windowReturns(dates, closes);
  const volatility = n >= LEAST.volatility ? deviation(daily) * Math.sqrt(series.perYear) : null;
  const recent = daily.slice(-20);
  const volatility20 = recent.length >= LEAST.volatility ? deviation(recent) * Math.sqrt(series.perYear) : null;
  if (volatility === null)
    notes.push(`volatility, Sharpe and Sortino need at least ${LEAST.volatility} daily returns; there are ${n}`);
  const sorted = [...daily].sort((a, b) => a - b);
  const k = Math.ceil(0.05 * n);
  const tail = sorted.slice(0, k);
  const valueAtRisk = n >= LEAST.var ? -sorted[k - 1] : null;
  const shortfall = n >= LEAST.var ? -mean(tail) : null;
  if (n < LEAST.var)
    notes.push(`VaR and expected shortfall need at least ${LEAST.var} daily returns; there are ${n}`);
  else if (n < LEAST.shortfall)
    notes.push(`expected shortfall rests on ${k} worst days only`);
  const rfDaily = riskFreePct / 100 / series.perYear;
  const sharpe = volatility !== null && volatility > 0 ? mean(daily.map((r) => r - rfDaily)) * series.perYear / volatility : null;
  const shortfalls = daily.map((r) => Math.min(0, r - rfDaily) ** 2);
  const downside = Math.sqrt(mean(shortfalls) * series.perYear);
  const sortino = volatility !== null && downside > 0 ? mean(daily.map((r) => r - rfDaily)) * series.perYear / downside : null;
  const annualized = span >= ANNUALIZED_DAYS ? (1 + total) ** (365 / span) - 1 : null;
  const deepest = drawdown(dates, closes);
  const calmar = annualized !== null && deepest ? annualized / -deepest.depth : null;
  let best = 0;
  let worst = 0;
  daily.forEach((r, i) => {
    if (r > daily[best])
      best = i;
    if (r < daily[worst])
      worst = i;
    if (r <= SPLIT_LIKE) {
      notes.push(`the ${pct(r)} move on ${dates[i + 1]} looks like an unadjusted split or a data error; check it before relying on these figures`);
    }
  });
  return {
    label: series.label,
    from,
    to,
    last_close: last,
    returns: n,
    windows,
    total_return_pct: round(total * 100),
    annualized_return_pct: annualized === null ? null : round(annualized * 100),
    volatility_pct: volatility === null ? null : round(volatility * 100),
    volatility_20d_pct: volatility20 === null ? null : round(volatility20 * 100),
    max_drawdown: deepest && {
      depth_pct: round(deepest.depth * 100),
      peak: deepest.peak,
      trough: deepest.trough,
      recovered: deepest.recovered
    },
    var_95_1d_pct: valueAtRisk === null ? null : round(valueAtRisk * 100),
    shortfall_95_1d_pct: shortfall === null ? null : round(shortfall * 100),
    best_day: daily[best] > 0 ? { date: dates[best + 1], return_pct: round(daily[best] * 100) } : null,
    worst_day: daily[worst] < 0 ? { date: dates[worst + 1], return_pct: round(daily[worst] * 100) } : null,
    sharpe: sharpe === null ? null : round(sharpe, 3),
    sortino: sortino === null ? null : round(sortino, 3),
    calmar: calmar === null ? null : round(calmar, 3),
    notes
  };
}
function relativeOf(asset, benchmark, riskFreePct = 0) {
  const aligned = align([asset, benchmark]);
  if ("error" in aligned)
    return aligned;
  const [a, b] = aligned.columns;
  const dates = aligned.dates;
  if ([...a, ...b].some((close) => close <= 0)) {
    return { error: "a close at or below zero leaves returns undefined" };
  }
  const ra = simpleReturns(a);
  const rb = simpleReturns(b);
  const n = ra.length;
  if (n < LEAST.beta) {
    return {
      error: `${asset.label} and ${benchmark.label} share ${n} daily returns; beta needs at least ${LEAST.beta} (a longer period)`
    };
  }
  const perYear = Math.min(asset.perYear, benchmark.perYear);
  const notes = [];
  if (asset.perYear !== benchmark.perYear) {
    notes.push(`aligned on the ${perYear}-session calendar both trade on; a return across a gap spans several days`);
  }
  const ma = mean(ra);
  const mb = mean(rb);
  let cov = 0;
  let vb = 0;
  let va = 0;
  ra.forEach((x, i) => {
    const y = rb[i];
    cov += (x - ma) * (y - mb);
    vb += (y - mb) ** 2;
    va += (x - ma) ** 2;
  });
  if (vb === 0)
    return { error: `${benchmark.label} does not move over these dates` };
  const beta = cov / vb;
  const residuals = ra.map((x, i) => x - ma - beta * (rb[i] - mb));
  const se = Math.sqrt(residuals.reduce((sum, e) => sum + e * e, 0) / (n - 2) / vb);
  const correlation = va === 0 ? 0 : cov / Math.sqrt(va * vb);
  const rf = riskFreePct / 100 / perYear;
  const alpha = (ma - rf - beta * (mb - rf)) * perYear;
  const active = ra.map((x, i) => x - rb[i]);
  const trackingError = deviation(active) * Math.sqrt(perYear);
  const excess = windowStarts(dates.at(-1)).flatMap(([window, start]) => {
    const at = baseIndex(dates, start);
    if (at === undefined)
      return [];
    const assetReturn = a.at(-1) / a[at] - 1;
    const benchmarkReturn = b.at(-1) / b[at] - 1;
    return [
      {
        window,
        from: dates[at],
        asset_pct: round(assetReturn * 100),
        benchmark_pct: round(benchmarkReturn * 100),
        excess_pct: round((assetReturn - benchmarkReturn) * 100)
      }
    ];
  });
  if (riskFreePct === 0)
    notes.push("with a risk-free rate of 0, alpha is the return in excess of what beta explains, not Jensen's alpha against cash");
  return {
    asset: asset.label,
    benchmark: benchmark.label,
    from: dates[0],
    to: dates.at(-1),
    returns: n,
    beta: round(beta, 4),
    beta_se: round(se, 4),
    correlation: round(correlation, 4),
    r_squared: round(correlation ** 2, 4),
    alpha_pct: round(alpha * 100),
    tracking_error_pct: round(trackingError * 100),
    information_ratio: trackingError > 0 ? round(mean(active) * perYear / trackingError, 3) : null,
    excess,
    notes
  };
}
function windowReturns(dates, closes) {
  const last = closes.at(-1);
  return windowStarts(dates.at(-1)).flatMap(([window, start]) => {
    const at = baseIndex(dates, start);
    return at === undefined ? [] : [{ window, from: dates[at], return_pct: round((last / closes[at] - 1) * 100) }];
  });
}
function baseIndex(dates, start) {
  for (let i = dates.length - 1;i >= 0; i--)
    if (dates[i] <= start)
      return i;
  return;
}
function drawdown(dates, closes) {
  let peak = 0;
  let worst = { depth: 0, peak: 0, trough: 0 };
  closes.forEach((close, i) => {
    if (close > closes[peak])
      peak = i;
    const depth = close / closes[peak] - 1;
    if (depth < worst.depth)
      worst = { depth, peak, trough: i };
  });
  if (worst.depth >= 0)
    return null;
  const level = closes[worst.peak];
  const back = closes.findIndex((close, i) => i > worst.trough && close >= level);
  return {
    depth: worst.depth,
    peak: dates[worst.peak],
    trough: dates[worst.trough],
    recovered: back < 0 ? null : dates[back]
  };
}
function mean(values) {
  return values.reduce((a, b) => a + b, 0) / values.length;
}
function deviation(values) {
  const m = mean(values);
  return Math.sqrt(values.reduce((a, b) => a + (b - m) ** 2, 0) / (values.length - 1));
}
function days(from, to) {
  return (Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86400000;
}
function iso(date) {
  return date.toISOString().slice(0, 10);
}
function pct(value) {
  return `${(value * 100).toFixed(1)}%`;
}
// ../TradingAgents-v1/dist/contracts/limits.js
var MODEL = {
  retryMs: [1000, 2000],
  stepOutputTokens: 32768,
  defaultOutputTokens: 8192,
  finalOutputTokens: 16384,
  finalGraceMs: 120000,
  finalSteps: 5,
  fallbackContextWindow: 32768,
  stallMs: 600000
};
var CALLS = {
  atOnce: 4,
  perStep: 16,
  turnDataCalls: 6,
  resultChars: 12000,
  intradayBars: 100,
  dailyWindowDays: 366,
  screenPages: 20,
  textChars: 1e4,
  briefChars: 4000,
  agentTitleChars: 60,
  briefRecords: 8,
  subagentsStopMs: 1e4,
  marketsPerEvent: 3,
  marketSearchPage: 20,
  longFieldChars: 1500,
  sectionHeadroomChars: 1500,
  symbolCandidates: 10,
  seriesCandidates: 5,
  instrumentMatches: 10,
  referenceRates: 100
};
var SYNC = {
  chunkBytes: 1e6,
  retryMs: [2000, 1e4, 60000],
  drainMs: 1e4,
  stopWaitMs: 5000,
  listedPages: 5
};
var EVIDENCE = {
  recordBytes: 1048576,
  sessionBytes: 16 * 1048576,
  lineBytes: SYNC.chunkBytes - 4096,
  previewChars: 600
};
var EVALS = {
  judgeOutputTokens: 8192,
  judgeResultChars: CALLS.resultChars,
  judgeResultsChars: 600000
};
var DEFAULT_LIMITS = {
  question: { steps: 30 },
  agents: {},
  output: { stepTokens: MODEL.stepOutputTokens, finalTokens: MODEL.finalOutputTokens },
  modelStallMs: MODEL.stallMs
};
var PORTFOLIO = {
  holdings: 20,
  weightSumTolerance: 0.000000001,
  varianceTolerance: 0.000000000001,
  frontierPoints: 10
};
var OPTIMIZER = {
  activeSetIterations: 1000,
  riskParitySweeps: 1e4,
  tolerance: 0.0000000000001,
  searchSteps: 60,
  endTolerance: 0.0000000001,
  shareTolerance: 0.00000001
};

// ../TradingAgents-v1/dist/compute/portfolio.js
function sharedReturns(series) {
  const aligned = align(series);
  if ("error" in aligned)
    return aligned;
  const dates = aligned.dates;
  const index = aligned.columns.findIndex((column) => column.some((close) => close <= 0));
  if (index >= 0) {
    return { error: `${series[index]?.label} has a close at or below zero, so its returns are not defined` };
  }
  const returns = Math.max(0, dates.length - 1);
  if (returns < LEAST.volatility) {
    return {
      error: `the series share ${returns} daily returns; a covariance needs at least ${LEAST.volatility} (a longer period, or series that trade on the same dates)`
    };
  }
  return {
    labels: series.map((one) => one.label),
    dates,
    columns: aligned.columns.map(simpleReturns),
    perYear: Math.min(...series.map((one) => one.perYear))
  };
}
function covariance(columns) {
  const n = columns[0]?.length ?? 0;
  const centred = columns.map((column) => {
    const mean = column.reduce((a, b) => a + b, 0) / n;
    return column.map((x) => x - mean);
  });
  return centred.map((x) => centred.map((y) => x.reduce((sum, value, t) => sum + value * y[t], 0) / (n - 1)));
}
function times(matrix, vector) {
  return matrix.map((row) => row.reduce((sum, value, j) => sum + value * vector[j], 0));
}
function varianceShares(sigma, weights) {
  const marginal = times(sigma, weights);
  const variance = weights.reduce((sum, w, i) => sum + w * marginal[i], 0);
  const apart = weights.reduce((sum, w, i) => sum + w * w * sigma[i][i], 0);
  return variance > PORTFOLIO.varianceTolerance * apart ? weights.map((w, i) => w * marginal[i] / variance) : [];
}
function portfolioRiskOf(holdings, options = {}) {
  const negative = holdings.filter((holding) => holding.weight < 0);
  if (negative.length) {
    return {
      error: `${negative.map((holding) => holding.series.label).join(", ")} has a negative weight; short positions are outside this long-only measure`
    };
  }
  const total = holdings.reduce((sum, holding) => sum + holding.weight, 0);
  if (!(total > 0))
    return { error: "the weights sum to 0; give each holding's weight" };
  const notes = [];
  if (Math.abs(total - 1) > PORTFOLIO.weightSumTolerance) {
    notes.push(`the weights given sum to ${round(total, 6)}; each is divided by that sum`);
  }
  const weights = holdings.map((holding) => holding.weight / total);
  const returns = sharedReturns(holdings.map((holding) => holding.series));
  if ("error" in returns)
    return returns;
  const { dates, columns, perYear } = returns;
  if (holdings.some((holding) => holding.series.perYear !== perYear)) {
    notes.push(`aligned on the ${perYear}-session calendar all holdings trade on; a return across a gap spans several days`);
  }
  const daily = dates.slice(1).map((_, t) => weights.reduce((sum, w, i) => sum + w * columns[i][t], 0));
  const values = [100];
  for (const r of daily)
    values.push(values.at(-1) * (1 + r));
  const series = { label: "portfolio", dates, values, perYear };
  const risk = riskOf(series, options.riskFreePct ?? 0);
  if ("error" in risk)
    return risk;
  const sigma = covariance(columns);
  const shares = varianceShares(sigma, weights);
  const deviations = sigma.map((row, i) => Math.sqrt(row[i]));
  const matrix = sigma.map((row, i) => row.map((value, j) => {
    const scale = deviations[i] * deviations[j];
    return scale > 0 ? round(Math.max(-1, Math.min(1, value / scale)), 4) : null;
  }));
  let benchmark = null;
  if (options.benchmark) {
    const relative = relativeOf(series, options.benchmark, options.riskFreePct ?? 0);
    if ("error" in relative)
      notes.push(`no beta: ${relative.error}`);
    else
      benchmark = relative;
  }
  return {
    holdings: holdings.map((holding, i) => ({
      label: holding.series.label,
      given: holding.weight,
      weight: round(weights[i], 4),
      variance_share_pct: shares.length ? round(shares[i] * 100) : null
    })),
    risk,
    sessions_per_year: perYear,
    correlation: { labels: returns.labels, matrix },
    effective_holdings: {
      by_weight: round(1 / weights.reduce((sum, w) => sum + w * w, 0)),
      by_risk: shares.length ? round(1 / shares.reduce((sum, s) => sum + s * s, 0)) : null
    },
    benchmark,
    notes
  };
}
// ../TradingAgents-v1/dist/compute/optimize.js
import { setImmediate } from "node:timers/promises";
function ledoitWolf(columns) {
  const p = columns.length;
  const n = columns[0]?.length ?? 0;
  const centred = columns.map((column) => {
    const mean = column.reduce((a, b) => a + b, 0) / n;
    return column.map((x) => x - mean);
  });
  const s = covariance(centred).map((row) => row.map((value) => value * (n - 1) / n));
  const m = s.reduce((sum, row, i) => sum + row[i], 0) / p;
  let d2 = 0;
  s.forEach((row, i) => {
    row.forEach((value, j) => {
      d2 += (value - (i === j ? m : 0)) ** 2;
    });
  });
  d2 /= p;
  let b2 = 0;
  for (let k = 0;k < n; k++) {
    for (let i = 0;i < p; i++) {
      for (let j = 0;j < p; j++) {
        const outer = centred[i]?.[k] * centred[j]?.[k];
        b2 += (outer - s[i]?.[j]) ** 2;
      }
    }
  }
  b2 = Math.min(d2, b2 / (n * n * p));
  const shrinkage = d2 === 0 ? 0 : b2 / d2;
  return {
    sigma: s.map((row, i) => row.map((value, j) => (1 - shrinkage) * value + (i === j ? shrinkage * m : 0))),
    shrinkage
  };
}
function projectCapped(v, cap) {
  const at = (tau) => v.map((x) => Math.min(cap, Math.max(0, x - tau)));
  const total = (tau) => at(tau).reduce((a, b) => a + b, 0);
  const breaks = [...new Set(v.flatMap((x) => [x, x - cap]))].sort((a, b) => a - b);
  for (let k = 1;k < breaks.length; k++) {
    const low = breaks[k - 1];
    const high = breaks[k];
    const above = total(low);
    const below = total(high);
    if (above >= 1 && below <= 1) {
      return at(above === below ? low : low + (above - 1) / (above - below) * (high - low));
    }
  }
  return v.map(() => cap);
}
function meanVariance(sigma, mu, lambda, cap, start) {
  const w = [
    ...start ?? projectCapped(sigma.map(() => 1 / sigma.length), cap)
  ];
  const held = w.map((value) => value <= 0 ? "low" : value >= cap ? "high" : "free");
  if (!held.includes("free"))
    held[w.indexOf(Math.max(...w))] = "free";
  held.forEach((state, i) => {
    if (state !== "free")
      w[i] = state === "low" ? 0 : cap;
  });
  const scale = Math.max(...sigma.map((row, i) => row[i]), lambda * Math.max(...mu.map(Math.abs)));
  for (let iteration = 0;iteration < OPTIMIZER.activeSetIterations; iteration++) {
    const free = held.flatMap((state, i) => state === "free" ? [i] : []);
    const left = 1 - w.reduce((sum, value, i) => held[i] === "free" ? sum : sum + value, 0);
    const b = free.map((i) => lambda * mu[i] - sigma[i].reduce((sum, value, j) => held[j] === "free" ? sum : sum + value * w[j], 0));
    const [ones, base] = solveSymmetric(free.map((i) => free.map((j) => sigma[i][j])), [free.map(() => 1), b]);
    const nu = (left - base.reduce((a, c) => a + c, 0)) / ones.reduce((a, c) => a + c, 0);
    const target = base.map((value, k) => value + nu * ones[k]);
    let step = 1;
    let blocking = -1;
    let rising = false;
    if (free.length > 1) {
      free.forEach((i, k) => {
        const move = target[k] - w[i];
        const room = move < 0 ? w[i] / -move : move > 0 ? (cap - w[i]) / move : Infinity;
        if (room < step) {
          step = room;
          blocking = i;
          rising = move > 0;
        }
      });
    }
    free.forEach((i, k) => {
      w[i] = w[i] + step * (target[k] - w[i]);
    });
    if (blocking >= 0) {
      held[blocking] = rising ? "high" : "low";
      w[blocking] = rising ? cap : 0;
      continue;
    }
    const gradient = times(sigma, w).map((g, i) => g - lambda * mu[i]);
    let worst = -1;
    let most = OPTIMIZER.tolerance * scale;
    held.forEach((state, i) => {
      const pull = state === "low" ? nu - gradient[i] : state === "high" ? gradient[i] - nu : 0;
      if (pull > most) {
        most = pull;
        worst = i;
      }
    });
    if (worst < 0)
      return w;
    held[worst] = "free";
  }
  return w;
}
function solveSymmetric(a, rhs) {
  const n = a.length;
  const floor = OPTIMIZER.tolerance * Math.max(...a.map((row, i) => row[i]));
  const l = a.map(() => new Array(n).fill(0));
  for (let j = 0;j < n; j++) {
    const lj = l[j];
    let pivot = a[j][j];
    for (let k = 0;k < j; k++)
      pivot -= lj[k] ** 2;
    lj[j] = Math.sqrt(Math.max(pivot, floor));
    for (let i = j + 1;i < n; i++) {
      const li = l[i];
      let value = a[i][j];
      for (let k = 0;k < j; k++)
        value -= li[k] * lj[k];
      li[j] = value / lj[j];
    }
  }
  return rhs.map((b) => {
    const y = new Array(n).fill(0);
    for (let i = 0;i < n; i++) {
      let value = b[i];
      for (let k = 0;k < i; k++)
        value -= l[i][k] * y[k];
      y[i] = value / l[i][i];
    }
    for (let i = n - 1;i >= 0; i--) {
      let value = y[i];
      for (let k = i + 1;k < n; k++)
        value -= l[k][i] * y[k];
      y[i] = value / l[i][i];
    }
    return y;
  });
}
function sameHolding(a, b, cap) {
  const state = (value) => value <= 0 ? 0 : value >= cap ? 2 : 1;
  return a.every((value, i) => state(value) === state(b[i]));
}
function maxReturn(mu, cap) {
  let left = 1;
  let total = 0;
  for (const value of [...mu].sort((a, b) => b - a)) {
    const take = Math.min(cap, left);
    total += take * value;
    left -= take;
  }
  return total;
}
async function frontierOf(sigma, mu, cap, signal) {
  const solve = (lambda, near) => {
    const weights = meanVariance(sigma, mu, lambda, cap, near?.weights);
    return { lambda, weights, return: dot(weights, mu) };
  };
  const first = solve(0);
  const top = maxReturn(mu, cap);
  const spread = Math.max(...mu) - Math.min(...mu);
  let last = solve(spread > 0 ? 1 / spread : 1, first);
  for (let k = 0;k < OPTIMIZER.searchSteps && last.return < top - OPTIMIZER.endTolerance * spread; k++) {
    await pause(signal);
    last = solve(last.lambda * 2, last);
  }
  return { first, last, solve };
}
function rises(a, b) {
  return b.return - a.return > OPTIMIZER.endTolerance * (Math.abs(a.return) + Math.abs(b.return));
}
function between(a, b, t) {
  return {
    lambda: a.lambda + t * (b.lambda - a.lambda),
    weights: a.weights.map((value, i) => value + t * (b.weights[i] - value)),
    return: a.return + t * (b.return - a.return)
  };
}
async function atReturn(line, target, cap, signal) {
  let low = line.first;
  let high = line.last;
  for (let k = 0;k < OPTIMIZER.searchSteps && !sameHolding(low.weights, high.weights, cap); k++) {
    await pause(signal);
    const mid = line.solve((low.lambda + high.lambda) / 2, low);
    if (mid.return < target)
      low = mid;
    else
      high = mid;
  }
  return high.return > low.return ? between(low, high, (target - low.return) / (high.return - low.return)).weights : high.weights;
}
async function maxSharpe(sigma, mu, riskFree, cap, signal) {
  const line = await frontierOf(sigma, mu, cap, signal);
  if (line.last.return <= riskFree)
    return null;
  const sharpe = (point) => (point.return - riskFree) / Math.sqrt(quadratic(sigma, point.weights));
  const ratio = (Math.sqrt(5) - 1) / 2;
  let low = 0;
  let high = line.last.lambda;
  let left = line.solve(high - ratio * (high - low), line.first);
  let right = line.solve(low + ratio * (high - low), left);
  const candidates = [line.first, line.last];
  for (let k = 0;k < OPTIMIZER.searchSteps && high - low > OPTIMIZER.tolerance * line.last.lambda; k++) {
    await pause(signal);
    if (right.lambda > left.lambda && sameHolding(left.weights, right.weights, cap)) {
      const peak = linePeak(sigma, left, right, riskFree);
      if (peak !== null && peak.lambda > low && peak.lambda < high) {
        const solved = line.solve(peak.lambda, left);
        if (sameHolding(solved.weights, left.weights, cap) && sharpe(solved) >= Math.max(sharpe(left), sharpe(right))) {
          candidates.push(solved);
          break;
        }
      }
    }
    if (rises(left, right) && sharpe(left) < sharpe(right)) {
      low = left.lambda;
      left = right;
      right = line.solve(low + ratio * (high - low), left);
    } else {
      high = right.lambda;
      right = left;
      left = line.solve(high - ratio * (high - low), right);
    }
  }
  candidates.push(left, right);
  return candidates.reduce((best, one) => sharpe(one) > sharpe(best) ? one : best).weights;
}
function linePeak(sigma, a, b, riskFree) {
  const d = b.weights.map((value, i) => value - a.weights[i]);
  const c0 = a.return - riskFree;
  const c1 = b.return - a.return;
  const q0 = quadratic(sigma, a.weights);
  const q1 = dot(a.weights, times(sigma, d));
  const q2 = quadratic(sigma, d);
  if (!rises(a, b))
    return null;
  const denominator = c1 * q1 - c0 * q2;
  return denominator === 0 ? null : between(a, b, (c0 * q1 - c1 * q0) / denominator);
}
async function frontier(sigma, mu, cap, points, signal) {
  const line = await frontierOf(sigma, mu, cap, signal);
  const { first, last } = line;
  if (points < 2 || last.return - first.return <= OPTIMIZER.tolerance)
    return [first.weights];
  const inner = [];
  for (let k = 1;k < points - 1; k++) {
    inner.push(await atReturn(line, first.return + k / (points - 1) * (last.return - first.return), cap, signal));
  }
  return [first.weights, ...inner, last.weights];
}
function pause(signal) {
  return setImmediate(undefined, signal ? { signal } : {});
}
function riskParity(sigma) {
  const n = sigma.length;
  const y = sigma.map((row, i) => 1 / Math.sqrt(row[i]));
  for (let sweep = 0;sweep < OPTIMIZER.riskParitySweeps; sweep++) {
    let moved = 0;
    for (let i = 0;i < n; i++) {
      const row = sigma[i];
      const own = row[i];
      const c = row.reduce((sum, value, j) => j === i ? sum : sum + value * y[j], 0);
      const next = (-c + Math.sqrt(c * c + 4 * own / n)) / (2 * own);
      moved = Math.max(moved, Math.abs(next - y[i]) / next);
      y[i] = next;
    }
    if (moved <= OPTIMIZER.tolerance)
      break;
  }
  const total = y.reduce((a, b) => a + b, 0);
  const weights = y.map((value) => value / total);
  const shares = varianceShares(sigma, weights);
  const equal = shares.length > 0 && shares.every((share) => Math.abs(share - 1 / n) <= OPTIMIZER.shareTolerance);
  return equal ? weights : null;
}
function allocation(weights, sigma, mu, riskFree, perYear) {
  const annualReturn = dot(weights, mu) * perYear;
  const volatility = Math.sqrt(quadratic(sigma, weights) * perYear);
  return {
    weights: [...weights],
    return: annualReturn,
    volatility,
    sharpe: volatility > 0 ? (annualReturn - riskFree * perYear) / volatility : null,
    riskShares: varianceShares(sigma, weights)
  };
}
async function optimizeOf(series, options) {
  const n = series.length;
  const cap = options.maxWeight ?? 1;
  if (options.method !== "risk_parity" && cap * n < 1 - OPTIMIZER.tolerance) {
    return {
      error: `a max_weight of ${cap} across ${n} holdings cannot reach a total of 1; the smallest cap for ${n} holdings is ${round(1 / n, 4)}`
    };
  }
  const returns = sharedReturns(series);
  if ("error" in returns)
    return returns;
  const { columns, dates, perYear, labels } = returns;
  const still = columns.findIndex((column) => column.every((r) => r === column[0]));
  if (still >= 0)
    return { error: `${labels[still]} does not move over these dates, so its risk is not defined` };
  const { sigma, shrinkage } = ledoitWolf(columns);
  const mu = columns.map((column) => column.reduce((a, b) => a + b, 0) / column.length);
  const riskFree = (options.riskFreePct ?? 0) / 100 / perYear;
  const notes = [];
  if (options.maxWeight !== undefined && options.method === "risk_parity") {
    notes.push("risk parity's weights follow from the risk contributions alone; max_weight does not apply to them");
  }
  let weights;
  if (options.method === "min_variance")
    weights = meanVariance(sigma, mu, 0, cap);
  else if (options.method === "risk_parity") {
    const parity = riskParity(sigma);
    if (!parity) {
      return {
        error: "risk parity did not reach equal shares of risk over these dates: a mix of the holdings has little or no variance; min_variance gives that mix"
      };
    }
    weights = parity;
  } else {
    const best = await maxSharpe(sigma, mu, riskFree, cap, options.signal);
    if (!best) {
      return {
        error: "no long-only weights earn more than the risk-free rate over these dates; max_sharpe ranks only weights that do (below it, a higher Sharpe ratio favours more volatility). min_variance and risk_parity need no return estimate"
      };
    }
    weights = best;
  }
  const point = (w) => {
    const figures = allocation(w, sigma, mu, riskFree, perYear);
    return {
      weights: labels.map((label, i) => ({
        label,
        weight: w[i],
        risk_share_pct: figures.riskShares.length ? round(figures.riskShares[i] * 100) : null
      })),
      return_pct: round(figures.return * 100),
      volatility_pct: round(figures.volatility * 100),
      sharpe: figures.sharpe === null ? null : round(figures.sharpe, 3)
    };
  };
  const points = options.method === "risk_parity" ? 0 : options.frontierPoints ?? 0;
  if (options.method !== "risk_parity") {
    notes.push("expected returns are the mean daily returns of this window, which are noisy estimates: max_sharpe and the frontier move with them, while min_variance and risk_parity use no return estimate");
  }
  return {
    method: options.method,
    from: dates[0],
    to: dates.at(-1),
    returns: dates.length - 1,
    sessions_per_year: perYear,
    shrinkage: round(shrinkage, 4),
    max_weight: options.maxWeight ?? null,
    portfolio: point(weights),
    frontier: points >= 1 ? (await frontier(sigma, mu, cap, points, options.signal)).map(point) : [],
    notes
  };
}
function dot(a, b) {
  return a.reduce((sum, value, i) => sum + value * b[i], 0);
}
function quadratic(sigma, w) {
  return dot(w, times(sigma, w));
}
// ../TradingAgents-v1/dist/compute/indicators.js
var PERIODS = {
  sma: { names: "1 or 2 lengths (a fast and a slow line)", defaults: [50, 200] },
  ema: { names: "1 or 2 lengths (a fast and a slow line)", defaults: [20] },
  rsi: { names: "length", defaults: [14] },
  macd: { names: "fast, slow and signal lengths", defaults: [12, 26, 9] },
  bollinger: { names: "length (bands 2 standard deviations wide)", defaults: [20] },
  atr: { names: "length", defaults: [14] },
  adx: { names: "length", defaults: [14] },
  stochastic: { names: "%K length and smoothing", defaults: [14, 3] },
  roc: { names: "sessions", defaults: [20] }
};
function sma(values, n) {
  const out = values.map(() => null);
  let total = 0;
  values.forEach((value, i) => {
    total += value;
    if (i >= n)
      total -= values[i - n];
    if (i >= n - 1)
      out[i] = total / n;
  });
  return out;
}
function ema(values, n, seedEnd = n - 1) {
  return smoothed(values, n, 2 / (n + 1), seedEnd);
}
function smoothed(values, n, alpha, seedEnd) {
  const out = values.map(() => null);
  if (seedEnd >= values.length || seedEnd < n - 1)
    return out;
  let level = 0;
  for (let i = seedEnd - n + 1;i <= seedEnd; i++)
    level += values[i];
  level /= n;
  out[seedEnd] = level;
  for (let i = seedEnd + 1;i < values.length; i++) {
    level = (values[i] - level) * alpha + level;
    out[i] = level;
  }
  return out;
}
function rsi(closes, n) {
  const out = closes.map(() => null);
  if (closes.length <= n)
    return out;
  let gain = 0;
  let loss = 0;
  for (let i = 1;i <= n; i++) {
    const change = closes[i] - closes[i - 1];
    if (change < 0)
      loss -= change;
    else
      gain += change;
  }
  gain /= n;
  loss /= n;
  out[n] = strength(gain, loss);
  for (let i = n + 1;i < closes.length; i++) {
    const change = closes[i] - closes[i - 1];
    gain *= n - 1;
    loss *= n - 1;
    if (change < 0)
      loss -= change;
    else
      gain += change;
    gain /= n;
    loss /= n;
    out[i] = strength(gain, loss);
  }
  return out;
}
var strength = (gain, loss) => gain + loss === 0 ? null : 100 * gain / (gain + loss);
function macd(closes, fast, slow, signal) {
  const first = slow - 1;
  const slowLine = ema(closes, slow);
  const fastLine = ema(closes, fast, first);
  const line = closes.map((_, i) => i >= first ? fastLine[i] - slowLine[i] : null);
  const signalLine = [
    ...line.slice(0, first).map(() => null),
    ...ema(line.slice(first), signal)
  ];
  const histogram = line.map((value, i) => {
    const level = signalLine[i];
    return value === null || level === null || level === undefined ? null : value - level;
  });
  return { line, signal: signalLine, histogram };
}
function roc(closes, n) {
  return closes.map((close, i) => {
    const before = closes[i - n];
    return i >= n && before !== undefined && before > 0 ? (close / before - 1) * 100 : null;
  });
}
function stochastic(bars, n, smooth) {
  const { highs, lows, closes } = bars;
  const raw = closes.map((close, i) => {
    if (i < n - 1)
      return null;
    const high = Math.max(...highs.slice(i - n + 1, i + 1));
    const low = Math.min(...lows.slice(i - n + 1, i + 1));
    return high === low ? null : (close - low) / (high - low) * 100;
  });
  const k = meanOfDefined(raw, smooth);
  return { k, d: meanOfDefined(k, smooth) };
}
function meanOfDefined(values, n) {
  return values.map((_, i) => {
    if (i < n - 1)
      return null;
    const window = values.slice(i - n + 1, i + 1);
    return window.some((value) => value === null) ? null : window.reduce((sum, value) => sum + value, 0) / n;
  });
}
function bollinger(closes, n, k) {
  const middle = sma(closes, n);
  const width = middle.map((mean, i) => {
    if (mean === null)
      return null;
    const window = closes.slice(i - n + 1, i + 1);
    return k * Math.sqrt(window.reduce((sum, close) => sum + (close - mean) ** 2, 0) / n);
  });
  const upper = middle.map((mean, i) => mean === null ? null : mean + width[i]);
  const lower = middle.map((mean, i) => mean === null ? null : mean - width[i]);
  const percentB = closes.map((close, i) => {
    const spread = width[i];
    return spread === null || spread === undefined || spread === 0 ? null : (close - lower[i]) / (2 * spread);
  });
  const bandwidth = middle.map((mean, i) => mean === null || mean === 0 ? null : 2 * width[i] / mean * 100);
  return { upper, middle, lower, percentB, bandwidth };
}
function trueRange(bars, i) {
  const { highs, lows, closes } = bars;
  const high = highs[i];
  const low = lows[i];
  const prior = closes[i - 1];
  return Math.max(high - low, Math.abs(high - prior), Math.abs(low - prior));
}
function atr(bars, n) {
  const out = bars.closes.map(() => null);
  if (bars.closes.length <= n)
    return out;
  let level = 0;
  for (let i = 1;i <= n; i++)
    level += trueRange(bars, i);
  level /= n;
  out[n] = level;
  for (let i = n + 1;i < bars.closes.length; i++) {
    level = (level * (n - 1) + trueRange(bars, i)) / n;
    out[i] = level;
  }
  return out;
}
function adx(bars, n) {
  const { highs, lows, closes } = bars;
  const plus = closes.map(() => null);
  const minus = closes.map(() => null);
  const index = closes.map(() => null);
  let up = 0;
  let down = 0;
  let range = 0;
  let indexes = 0;
  let level = 0;
  for (let i = 1;i < closes.length; i++) {
    const rise = highs[i] - highs[i - 1];
    const fall = lows[i - 1] - lows[i];
    const upMove = rise > 0 && rise > fall ? rise : 0;
    const downMove = fall > 0 && fall > rise ? fall : 0;
    const tr = trueRange(bars, i);
    if (i < n) {
      up += upMove;
      down += downMove;
      range += tr;
      continue;
    }
    up = up - up / n + upMove;
    down = down - down / n + downMove;
    range = range - range / n + tr;
    const plusDI = range === 0 ? 0 : 100 * up / range;
    const minusDI = range === 0 ? 0 : 100 * down / range;
    plus[i] = plusDI;
    minus[i] = minusDI;
    const spread = plusDI + minusDI === 0 ? 0 : 100 * Math.abs(plusDI - minusDI) / (plusDI + minusDI);
    if (i < 2 * n - 1)
      indexes += spread;
    else if (i === 2 * n - 1)
      level = (indexes + spread) / n;
    else
      level = (level * (n - 1) + spread) / n;
    if (i >= 2 * n - 1)
      index[i] = level;
  }
  return { plus, minus, adx: index };
}
function factsOf(dates, values, from) {
  const points = [];
  for (let i = from;i < values.length; i++) {
    const value = values[i];
    if (value !== null && value !== undefined)
      points.push({ i, value });
  }
  const [first] = points;
  const last = points.at(-1);
  if (!first || !last)
    return null;
  const at = (point) => ({
    date: dates[point.i],
    value: point.value
  });
  let min = first;
  let max = first;
  for (const point of points) {
    if (point.value < min.value)
      min = point;
    if (point.value > max.value)
      max = point;
  }
  const meanI = points.reduce((sum, point) => sum + point.i, 0) / points.length;
  const meanV = points.reduce((sum, point) => sum + point.value, 0) / points.length;
  const spread = points.reduce((sum, point) => sum + (point.i - meanI) ** 2, 0);
  const slope = spread === 0 ? null : points.reduce((sum, point) => sum + (point.i - meanI) * (point.value - meanV), 0) / spread;
  return {
    values: points.length,
    start: at(first),
    end: at(last),
    change: last.value - first.value,
    min: at(min),
    max: at(max),
    slope
  };
}
function crossingsOf(dates, a, b, from) {
  const crossings = [];
  let since = null;
  let side = 0;
  for (let i = 0;i < a.length; i++) {
    const x = a[i];
    const y = typeof b === "number" ? b : b[i];
    if (x === null || x === undefined || y === null || y === undefined)
      continue;
    if (i >= from)
      since ??= dates[i];
    if (x === y)
      continue;
    const now = x > y ? 1 : -1;
    if (side !== 0 && now !== side && i >= from) {
      crossings.push({ date: dates[i], direction: now > 0 ? "above" : "below" });
    }
    side = now;
  }
  return { since, side: side > 0 ? "above" : side < 0 ? "below" : null, crossings };
}
function indicatorsOf(bars, requests, from) {
  const columns = {};
  const seen = new Set;
  const results = [];
  for (const request of requests) {
    const periods = [...request.periods ?? PERIODS[request.name].defaults];
    const label = `${request.name.toUpperCase()}(${periods.join(", ")})`;
    if (seen.has(label))
      continue;
    seen.add(label);
    const built = build(bars, request.name, periods);
    if ("error" in built) {
      results.push({ label, error: built.error });
      continue;
    }
    if (bars.closes.length < built.needs) {
      results.push({
        label,
        error: `${built.label} needs ${built.needs} sessions for its first value; the series has ${bars.closes.length}`
      });
      continue;
    }
    for (const line of built.lines)
      columns[line.column] = line.values;
    results.push({
      name: request.name,
      periods,
      label: built.label,
      definition: built.definition,
      needs: built.needs,
      lines: built.lines.map((line) => ({
        column: line.column,
        label: line.label,
        weight: line.weight,
        latest: latestOf(bars.dates, line.values),
        facts: line.weight === "latest" ? null : factsOf(bars.dates, line.values, from)
      })),
      crossings: built.kinds.map(({ kind, a, b, above, below }) => {
        const { since, side, crossings } = crossingsOf(bars.dates, a, b, from);
        const events = crossings.reverse();
        return {
          kind,
          since,
          side,
          total: events.length,
          events: events.map((one) => ({ date: one.date, event: one.direction === "above" ? above : below }))
        };
      })
    });
  }
  return { columns, results };
}
function latestOf(dates, values) {
  for (let i = values.length - 1;i >= 0; i--) {
    const value = values[i];
    if (value !== null && value !== undefined)
      return { date: dates[i], value };
  }
  return null;
}
function build(bars, name, periods) {
  const { closes } = bars;
  const counts = {
    sma: [1, 2],
    ema: [1, 2],
    rsi: [1],
    macd: [3],
    bollinger: [1],
    atr: [1],
    adx: [1],
    stochastic: [2],
    roc: [1]
  };
  if (!counts[name].includes(periods.length)) {
    return { error: `${name} takes ${PERIODS[name].names}; ${periods.length} given` };
  }
  const [n = 0, m = 0, s = 0] = periods;
  const ranged = name === "atr" || name === "adx" || name === "stochastic";
  const unranged = bars.closes.filter((_, i) => bars.highs[i] === null || bars.lows[i] === null).length;
  if (ranged && unranged) {
    return {
      error: `${name} needs the high and low of every session; the source does not give them for ${unranged} of ${bars.closes.length}`
    };
  }
  const withRange = bars;
  const close = (line, label) => ({
    kind: `close vs ${label}`,
    a: closes,
    b: line,
    above: "above",
    below: "below"
  });
  switch (name) {
    case "sma":
    case "ema": {
      if (periods.length === 2 && n >= m) {
        return { error: `${name} takes a fast length below the slow one; ${n} and ${m} given` };
      }
      const word = name.toUpperCase();
      const lines = periods.map((length) => ({
        column: `${name}_${length}`,
        label: `${word} ${length}`,
        weight: "lead",
        values: name === "sma" ? sma(closes, length) : ema(closes, length)
      }));
      const [fast, slow] = lines;
      const golden = name === "sma" && n === 50 && m === 200;
      return {
        label: `${word}(${periods.join(", ")})`,
        definition: name === "sma" ? "simple moving average: the mean of the last n closes" : "exponential moving average of closes: alpha 2 / (n + 1), seeded with the simple mean of the first n closes (TA-Lib)",
        needs: Math.max(...periods),
        lines,
        kinds: [
          ...lines.map((line) => close(line.values, line.label)),
          ...fast && slow ? [
            {
              kind: `${fast.label} vs ${slow.label}${golden ? " (golden and death crosses)" : ""}`,
              a: fast.values,
              b: slow.values,
              above: golden ? "golden cross" : "above",
              below: golden ? "death cross" : "below"
            }
          ] : []
        ]
      };
    }
    case "rsi": {
      const values = rsi(closes, n);
      return {
        label: `RSI(${n})`,
        definition: `Wilder's relative strength index: 100 x average gain / (average gain + average loss) of the changes between closes, each average seeded with the plain mean of the first ${n} changes, then smoothed with alpha 1/${n} (TA-Lib); 0 to 100, 70 and 30 the customary thresholds`,
        needs: n + 1,
        lines: [{ column: `rsi_${n}`, label: `RSI ${n}`, weight: "lead", values }],
        kinds: [
          { kind: "RSI vs 70", a: values, b: 70, above: "into above 70", below: "back below 70" },
          { kind: "RSI vs 30", a: values, b: 30, above: "back above 30", below: "into below 30" }
        ]
      };
    }
    case "macd": {
      if (n >= m)
        return { error: `macd takes a fast length below the slow one; ${n} and ${m} given` };
      const result = macd(closes, n, m, s);
      const suffix = periods.join("_");
      return {
        label: `MACD(${periods.join(", ")})`,
        definition: `Appel's MACD: EMA ${n} of closes minus EMA ${m} (both starting on the slow one's first session, TA-Lib); the signal is the EMA ${s} of the line; the histogram is the line minus the signal; in price units`,
        needs: m + s - 1,
        lines: [
          { column: `macd_${suffix}`, label: "MACD line", weight: "lead", values: result.line },
          { column: `macd_signal_${suffix}`, label: "signal", weight: "latest", values: result.signal },
          {
            column: `macd_histogram_${suffix}`,
            label: "histogram",
            weight: "lead",
            values: result.histogram
          }
        ],
        kinds: [
          { kind: "MACD vs signal", a: result.line, b: result.signal, above: "above", below: "below" },
          { kind: "MACD vs zero", a: result.line, b: 0, above: "above", below: "below" }
        ]
      };
    }
    case "bollinger": {
      const bands = bollinger(closes, n, 2);
      return {
        label: `BOLLINGER(${n})`,
        definition: `Bollinger bands: the simple mean of the last ${n} closes, 2 population standard deviations above and below (TA-Lib); %B places the close between the bands (0 at the lower, 1 at the upper); bandwidth is the bands' distance apart as a percent of the middle`,
        needs: n,
        lines: [
          { column: `bb_upper_${n}`, label: "upper", weight: "latest", values: bands.upper },
          { column: `bb_middle_${n}`, label: "middle", weight: "latest", values: bands.middle },
          { column: `bb_lower_${n}`, label: "lower", weight: "latest", values: bands.lower },
          { column: `bb_percent_b_${n}`, label: "%B", weight: "lead", values: bands.percentB },
          { column: `bb_bandwidth_${n}`, label: "bandwidth %", weight: "lead", values: bands.bandwidth }
        ],
        kinds: [
          {
            kind: "close vs upper band",
            a: closes,
            b: bands.upper,
            above: "outside above",
            below: "back inside"
          },
          {
            kind: "close vs lower band",
            a: closes,
            b: bands.lower,
            above: "back inside",
            below: "outside below"
          }
        ]
      };
    }
    case "atr":
      return {
        label: `ATR(${n})`,
        definition: `Wilder's average true range: the true range (the largest of high - low, |high - prior close| and |low - prior close|) smoothed with alpha 1/${n}, seeded with the mean of the first ${n} (TA-Lib); in price units`,
        needs: n + 1,
        lines: [{ column: `atr_${n}`, label: `ATR ${n}`, weight: "lead", values: atr(withRange, n) }],
        kinds: []
      };
    case "adx": {
      const result = adx(withRange, n);
      return {
        label: `ADX(${n})`,
        definition: `Wilder's directional movement: +DI and -DI are the smoothed upward and downward moves as a percent of the smoothed true range; ADX is the smoothed 100 |+DI - -DI| / (+DI + -DI); Wilder's smoothing over ${n}, as TA-Lib seeds it; ADX above 25 customarily reads as a trend`,
        needs: 2 * n,
        lines: [
          { column: `adx_${n}`, label: `ADX ${n}`, weight: "lead", values: result.adx },
          { column: `plus_di_${n}`, label: "+DI", weight: "facts", values: result.plus },
          { column: `minus_di_${n}`, label: "-DI", weight: "facts", values: result.minus }
        ],
        kinds: [{ kind: "ADX vs 25", a: result.adx, b: 25, above: "above", below: "below" }]
      };
    }
    case "stochastic": {
      const result = stochastic(withRange, n, m);
      return {
        label: `STOCHASTIC(${n}, ${m})`,
        definition: `Lane's slow stochastic: where the close sits in the high-low range of the last ${n} sessions (0 at the low, 100 at the high), %K its simple mean over ${m}, %D the simple mean of %K over ${m} (TA-Lib STOCH); 80 and 20 the customary thresholds`,
        needs: n + 2 * (m - 1),
        lines: [
          { column: `stoch_k_${n}_${m}`, label: "%K", weight: "lead", values: result.k },
          { column: `stoch_d_${n}_${m}`, label: "%D", weight: "facts", values: result.d }
        ],
        kinds: []
      };
    }
    case "roc":
      return {
        label: `ROC(${n})`,
        definition: `rate of change: the percent change of the close over ${n} sessions, 100 (close / close ${n} sessions earlier - 1)`,
        needs: n + 1,
        lines: [{ column: `roc_${n}`, label: `ROC ${n}`, weight: "lead", values: roc(closes, n) }],
        kinds: []
      };
  }
}
// ../TradingAgents-v1/dist/compute/correlation.js
var LEAST2 = 3;
function correlate(series, of) {
  const aligned = align(series);
  if ("error" in aligned)
    return aligned;
  const { columns, dates } = aligned;
  const observations = columns[0]?.length ?? 0;
  const points = of === "returns" ? Math.max(0, observations - 1) : observations;
  if (points < LEAST2) {
    const who = series.length === 2 ? `${series[0]?.label} and ${series[1]?.label}` : "the series";
    const shared = `${observations} ${dates ? "dates" : "values"}${of === "returns" ? `, so ${points} returns` : ""}`;
    return { error: `${who} share ${shared}; a correlation needs at least ${LEAST2}` };
  }
  if (of === "returns") {
    const index = columns.findIndex((column) => column.some((value) => value <= 0));
    if (index >= 0) {
      return {
        error: `${series[index]?.label} has a value at or below zero, so its returns are not defined; correlate its levels instead`
      };
    }
  }
  const prepared = of === "returns" ? columns.map(simpleReturns) : columns;
  return {
    of,
    observations,
    ...dates ? { from: dates[0], to: dates.at(-1) } : {},
    labels: series.map((one) => one.label),
    matrix: prepared.map((row) => prepared.map((column) => pearson(row, column)))
  };
}
function pearson(xs, ys) {
  const mean = (values) => values.reduce((a, b) => a + b, 0) / values.length;
  const mx = mean(xs);
  const my = mean(ys);
  let cov = 0;
  let vx = 0;
  let vy = 0;
  xs.forEach((x, i) => {
    const dx = x - mx;
    const dy = ys[i] - my;
    cov += dx * dy;
    vx += dx * dx;
    vy += dy * dy;
  });
  if (vx === 0 || vy === 0)
    return null;
  return Math.max(-1, Math.min(1, cov / Math.sqrt(vx * vy)));
}
// ../TradingAgents-v1/dist/compute/expression.js
class ExpressionError extends Error {
}
var named = new WeakMap;
var FUNCTIONS = {
  abs: one(Math.abs),
  sqrt: one(Math.sqrt),
  ln: one(Math.log),
  log: one(Math.log10),
  exp: one(Math.exp),
  round: (args) => {
    const [x, digits = 0] = scalars("round", args, 1, 2);
    const scale = 10 ** digits;
    return Math.round(x * scale) / scale;
  },
  pct_change: (args) => {
    const [from, to] = scalars("pct_change", args, 2, 2);
    if (from === 0)
      throw new ExpressionError("pct_change: division by zero (the first value is 0)");
    return (to / from - 1) * 100;
  },
  min: (args) => Math.min(...flat("min", args)),
  max: (args) => Math.max(...flat("max", args)),
  sum: (args) => flat("sum", args).reduce((a, b) => a + b, 0),
  mean: (args) => {
    const xs = flat("mean", args);
    return xs.reduce((a, b) => a + b, 0) / xs.length;
  },
  stdev: (args) => {
    const xs = flat("stdev", args);
    if (xs.length < 2)
      throw new ExpressionError("stdev needs at least 2 values");
    return Math.sqrt(sampleVariance(xs));
  },
  var: (args) => {
    const xs = flat("var", args);
    if (xs.length < 2)
      throw new ExpressionError("var needs at least 2 values");
    return sampleVariance(xs);
  },
  median: (args) => quantile(flat("median", args), 0.5),
  percentile: (args) => {
    const p = args.at(-1);
    if (args.length < 2 || typeof p !== "number")
      throw new ExpressionError("percentile takes the values and then p, such as percentile(closes, 90)");
    if (p < 0 || p > 100)
      throw new ExpressionError(`percentile: p is from 0 to 100, not ${p}`);
    return quantile(flat("percentile", args.slice(0, -1)), p / 100);
  },
  skew: (args) => {
    const xs = flat("skew", args);
    const n = xs.length;
    if (n < 3)
      throw new ExpressionError("skew needs at least 3 values");
    return n / ((n - 1) * (n - 2)) * standardizedSum(xs, 3);
  },
  kurt: (args) => {
    const xs = flat("kurt", args);
    const n = xs.length;
    if (n < 4)
      throw new ExpressionError("kurt needs at least 4 values");
    return n * (n + 1) / ((n - 1) * (n - 2) * (n - 3)) * standardizedSum(xs, 4) - 3 * (n - 1) ** 2 / ((n - 2) * (n - 3));
  },
  count: (args) => flat("count", args).length,
  first: (args) => series("first", args)[0],
  last: (args) => series("last", args).at(-1)
};
function evaluate(expression, values) {
  try {
    const parser = new Parser(tokenize(expression), values);
    const value = parser.expression();
    parser.end();
    return { value: typeof value === "number" ? finite(value) : value };
  } catch (error) {
    if (error instanceof ExpressionError)
      return { error: error.message };
    throw error;
  }
}
function tokenize(text) {
  const tokens = [];
  const pattern = /\s*(?:(\d+(?:\.\d*)?(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?)|([A-Za-z_][A-Za-z0-9_]*)|(\S))/y;
  for (;; ) {
    const at = pattern.lastIndex;
    const match = pattern.exec(text);
    if (!match) {
      if (text.slice(at).trim())
        throw new ExpressionError(`cannot read "${text.slice(at).trim()}"`);
      return tokens;
    }
    const [, number, name, op] = match;
    if (number !== undefined)
      tokens.push({ kind: "number", value: Number(number) });
    else if (name !== undefined)
      tokens.push({ kind: "name", value: name });
    else if (op !== undefined) {
      if (!"+-*/^()[],:".includes(op))
        throw new ExpressionError(`unexpected "${op}"`);
      tokens.push({ kind: "op", value: op });
    }
  }
}

class Parser {
  tokens;
  values;
  at = 0;
  constructor(tokens, values) {
    this.tokens = tokens;
    this.values = values;
  }
  end() {
    const token = this.tokens[this.at];
    if (token)
      throw new ExpressionError(`unexpected "${token.value}"`);
  }
  expression() {
    let left = this.term();
    while (this.peek("+") || this.peek("-")) {
      const op = this.next().value;
      const right = this.term();
      left = op === "+" ? scalar(left, "+") + scalar(right, "+") : scalar(left, "-") - scalar(right, "-");
    }
    return left;
  }
  term() {
    let left = this.unary();
    while (this.peek("*") || this.peek("/")) {
      const op = this.next().value;
      const right = this.unary();
      if (op === "*")
        left = scalar(left, "*") * scalar(right, "*");
      else {
        const divisor = scalar(right, "/");
        if (divisor === 0)
          throw new ExpressionError("division by zero");
        left = scalar(left, "/") / divisor;
      }
    }
    return left;
  }
  unary() {
    if (this.peek("-")) {
      this.next();
      return -scalar(this.unary(), "-");
    }
    if (this.peek("+")) {
      this.next();
      return scalar(this.unary(), "+");
    }
    return this.power();
  }
  power() {
    const base = this.postfix();
    if (!this.peek("^"))
      return base;
    this.next();
    return finite(scalar(base, "^") ** scalar(this.unary(), "^"));
  }
  postfix() {
    let value = this.primary();
    while (this.peek("[")) {
      this.next();
      const start = this.peek(":") ? undefined : scalar(this.expression(), "[]");
      if (!this.peek(":")) {
        this.expect("]");
        value = indexed(value, start);
        continue;
      }
      this.next();
      const end = this.peek("]") || this.peek(":") ? undefined : scalar(this.expression(), "[]");
      if (this.peek(":"))
        throw new ExpressionError("a slice takes a start and an end only, such as closes[-20:]; a step is not supported");
      this.expect("]");
      value = sliced(value, start, end);
    }
    return value;
  }
  primary() {
    const token = this.next();
    if (token.kind === "number")
      return token.value;
    if (token.kind === "name") {
      if (this.peek("(")) {
        this.next();
        const args = [];
        if (!this.peek(")")) {
          do
            args.push(this.expression());
          while (this.peek(",") && this.next());
        }
        this.expect(")");
        const fn = FUNCTIONS[token.value];
        if (!fn) {
          throw new ExpressionError(`there is no function named ${token.value}; there are ${Object.keys(FUNCTIONS).join(", ")}`);
        }
        return finite(fn(args));
      }
      const value = this.values[token.value];
      if (value === undefined) {
        const names = Object.keys(this.values);
        throw new ExpressionError(`there is no value named ${token.value}${names.length ? `; the values are ${names.join(", ")}` : ""}`);
      }
      if (typeof value !== "number")
        named.set(value, token.value);
      return value;
    }
    if (token.value === "(") {
      const value = this.expression();
      this.expect(")");
      return value;
    }
    if (token.value === "[") {
      const items = [];
      if (!this.peek("]")) {
        do {
          const item = this.expression();
          if (typeof item !== "number")
            throw new ExpressionError("a list's items are single numbers, such as [a / b, c / d]; for a series inside one, use sum, mean, last or an index");
          items.push(finite(item));
        } while (this.peek(",") && this.next());
      }
      this.expect("]");
      return items;
    }
    throw new ExpressionError(`unexpected "${token.value}"`);
  }
  peek(op) {
    const token = this.tokens[this.at];
    return token?.kind === "op" && token.value === op;
  }
  next() {
    const token = this.tokens[this.at++];
    if (!token)
      throw new ExpressionError("the end of the expression came too soon");
    return token;
  }
  expect(op) {
    const token = this.next();
    if (token.kind !== "op" || token.value !== op)
      throw new ExpressionError(`expected "${op}", found "${token.value}"`);
  }
}
function scalar(value, op) {
  if (typeof value === "number")
    return value;
  throw new ExpressionError(`${named.get(value) ?? "a value"} is a series of ${value.length} values and cannot take "${op}": use sum, mean, last or an index such as [0]`);
}
function indexed(value, index) {
  if (typeof value === "number")
    throw new ExpressionError(`${value} is one number, not a series to index`);
  const name = named.get(value) ?? "the series";
  const at = index < 0 ? value.length + index : index;
  if (!Number.isInteger(index) || at < 0 || at >= value.length) {
    throw new ExpressionError(`index ${index} is outside ${name} (${value.length} values)`);
  }
  const item = value[at];
  if (item === null || item === undefined)
    throw new ExpressionError(`${name}[${index}] has no value`);
  return item;
}
function sliced(value, start, end) {
  if (typeof value === "number")
    throw new ExpressionError(`${value} is one number, not a series to slice`);
  for (const bound of [start, end]) {
    if (bound !== undefined && !Number.isInteger(bound))
      throw new ExpressionError(`a slice's bounds are whole numbers, not ${bound}`);
  }
  const part = value.slice(start, end);
  if (!part.length) {
    throw new ExpressionError(`the slice [${start ?? ""}:${end ?? ""}] of ${named.get(value) ?? "the series"} (${value.length} values) is empty`);
  }
  named.set(part, `${named.get(value) ?? "the series"}[${start ?? ""}:${end ?? ""}]`);
  return part;
}
function finite(value) {
  if (!Number.isFinite(value))
    throw new ExpressionError("the result is not a finite number");
  return value;
}
function one(fn) {
  return (args) => fn(...scalars("function", args, 1, 1));
}
function scalars(name, args, least, most) {
  if (args.length < least || args.length > most) {
    throw new ExpressionError(`${name} takes ${least === most ? least : `${least} to ${most}`} values`);
  }
  return args.map((arg) => scalar(arg, name));
}
function flat(name, args) {
  const xs = args.flatMap((arg) => typeof arg === "number" ? [arg] : arg.filter((x) => x !== null));
  if (!xs.length)
    throw new ExpressionError(`${name} needs at least one value`);
  return xs;
}
function series(name, args) {
  const [only] = args;
  const present = typeof only === "object" ? only.filter((x) => x !== null) : [];
  if (args.length !== 1 || !present.length)
    throw new ExpressionError(`${name} takes one series with values`);
  return present;
}
function sampleVariance(xs) {
  if (xs.every((x) => x === xs[0]))
    return 0;
  const mean = xs.reduce((a, b) => a + b, 0) / xs.length;
  return xs.reduce((a, b) => a + (b - mean) ** 2, 0) / (xs.length - 1);
}
function quantile(xs, q) {
  const sorted = [...xs].sort((a, b) => a - b);
  const at = q * (sorted.length - 1);
  const below = Math.floor(at);
  const low = sorted[below];
  const high = sorted[Math.min(below + 1, sorted.length - 1)];
  return low + (high - low) * (at - below);
}
function standardizedSum(xs, power) {
  const sd = Math.sqrt(sampleVariance(xs));
  if (sd === 0)
    throw new ExpressionError("the values do not vary, so their shape is not defined");
  const mean = xs.reduce((a, b) => a + b, 0) / xs.length;
  return xs.reduce((a, b) => a + ((b - mean) / sd) ** power, 0);
}
export {
  correlate,
  dcfOf,
  evaluate,
  indicatorsOf,
  optimizeOf,
  portfolioRiskOf,
  relativeOf,
  riskOf,
  waccOf
};
