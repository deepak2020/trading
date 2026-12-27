# Backtest: short-strangle rolling logic from `shoonya_api_order.py`

> **This is a simulation, not a historical backtest.** There is no NIFTY option
> history in this repo and the sandbox this ran in cannot reach any market-data
> source, so the strategy's *exact decision logic* (`strategy.py`, a line-for-line
> port of `check_position()`) was run against a modelled option chain instead.
> The mechanics and the ranking of variants are robust; the rupee figures are
> model output, not market facts. Assumptions are listed in `backtest/README.md`.

## What the strategy turns out to be

It is a **risk reducer that pays for itself out of the credit**, not a source of
return. Against an unadjusted strangle on the same paths it compresses both
tails in every single scenario:

* normal week: median falls from **₹9,648 to ₹534**, but the average worst
  mark-to-market improves from **-₹10,787 to -₹2,584**;
* sharp selloff: worst case improves from **-₹225,093 to -₹71,521**.

It gives up roughly 95% of the theta to buy roughly a 4x reduction in pain.

## Five structural findings

**1. The trigger has no absolute floor, so it eventually always fires.**
`abs(CE - PE) > CE` is a pure ratio test (it means PE > 2x CE). Late in the week
both OTM premiums are small, and a 2:1 ratio between ₹4 and ₹1.50 is noise — but
it fires a full roll. The position therefore **self-liquidates in 95-100% of
cycles**, typically on day 2-4 of 5, surrendering the remaining theta. That, not
any market view, is what ends almost every cycle.

**2. It sells the untested side *into* the move.** A representative path
(`python3 backtest/trace_example.py`): spot falls, and the short call is
ratcheted down 24350 -> 24250 -> 24100 -> 23900 -> 23750 -> 23650, each roll
selling a call closer to a falling market. Credit goes up, but so does short
gamma right at spot, and the distance to the money shrinks to zero. When the
call strike finally meets the put strike the straddle branch flattens the book
and realises the loss on the tested leg. This is why **High-vol chop** is the
worst non-crash scenario for the logic (mean -₹2,043, 34% win): whipsaws get
rolled into repeatedly.

**3. It cannot help with the risk it is nominally there for.** In **Gap shock**
the damage lands before any 5-minute check can react; the mean is still
-₹10,907 and the worst -₹110,407. Rolling is a slow adjustment against a fast risk.

**4. The 0.80 constant is not the interesting number.** Sweeping it over
0.65 / 0.80 / 1.00 moves the mean by less than the noise; only 0.50 is clearly
worse, because it triples the roll count (18.6 vs 5.3) and pays for it in
market-order churn. The trigger, not the target, is what drives results.

**5. Costs are material because everything is `price_type='MKT'`.** The logic
pays ~₹340 of charges over ~11 market orders per cycle versus ~₹52 for holding,
and widening the assumed half-spread to 1.5% flips a normal week from **+₹448
to -₹361**. On this model the whole edge in benign conditions sits inside the
spread.

## The commented-out wings

Enabling the disabled +/-200 point hedges does what hedges do: the worst case
collapses from -₹225,093 to -₹6,826, and the mean goes negative in every
scenario except a quiet range. Whether that trade is worth it depends on the
margin relief, and the margin figures here are a crude proxy — treat the
return-on-margin table as indicative only.

## Verdict on expectancy

Under these assumptions the logic clears about **+₹4,500 per cycle in a quiet
week** on roughly ₹1.8 lakh of margin, roughly breaks even in a normal week, and
loses **₹2,000-₹11,000** in the stressed scenarios. Its overall expectancy is
therefore entirely a function of how often stressed weeks occur — which is the
one thing a simulation cannot tell you. Nothing here establishes a positive edge.

## Two live-code risks the simulation also surfaced

* `CEPrice`/`PEPrice` default to **0** (`shoonya_api_order.py:35-38`). If only
  one short leg is found — a partial fill, a manual close, one leg assigned —
  then `abs(0 - PE) > 0` is true and the strikes differ, so the CE branch fires
  and sends an order with `tradingsymbol=""` and `quantity=0`.
