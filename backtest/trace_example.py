"""Print the roll-by-roll decisions on a single simulated path.

Useful for checking that strategy.py behaves like the live script before
trusting any aggregate number.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from market import BARS_PER_DAY, Chain, MarketParams, simulate_path  # noqa: E402
from strategy import decide                                          # noqa: E402

mp = MarketParams(realized_vol=0.13, implied_vol=0.14)
path = simulate_path(mp, np.random.default_rng(int(sys.argv[1]) if len(sys.argv) > 1 else 7))
ch = Chain(mp)
ce_k = ch.round_strike(mp.spot0 * 1.015)
pe_k = ch.round_strike(mp.spot0 * 0.985)
print(f"entry: short CE {ce_k} @ {ch.price(mp.spot0, 0, ce_k, 'CE'):.2f}  "
      f"short PE {pe_k} @ {ch.price(mp.spot0, 0, pe_k, 'PE'):.2f}")

for bar in range(1, ch.total_bars + 1):
    intraday = bar % BARS_PER_DAY
    if intraday == 0 or intraday > 32:
        continue
    s = float(path[bar])
    c, p = ch.price(s, bar, ce_k, "CE"), ch.price(s, bar, pe_k, "PE")
    acts = decide({"strike": ce_k, "ltp": c}, {"strike": pe_k, "ltp": p},
                  lambda right, k: ch.price(s, bar, k, right))
    if not acts:
        continue
    print(f"day {bar // BARS_PER_DAY + 1} bar {bar:3d} spot {s:8.1f} | "
          f"CE {ce_k}@{c:7.2f}  PE {pe_k}@{p:7.2f}  ratio {max(c, p) / min(c, p):4.2f} -> {acts}")
    if all(a[0] == "BUY" for a in acts):
        print("   -> flat, cycle over")
        break
    for side, right, k in acts:
        if side == "SELL":
            if right == "CE":
                ce_k = k
            else:
                pe_k = k
