"""Residual-income valuation for banks and insurers (where FCF DCF does not apply).

Generalised from the 600036 report's bank_valuation_script.py. Pure Python + numpy.

usage: python ri_model.py SPEC.json [PEERS.json] OUT_PREFIX
SPEC: {
  "symbol": "600036.SS", "price": 42.51, "currency": "CNY",
  "b0": 47.14, "b0_note": "...",                 # book value per share at the valuation date
  "payout": 0.35, "g": 0.025, "years": 10,
  "ke": {"method": "peer_implied" | "capm" | "given", "value": 0.1179, "rf": 0.0151, "erp": 0.065, "beta": 1.0},
  "alt_ke": 0.08,                                # optional second discount rate shown as a re-rating case
  "cases": [{"name": "熊", "roe_start": 0.115, "roe_end": 0.085, "probability": 0.25, "story": "..."}, ...],
  "add_per_share": 1.043, "add_note": "interim dividend before ex-date"   # optional, added to each value
  "roe_now": 0.1349                              # optional, for the peer P/B-ROE regression
}
Writes OUT_PREFIX.md and OUT_PREFIX.json.
"""
import json
import sys

import numpy as np


def ri_value(roes, ke, g, payout, b0):
    b, pv = b0, 0.0
    for t, roe in enumerate(roes, 1):
        e = roe * b
        pv += (roe - ke) * b / (1 + ke) ** t
        b = b + e - payout * e
    n, roe_t = len(roes), roes[-1]
    tv = (roe_t - ke) * b / (ke - g) / (1 + ke) ** n
    return b0 + pv + tv, tv


def solve(f, lo, hi, target, it=200):
    flo = f(lo) - target
    for _ in range(it):
        mid = (lo + hi) / 2
        fm = f(mid) - target
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2