* If `cestrike < pestrike` (an inverted strangle, which repeated rolling can
  produce) the ladder loop body never runs and `cettradesymbol` is referenced
  before assignment -> `NameError` after the buy-back has already gone through,
  leaving the book one-legged and naked.

---

## Headline results (1500 paths per scenario, 1 lot = 75, NIFTY 24000)

P&L is rupees per cycle for a 1-lot strangle, after slippage and charges. 'Mean worst MTM' is the average of the worst mark-to-market point reached during the cycle (intra-cycle pain, not the final number).

| Scenario | Variant | Mean P&L | Median | Win% | 5th pct | Worst | Mean worst MTM | Rolls | Costs | Flat% | Exit day |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Quiet range | Hold (no adjust) | 5,558 | 9,648 | 83% | -14,140 | -46,847 | -4,725 | 0.0 | 52 | 0% | 5.0 |
| Quiet range | Repo logic (naked) | 4,530 | 4,307 | 84% | -2,646 | -11,368 | -1,026 | 5.7 | 355 | 95% | 4.0 |
| Quiet range | Repo logic + 200pt wings | 231 | -137 | 47% | -2,413 | -4,820 | -977 | 5.7 | 658 | 95% | 4.0 |
| Normal week | Hold (no adjust) | 1,330 | 9,648 | 71% | -29,027 | -71,386 | -10,787 | 0.0 | 52 | 0% | 5.0 |
| Normal week | Repo logic (naked) | 448 | 534 | 55% | -6,561 | -21,547 | -2,584 | 5.3 | 346 | 100% | 3.2 |
| Normal week | Repo logic + 200pt wings | -1,113 | -1,150 | 18% | -3,174 | -5,723 | -1,519 | 5.3 | 639 | 100% | 3.2 |
| High-vol chop | Hold (no adjust) | -4,419 | 6,377 | 56% | -70,200 | -153,048 | -29,956 | 0.0 | 68 | 0% | 5.0 |
| High-vol chop | Repo logic (naked) | -2,043 | -1,476 | 34% | -13,786 | -34,786 | -5,582 | 3.8 | 341 | 100% | 2.4 |
| High-vol chop | Repo logic + 200pt wings | -1,853 | -1,820 | 1% | -3,041 | -5,273 | -1,903 | 3.8 | 629 | 100% | 2.4 |
| Grinding uptrend | Hold (no adjust) | 1,445 | 9,648 | 71% | -29,224 | -74,270 | -9,671 | 0.0 | 52 | 0% | 5.0 |
| Grinding uptrend | Repo logic (naked) | 1,375 | 1,183 | 64% | -6,079 | -14,807 | -2,053 | 5.3 | 344 | 100% | 3.4 |
| Grinding uptrend | Repo logic + 200pt wings | -999 | -1,070 | 21% | -3,244 | -5,976 | -1,495 | 5.3 | 636 | 100% | 3.4 |
| Sharp selloff | Hold (no adjust) | -37,794 | -27,794 | 31% | -131,233 | -225,093 | -58,804 | 0.0 | 59 | 0% | 5.0 |
| Sharp selloff | Repo logic (naked) | -7,575 | -4,659 | 9% | -26,043 | -71,521 | -10,222 | 4.1 | 335 | 100% | 2.0 |
| Sharp selloff | Repo logic + 200pt wings | -2,090 | -1,939 | 0% | -3,765 | -6,826 | -2,157 | 4.1 | 618 | 100% | 2.0 |
| Gap shock | Hold (no adjust) | -29,534 | -11,931 | 41% | -125,892 | -256,244 | -44,210 | 0.0 | 54 | 0% | 5.0 |
| Gap shock | Repo logic (naked) | -10,907 | -2,370 | 32% | -52,787 | -110,407 | -13,529 | 4.5 | 323 | 100% | 2.7 |
| Gap shock | Repo logic + 200pt wings | -2,494 | -1,908 | 7% | -7,040 | -10,974 | -2,690 | 4.5 | 599 | 100% | 2.7 |

