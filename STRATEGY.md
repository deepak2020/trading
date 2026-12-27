# Strategy specification: premium-balanced short-strangle rolling (NIFTY weekly options)

Reverse-engineered from `shoonya_api_order.py`. Self-contained: no other file is
needed to implement or analyse it. A dependency-free reference implementation of
the decision function is at `backtest/strategy.py`.

## 1. Instrument and position

| Item | Value |
|---|---|
| Underlying | NIFTY index |
| Instruments | Weekly index options on NSE F&O (`exchange='NFO'`), European, cash-settled |
| Strike grid | 50 points |
| Lot size | 75 (was 50 before Nov 2024) |
| Position | Short strangle: 1 short CE above spot + 1 short PE below spot |
| Product | `'M'` (NRML) — carried across sessions, not intraday MIS |
| Order type | `'MKT'` market orders for everything, `retention='DAY'`, `discloseqty=0` |

## 2. Entry — NOT DEFINED IN THE SOURCE

The script contains **no entry logic**. It only adjusts a short strangle that
already exists in the account. Any implementation must supply its own entry
rule (strike selection, timing, sizing). Treat this as a required input, not a
detail. If no short CE/PE pair is present the logic does nothing.

## 3. State read each cycle

From the broker's positions, select legs with `netqty < 0` and classify by
whether the display name contains `CE` or `PE`. For each side record:

- `ltp`   — last traded price of the leg
- `strike` — parsed as the **last 5 characters of the trading symbol**, as an int
- `qty`   — `abs(netqty)`

Both a CE and a PE leg are required; the logic is undefined with one leg
(see §8).

## 4. Decision rules

Let `d = abs(CE_ltp - PE_ltp)`.

| Rule | Condition | Action |
|---|---|---|
| **R1** | `d > CE_ltp` **and** `CE_strike != PE_strike` | Roll the **CE down** (§5) |
| **R2** | `d > PE_ltp` **and** `CE_strike != PE_strike` | Roll the **PE up** (§5) |
| **R3** | `CE_strike == PE_strike` **and** (`d > CE_ltp` **or** `d > PE_ltp`) | Buy back **both** legs at market. Position is flat. No re-entry. |

Algebraically, with both premiums positive:

- `d > CE_ltp`  ⟺  `PE_ltp > 2 × CE_ltp`  (put side tested, call side decayed)
- `d > PE_ltp`  ⟺  `CE_ltp > 2 × PE_ltp`  (call side tested, put side decayed)

so **R1 and R2 are mutually exclusive**. The trigger is a pure *ratio* test with
no absolute floor and no reference to spot, strike distance, delta or time left.

## 5. Roll procedure

Roll the **untested (decayed)** leg inward, toward the tested leg's strike.

**R1 — roll the CE down:**
1. Buy back the existing short CE at market, quantity `CE_qty`.
2. Build a ladder of candidate strikes `K` from `CE_strike` down to `PE_strike`
   inclusive, step −50. Quote each `K` as a CE.
3. Target premium `T = 0.80 × PE_ltp`. Choose `K*` minimising `|premium(K) − T|`.
   **Ties take the first minimum in scan order**, i.e. the *highest* strike.
4. Sell `K*` CE at market, quantity `CE_qty`.

**R2 — roll the PE up:** mirror image. Buy back the PE; ladder from `PE_strike`
up to `CE_strike` inclusive, step +50; target `T = 0.80 × CE_ltp`; ties take the
*lowest* strike; sell `K*` PE at market, quantity `PE_qty`.

Note the ladder includes the leg's own current strike, so a roll can in
principle re-sell the strike just bought back, and it includes the opposite
leg's strike, so repeated rolls converge the two strikes onto each other — at
which point R3 fires and liquidates.

## 6. Exits

Only two: **R3** (strikes converged and the ratio test still holds), or weekly
expiry. There is **no stop-loss, no profit target, no delta or distance-based
exit, no time-based exit, and no re-entry** after R3.

