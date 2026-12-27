"""Monte-Carlo backtest of the repo's strangle-rolling logic.

Every variant is run on the SAME simulated paths (common random numbers), so
the comparisons are paired and the differences are the strategy's, not noise's.

    python3 backtest/run_backtest.py --paths 1000
"""
import argparse
import os
import statistics as st
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import RunParams, run_cycle            # noqa: E402
from market import MarketParams, simulate_path     # noqa: E402

SCENARIOS = {
    "Quiet range": dict(realized_vol=0.10, implied_vol=0.14, drift=0.0),
    "Normal week": dict(realized_vol=0.13, implied_vol=0.14, drift=0.0),
    "High-vol chop": dict(realized_vol=0.24, implied_vol=0.22, drift=0.0),
    "Grinding uptrend": dict(realized_vol=0.12, implied_vol=0.14, drift=0.30),
    "Sharp selloff": dict(realized_vol=0.24, implied_vol=0.18, drift=-0.80,
                          jump_prob_per_day=0.30, jump_mean=-0.015, jump_vol=0.010),
    "Gap shock": dict(realized_vol=0.14, implied_vol=0.15, drift=0.0,
                      jump_prob_per_day=0.20, jump_mean=-0.030, jump_vol=0.015),
}

VARIANTS = ["hold", "strategy", "strategy_hedged"]
VARIANT_LABEL = {
    "hold": "Hold (no adjust)",
    "strategy": "Repo logic (naked)",
    "strategy_hedged": "Repo logic + 200pt wings",
}


def summarize(rows):
    pnl = [r["pnl"] for r in rows]
    margin = rows[0]["margin"]
    return {
        "n": len(rows),
        "mean": st.mean(pnl),
        "median": st.median(pnl),
        "stdev": st.pstdev(pnl),
        "win_rate": 100.0 * sum(1 for x in pnl if x > 0) / len(pnl),
        "p05": float(np.percentile(pnl, 5)),
        "p95": float(np.percentile(pnl, 95)),
        "worst": min(pnl),
        "best": max(pnl),
        "mean_dd": st.mean(r["min_mtm"] for r in rows),
        "worst_dd": min(r["min_mtm"] for r in rows),
        "rolls": st.mean(r["n_rolls"] for r in rows),
        "orders": st.mean(r["n_orders"] for r in rows),
        "costs": st.mean(r["costs"] for r in rows),
        "flat_pct": 100.0 * sum(1 for r in rows if r["flattened"]) / len(rows),
        "flat_day": st.mean(r["flatten_day"] for r in rows),
        "credit": st.mean(r["entry_credit"] for r in rows),
        "ret_on_margin": 100.0 * st.mean(pnl) / margin,
        "margin": margin,
        "loss_tail": st.mean([x for x in pnl if x < 0]) if any(x < 0 for x in pnl) else 0.0,
    }


def run_grid(paths, seed, scenarios=SCENARIOS, variants=VARIANTS, rp_overrides=None):
    out = {}
    for name, kw in scenarios.items():
        mp = MarketParams(**kw)
        rng = np.random.default_rng(seed)
        sims = [simulate_path(mp, rng) for _ in range(paths)]
        for v in variants:
            rp = RunParams(variant=v, **(rp_overrides or {}))
            out[(name, v)] = summarize([run_cycle(mp, rp, p) for p in sims])
    return out


def fmt_money(x):
    return f"{x:,.0f}"