### Return on (approximate) margin

| Scenario | Variant | Margin proxy | Mean P&L | Mean return |
|---|---|---:|---:|---:|
| Quiet range | Hold (no adjust) | 180,000 | 5,558 | 3.09% |
| Quiet range | Repo logic (naked) | 180,000 | 4,530 | 2.52% |
| Quiet range | Repo logic + 200pt wings | 15,000 | 231 | 1.54% |
| Normal week | Hold (no adjust) | 180,000 | 1,330 | 0.74% |
| Normal week | Repo logic (naked) | 180,000 | 448 | 0.25% |
| Normal week | Repo logic + 200pt wings | 15,000 | -1,113 | -7.42% |
| High-vol chop | Hold (no adjust) | 180,000 | -4,419 | -2.45% |
| High-vol chop | Repo logic (naked) | 180,000 | -2,043 | -1.14% |
| High-vol chop | Repo logic + 200pt wings | 15,000 | -1,853 | -12.35% |
| Grinding uptrend | Hold (no adjust) | 180,000 | 1,445 | 0.80% |
| Grinding uptrend | Repo logic (naked) | 180,000 | 1,375 | 0.76% |
| Grinding uptrend | Repo logic + 200pt wings | 15,000 | -999 | -6.66% |
| Sharp selloff | Hold (no adjust) | 180,000 | -37,794 | -21.00% |
| Sharp selloff | Repo logic (naked) | 180,000 | -7,575 | -4.21% |
| Sharp selloff | Repo logic + 200pt wings | 15,000 | -2,090 | -13.93% |
| Gap shock | Hold (no adjust) | 180,000 | -29,534 | -16.41% |
| Gap shock | Repo logic (naked) | 180,000 | -10,907 | -6.06% |
| Gap shock | Repo logic + 200pt wings | 15,000 | -2,494 | -16.63% |

### Sensitivity: the 0.80 premium target

| Scenario | target_ratio | Mean P&L | Win% | Worst | Rolls |
|---|---:|---:|---:|---:|---:|
| Normal week | 0.50 | -432 | 43% | -26,029 | 18.6 |
| Sharp selloff | 0.50 | -10,224 | 4% | -84,785 | 10.7 |
| Normal week | 0.65 | 348 | 52% | -21,360 | 7.4 |
| Sharp selloff | 0.65 | -8,461 | 10% | -71,879 | 5.3 |
| Normal week | 0.80 | 448 | 55% | -21,547 | 5.3 |
| Sharp selloff | 0.80 | -7,575 | 9% | -71,521 | 4.1 |
| Normal week | 1.00 | 395 | 53% | -19,588 | 4.2 |
| Sharp selloff | 1.00 | -6,603 | 11% | -70,015 | 3.5 |

### Sensitivity: the 11:55 cutoff

| Scenario | Adjust window | Mean P&L | Win% | Worst | Rolls |
|---|---|---:|---:|---:|---:|
| Normal week | 09:15-11:55 (as written) | 448 | 55% | -21,547 | 5.3 |
| Sharp selloff | 09:15-11:55 (as written) | -7,575 | 9% | -71,521 | 4.1 |
| Normal week | full session | 19 | 46% | -5,732 | 6.0 |
| Sharp selloff | full session | -5,253 | 2% | -44,788 | 4.3 |

### Sensitivity: slippage on market orders

| Scenario | Half-spread | Mean P&L | Win% |
|---|---|---:|---:|
| Normal week | tight (0.2%/0.10pt) | 691 | 58% |
| Sharp selloff | tight (0.2%/0.10pt) | -7,245 | 11% |
| Normal week | base (0.5%/0.25pt) | 448 | 55% |
| Sharp selloff | base (0.5%/0.25pt) | -7,575 | 9% |
| Normal week | wide (1.5%/0.75pt) | -361 | 47% |
| Sharp selloff | wide (1.5%/0.75pt) | -8,674 | 7% |