## 7. Scheduling

- Log in fresh (TOTP 2FA), then evaluate, **every 300 seconds**.
- Loop terminates when local clock passes **11:55** (the source compares
  `datetime.now().time()` against `datetime(2222, 5, 17, 11, 55, 0).time()`;
  the year is discarded, so the effective cutoff is 11:55 local time). Started
  after 11:55, it exits on the first tick.
- Consequence: the position is adjusted only in the morning window and then
  carried unmanaged, including overnight.

## 8. Known defects in the source implementation

1. **Single-leg blow-up.** `CEPrice`/`PEPrice` initialise to `0`. With only one
   short leg present, `abs(0 − PE) > 0` is true and the strikes differ, so R1
   fires and sends an order with `tradingsymbol=""` and `quantity=0`.
2. **Inverted strangle → NameError.** If `CE_strike < PE_strike`, the R1 ladder
   loop body never executes and the new-strike variable is referenced before
   assignment — *after* the buy-back has already filled, leaving one naked leg.
3. **Strike parsing** assumes 5-digit strikes (`tsym[-5:]`).
4. No order-fill confirmation, no retry, no reconciliation between the buy-back
   and the replacement sell. A failure between the two legs leaves the book
   one-sided.

## 9. Optional hedge (present but commented out)

Buy a long wing **200 points** outside each short leg, converting the strangle
into an iron condor. Disabled in the committed code, so the position as shipped
runs naked.

## 10. Parameters

| Name | Value in source | Where |
|---|---|---|
| Premium target ratio | `0.80` | roll target |
| Trigger ratio | `2.0` (implicit in `d > ltp`) | R1/R2 |
| Strike step | `50` | ladder |
| Wing width | `200` | disabled hedge |
| Poll interval | `300 s` | scheduler |
| Daily cutoff | `11:55` local | scheduler |

## 11. Reference pseudocode

```
every 300s, until local_time > 11:55:
    legs = short legs from positions            # netqty < 0
    ce, pe = legs.CE, legs.PE
    if ce is None or pe is None: return
    d = abs(ce.ltp - pe.ltp)

    if d > ce.ltp and ce.strike != pe.strike:
        buy_mkt(CE, ce.strike, ce.qty)
        ladder = range(ce.strike, pe.strike - 1, -50)
        k = argmin_first(ladder, key=|quote(CE, k) - 0.80 * pe.ltp|)
        sell_mkt(CE, k, ce.qty)

    elif d > pe.ltp and ce.strike != pe.strike:
        buy_mkt(PE, pe.strike, pe.qty)
        ladder = range(pe.strike, ce.strike + 1, +50)
        k = argmin_first(ladder, key=|quote(PE, k) - 0.80 * ce.ltp|)
        sell_mkt(PE, k, pe.qty)

    elif ce.strike == pe.strike and (d > ce.ltp or d > pe.ltp):
        buy_mkt(PE, pe.strike, pe.qty)
        buy_mkt(CE, ce.strike, ce.qty)          # flat, no re-entry
```

## 12. Behavioural notes (from simulation, not real data)

Established by running this exact logic over a modelled option chain — see
`backtest/REPORT.md`; these are mechanical properties, not historical results.

- It is a **risk reducer, not an edge**: it compresses both tails of the
  strangle's P&L, surrendering most of the theta to do so.
- The floorless ratio trigger means that **late in the cycle, when both
  premiums are small, noise fires full rolls**. The position self-liquidates via
  R3 in 95–100% of cycles, typically before expiry.
- Each roll **sells the untested side into the move**, increasing short gamma
  at spot and shortening the distance to the money. Whipsaw markets are the
  worst non-crash case.
- Gap risk is unaddressed: the damage lands between 5-minute checks.
- Every fill is a market order; the benign-case edge is comparable in size to
  the bid-ask spread paid.
