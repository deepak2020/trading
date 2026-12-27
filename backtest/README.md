# Backtest harness for `shoonya_api_order.py`

## What this is, and what it is not

The repo's live script has no historical data and no entry logic — it only
adjusts a short strangle that already exists. There is also no NIFTY option
history in this repo, so **this harness does not backtest the strategy against
real market data.** It runs the strategy's *exact decision logic* against a
simulated option chain, which answers mechanical questions (how often does it
trigger, what does the rolling do to the P&L distribution, how much do the
market orders cost, does the disabled hedge matter) but **cannot** tell you the
strategy's real historical edge. For that you need real per-strike option
quotes — see "Plugging in real data" below.

## Files

| File | Role |
|---|---|
| `strategy.py` | Port of `check_position()`. Pure function: legs + chain → orders. No broker calls. |
| `bs.py` | Black-Scholes + a put-skewed IV surface (no scipy). |
| `market.py` | 5-minute GBM/jump path for NIFTY, and the option chain priced off it. |
| `engine.py` | One weekly cycle: entry, 5-minute adjustment loop, expiry settlement, costs. |
| `run_backtest.py` | Monte Carlo over scenarios and variants; writes `REPORT.md`. |

```
python3 backtest/run_backtest.py --paths 1500          # full run with sweeps
python3 backtest/run_backtest.py --paths 300 --quick   # fast
```

## Assumptions (all of these are choices, not facts)

**Supplied, because the repo doesn't have them**

- **Entry.** Short 1 lot CE and 1 lot PE at the strikes nearest ±1.5% from
  spot, at the start of a 5-session weekly cycle. The repo never opens a
  position, so this had to be invented. It is identical across variants, so
  the comparisons remain paired.
- **No re-entry.** Once the logic flattens the position, the cycle is over —
  that is what the live script does (with no short legs it finds nothing).

**Market model**

- NIFTY at 24,000, 50-point strikes, 75-unit lot, weekly expiry 5 sessions out,
  European cash settlement at intrinsic.
- Spot is GBM at `realized_vol`, with optional intraday jumps.
- The chain is priced at `implied_vol`, separate from realized — their gap is
  the variance risk premium a short strangle actually earns.
- ATM IV rises as spot falls (`vol_beta=1.5`: a −2% move adds 3 vol points).
  Without this a short strangle backtest flatters itself badly.
- Put skew (`skew=1.0`, ~1 vol point per 1% of downside moneyness). This one
  matters more than it looks: the strategy triggers on the **ratio** of CE to
  PE premium, and skew shifts that ratio directly.
- Premiums are floored at the 0.05 tick, as on the exchange.

**Execution**

- The script sends `price_type='MKT'` for everything, so every fill pays a
  half-spread: `max(0.25 pt, 0.5% of premium)`, swept in the sensitivity table.
- Charges: ₹20/order + 0.12% of premium turnover (STT, exchange, GST, SEBI,
  stamp, approximated as one number).
- Roll *selection* uses mid prices (the script reads `lp`), the *fill* pays the
  spread. Real `lp` is a last-traded print that can be stale on far strikes.
- Adjustments only between 09:15 and 11:55, matching the script's cutoff.
- Margin is a crude proxy: 10% of notional for the naked strangle, wing width
  for the hedged version. Return-on-margin numbers are indicative only.

**Not modelled**

Liquidity limits and partial fills, real bid-ask depth on far strikes, the
broker's margin calls and square-off, vol term structure, the Tuesday/Thursday
expiry-day gamma regime specifically, STT on exercised ITM options, overnight
gaps as distinct from intraday moves, and the live script's re-login every 300s
failing.

## Plugging in real data

`engine.run_cycle` only touches the market through two things: a `path` array
of spot prices, and `Chain.price(spot, bar, strike, right)`. Replace `Chain`
with one that reads real quotes (per-minute, per-strike, from the broker's
`get_time_price_series`, or any vendor dump) keyed by `(timestamp, strike,
right)`, and the same engine and the same `strategy.py` run unchanged on real
history. Nothing above that line needs to change.