def table_main(res, scenarios, variants):
    lines = [
        "| Scenario | Variant | Mean P&L | Median | Win% | 5th pct | Worst | Mean worst MTM | Rolls | Costs | Flat% | Exit day |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in scenarios:
        for v in variants:
            r = res[(s, v)]
            lines.append(
                f"| {s} | {VARIANT_LABEL[v]} | {fmt_money(r['mean'])} | {fmt_money(r['median'])} | "
                f"{r['win_rate']:.0f}% | {fmt_money(r['p05'])} | {fmt_money(r['worst'])} | "
                f"{fmt_money(r['mean_dd'])} | {r['rolls']:.1f} | {fmt_money(r['costs'])} | {r['flat_pct']:.0f}% | {r['flat_day']:.1f} |"
            )
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "REPORT.md"))
    ap.add_argument("--quick", action="store_true", help="skip the sensitivity sweeps")
    args = ap.parse_args()

    print(f"running {args.paths} paths x {len(SCENARIOS)} scenarios x {len(VARIANTS)} variants ...")
    res = run_grid(args.paths, args.seed)

    chunks = []
    chunks.append(f"## Headline results ({args.paths} paths per scenario, 1 lot = 75, NIFTY 24000)\n")
    chunks.append("P&L is rupees per cycle for a 1-lot strangle, after slippage and charges. "
                  "'Mean worst MTM' is the average of the worst mark-to-market point reached during "
                  "the cycle (intra-cycle pain, not the final number).\n")
    chunks.append(table_main(res, list(SCENARIOS), VARIANTS))

    chunks.append("\n### Return on (approximate) margin\n")
    chunks.append("| Scenario | Variant | Margin proxy | Mean P&L | Mean return |")
    chunks.append("|---|---|---:|---:|---:|")
    for s in SCENARIOS:
        for v in VARIANTS:
            r = res[(s, v)]
            chunks.append(f"| {s} | {VARIANT_LABEL[v]} | {fmt_money(r['margin'])} | "
                          f"{fmt_money(r['mean'])} | {r['ret_on_margin']:.2f}% |")

    if not args.quick:
        base = {"Normal week": SCENARIOS["Normal week"], "Sharp selloff": SCENARIOS["Sharp selloff"]}

        chunks.append("\n### Sensitivity: the 0.80 premium target\n")
        chunks.append("| Scenario | target_ratio | Mean P&L | Win% | Worst | Rolls |")
        chunks.append("|---|---:|---:|---:|---:|---:|")
        for ratio in (0.50, 0.65, 0.80, 1.00):
            r2 = run_grid(args.paths, args.seed, scenarios=base, variants=["strategy"],
                          rp_overrides={"target_ratio": ratio})
            for s in base:
                r = r2[(s, "strategy")]
                chunks.append(f"| {s} | {ratio:.2f} | {fmt_money(r['mean'])} | {r['win_rate']:.0f}% | "
                              f"{fmt_money(r['worst'])} | {r['rolls']:.1f} |")

        chunks.append("\n### Sensitivity: the 11:55 cutoff\n")
        chunks.append("| Scenario | Adjust window | Mean P&L | Win% | Worst | Rolls |")
        chunks.append("|---|---|---:|---:|---:|---:|")
        for label, bars in (("09:15-11:55 (as written)", 32), ("full session", 75)):
            r2 = run_grid(args.paths, args.seed, scenarios=base, variants=["strategy"],
                          rp_overrides={"adjust_until_bar": bars})
            for s in base:
                r = r2[(s, "strategy")]
                chunks.append(f"| {s} | {label} | {fmt_money(r['mean'])} | {r['win_rate']:.0f}% | "
                              f"{fmt_money(r['worst'])} | {r['rolls']:.1f} |")

        chunks.append("\n### Sensitivity: slippage on market orders\n")
        chunks.append("| Scenario | Half-spread | Mean P&L | Win% |")
        chunks.append("|---|---|---:|---:|")
        for label, frac, mn in (("tight (0.2%/0.10pt)", 0.002, 0.10),
                                ("base (0.5%/0.25pt)", 0.005, 0.25),
                                ("wide (1.5%/0.75pt)", 0.015, 0.75)):
            r2 = run_grid(args.paths, args.seed, scenarios=base, variants=["strategy"],
                          rp_overrides={"slippage_frac": frac, "slippage_min": mn})
            for s in base:
                r = r2[(s, "strategy")]
                chunks.append(f"| {s} | {label} | {fmt_money(r['mean'])} | {r['win_rate']:.0f}% |")

    report = "\n".join(chunks) + "\n"
    with open(args.out, "w") as f:
        f.write(report)
    print(report)
    print(f"written: {args.out}")


if __name__ == "__main__":
    main()