def main():
    spec = json.load(open(sys.argv[1], encoding="utf-8-sig"))
    peers = json.load(open(sys.argv[2], encoding="utf-8")) if len(sys.argv) > 3 else None
    prefix = sys.argv[-1]
    price, b0, g = float(spec["price"]), float(spec["b0"]), float(spec.get("g", 0.025))
    payout, years = float(spec.get("payout", 0.35)), int(spec.get("years", 10))
    add = float(spec.get("add_per_share") or 0)
    out = {"symbol": spec.get("symbol"), "price": price, "b0": b0, "g": g, "payout": payout, "years": years}
    lines = [f"# Residual-income valuation: {spec.get('symbol')} (computed by ri_model.py)", ""]

    # cost of equity
    kcfg = spec.get("ke", {})
    peer_ke = {}
    if peers:
        for r in peers.get("rows", []):
            if isinstance(r.get("roe"), (int, float)) and isinstance(r.get("pb"), (int, float)) and r["pb"] > 0 \
                    and r["symbol"] != spec.get("symbol"):
                peer_ke[r["symbol"]] = g + (r["roe"] - g) / r["pb"]
    if kcfg.get("method") == "peer_implied" and peer_ke:
        ke = float(np.median(list(peer_ke.values())))
        ke_src = ("median of peers' implied Ke under Gordon, P/B = (ROE - g)/(Ke - g): "
                  + ", ".join(f"{k} {v:.2%}" for k, v in peer_ke.items()))
    elif kcfg.get("method") == "capm":
        ke = float(kcfg["rf"]) + float(kcfg.get("beta", 1.0)) * float(kcfg["erp"])
        ke_src = f"CAPM: rf {kcfg['rf']:.2%} + beta {kcfg.get('beta', 1.0)} x ERP {kcfg['erp']:.2%}"
    else:
        ke = float(kcfg["value"])
        ke_src = kcfg.get("note", "given")
    out["ke"], out["ke_source"], out["peer_ke"] = ke, ke_src, peer_ke

    lines += ["## Inputs", "", "| Input | Value | Source / note |", "|---|---:|---|",
              f"| Price | {price:.2f} | spec |",
              f"| Book value per share (valuation date) | {b0:.2f} | {spec.get('b0_note', '')} |",
              f"| Payout | {payout:.0%} | {spec.get('payout_note', '')} |",
              f"| Terminal growth | {g:.1%} | assumption |",
              f"| Cost of equity | {ke:.2%} | {ke_src} |"]
    if add:
        lines.append(f"| Added per share | {add:.3f} | {spec.get('add_note', '')} |")
    lines.append("")

    # scenarios
    alt = spec.get("alt_ke")
    lines += [f"## Scenarios (Ke {ke:.2%}, g {g:.1%}, payout {payout:.0%}, {years} years then steady)", "",
              "| Case | ROE start → end | Probability | Value / share | vs price | Implied P/B | Terminal share |"
              + (f" At Ke {alt:.1%} |" if alt else ""),
              "|---|---|---:|---:|---:|---:|---:|" + ("---:|" if alt else "")]
    cases = []
    for c in spec["cases"]:
        roes = list(np.linspace(c["roe_start"], c["roe_end"], years))
        v, tv = ri_value(roes, ke, g, payout, b0)
        total = v + add
        row = {"name": c["name"], "roe_start": c["roe_start"], "roe_end": c["roe_end"],
               "probability": c.get("probability"), "value": round(total, 2), "vs_price_pct": round((total / price - 1) * 100, 1),
               "implied_pb": round(v / b0, 2), "terminal_share_pct": round(tv / v * 100, 1), "story": c.get("story", "")}
        if alt:
            row["value_alt_ke"] = round(ri_value(roes, alt, g, payout, b0)[0] + add, 2)
        cases.append(row)
        lines.append(f"| {c['name']} | {c['roe_start']:.2%} → {c['roe_end']:.2%} | {c.get('probability', '—')} | "
                     f"{total:.2f} | {row['vs_price_pct']:+.1f}% | {row['implied_pb']:.2f}x | {row['terminal_share_pct']:.0f}% |"
                     + (f" {row['value_alt_ke']:.2f} |" if alt else ""))
    out["cases"] = cases
    probs = [c.get("probability") for c in cases]
    if all(isinstance(p, (int, float)) for p in probs) and abs(sum(probs) - 1) < 0.011:
        ev = sum(c["value"] * c["probability"] for c in cases)
        out["probability_weighted"] = round(ev, 2)
        lines += ["", f"**Probability-weighted value {ev:.2f}** ({(ev / price - 1) * 100:+.1f}% vs price {price:.2f})"]
    lines += ["", "Stories: " + "; ".join(f"**{c['name']}** — {c['story']}" for c in cases if c["story"]), ""]

    # sensitivity: Ke x long-run ROE on the base path start
    base = next((c for c in spec["cases"] if c["name"] in ("基准", "base", "Base")), spec["cases"][len(spec["cases"]) // 2])
    kes = [round(ke + d, 4) for d in (-0.02, -0.01, 0, 0.01, 0.02)]
    ends = [round(base["roe_end"] + d, 4) for d in (-0.02, -0.01, 0, 0.01, 0.02)]
    grid = [[round(ri_value(list(np.linspace(base["roe_start"], e, years)), k, g, payout, b0)[0] + add, 2) for e in ends]
            for k in kes]
    out["sensitivity"] = {"ke": kes, "roe_end": ends, "values": grid, "base_case": base["name"]}
    lines += [f"## Sensitivity: value per share, base path ROE start {base['roe_start']:.2%}", "",
              "| Ke \\ ROE end | " + " | ".join(f"{e:.1%}" for e in ends) + " |", "|---" * (len(ends) + 1) + "|"]
    for k, row in zip(kes, grid):
        lines.append(f"| {k:.2%} | " + " | ".join(f"{v:.2f}" for v in row) + " |")

    # what the price implies
    target = price - add
    implied_end = solve(lambda e: ri_value(list(np.linspace(base["roe_start"], e, years)), ke, g, payout, b0)[0],
                        0.0, 0.40, target)
    implied_ke = solve(lambda k: ri_value(list(np.linspace(base["roe_start"], base["roe_end"], years)), k, g, payout, b0)[0],
                       g + 0.005, 0.40, target)
    out["implied"] = {"roe_end": round(implied_end, 4), "ke": round(implied_ke, 4)}
    lines += ["", "## What the price implies", "",
              f"- Long-run ROE the price implies (base start, Ke {ke:.2%}): **{implied_end:.2%}**",
              f"- Cost of equity the price implies (base path): **{implied_ke:.2%}**", ""]

    # peer P/B-ROE regression
    pts = [(r["roe"], r["pb"], r["symbol"]) for r in (peers or {}).get("rows", [])
           if isinstance(r.get("roe"), (int, float)) and isinstance(r.get("pb"), (int, float)) and r["symbol"] != spec.get("symbol")]
    # The target is read on the same basis as the peers (its own Yahoo ROE and book value), as in the 600036 report.
    me = next((r for r in (peers or {}).get("rows", []) if r.get("symbol") == spec.get("symbol")), {})
    roe_me = me.get("roe") if isinstance(me.get("roe"), (int, float)) else spec.get("roe_now")
    bv_me = me.get("bvps") if isinstance(me.get("bvps"), (int, float)) else b0
    basis = "Yahoo ROE and book value, same basis as the peers" if me.get("roe") is not None else "spec roe_now and b0"
    if len(pts) >= 4 and roe_me:
        x = np.array([p[0] for p in pts])
        y = np.array([p[1] for p in pts])
        b, a = np.polyfit(x, y, 1)
        r2 = 1 - ((y - (a + b * x)) ** 2).sum() / ((y - y.mean()) ** 2).sum()
        pb_fit = a + b * float(roe_me)
        out["regression"] = {"slope": round(b, 4), "intercept": round(a, 4), "r2": round(float(r2), 3), "n": len(pts),
                             "roe": roe_me, "bvps": bv_me, "basis": basis, "pb_fit": round(pb_fit, 3),
                             "pb_actual": me.get("pb"), "value": round(pb_fit * bv_me, 2),
                             "points": [{"symbol": s, "roe": r, "pb": p} for r, p, s in pts]}
        lines += ["## Peer P/B on ROE", "",
                  f"P/B = {a:.3f} + {b:.3f} x ROE, R² {r2:.2f}, n = {len(pts)}. At ROE {roe_me:.2%} ({basis}): "
                  f"P/B {pb_fit:.3f}x x book value {bv_me:.2f} → value {pb_fit * bv_me:.2f} per share"
                  + (f" (actual P/B {me['pb']:.3f}x)." if isinstance(me.get("pb"), (int, float)) else "."), ""]

    open(prefix + ".md", "w", encoding="utf-8").write("\n".join(lines))
    json.dump(out, open(prefix + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
