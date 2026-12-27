"""Synthetic NIFTY path + option chain used as the backtest's market.

The chain is priced off Black-Scholes with:
  * a separate *realized* vol (what the path actually does) and *implied* vol
    (what the chain is priced at) -- their gap is the variance risk premium a
    short strangle lives on;
  * a leverage effect: ATM IV rises as spot falls (`vol_beta`), which is what
    actually hurts a short strangle in a selloff;
  * a put-skewed vol surface, since the strategy keys on CE-vs-PE premium.
"""
import math
from dataclasses import dataclass, field

import numpy as np

from bs import bs_price, iv_at

BARS_PER_DAY = 75          # 09:15-15:30 in 5-minute bars
TRADING_DAYS_PER_YEAR = 252
BARS_PER_YEAR = BARS_PER_DAY * TRADING_DAYS_PER_YEAR


@dataclass
class MarketParams:
    spot0: float = 24000.0
    strike_step: int = 50
    days_to_expiry: int = 5            # weekly cycle: enter Fri, expire Thu
    realized_vol: float = 0.13         # annualized, what the path does
    implied_vol: float = 0.14          # annualized ATM IV at entry
    drift: float = 0.0                 # annualized
    vol_beta: float = 1.5              # ATM IV points per unit of spot return
    skew: float = 1.0                  # vol points per unit of -ln(K/F)
    curv: float = 2.0
    rate: float = 0.065
    jump_prob_per_day: float = 0.0     # chance of a gap/shock on a given day
    jump_mean: float = 0.0             # log-return mean of the shock
    jump_vol: float = 0.0
    iv_floor: float = 0.06
    iv_cap: float = 0.80


def simulate_path(p: MarketParams, rng: np.random.Generator) -> np.ndarray:
    """5-minute spot path of length days*BARS_PER_DAY + 1 (inclusive of entry)."""
    n = p.days_to_expiry * BARS_PER_DAY
    dt = 1.0 / BARS_PER_YEAR
    sig = p.realized_vol
    shocks = rng.standard_normal(n)
    log_ret = (p.drift - 0.5 * sig * sig) * dt + sig * math.sqrt(dt) * shocks

    if p.jump_prob_per_day > 0.0:
        for d in range(p.days_to_expiry):
            if rng.random() < p.jump_prob_per_day:
                # land the shock somewhere inside that session
                b = d * BARS_PER_DAY + int(rng.integers(0, BARS_PER_DAY))
                log_ret[b] += p.jump_mean + p.jump_vol * rng.standard_normal()

    path = np.empty(n + 1)
    path[0] = p.spot0
    path[1:] = p.spot0 * np.exp(np.cumsum(log_ret))
    return path


class Chain:
    """Prices a strike ladder at a point in time."""

    def __init__(self, p: MarketParams):
        self.p = p
        self.total_bars = p.days_to_expiry * BARS_PER_DAY

    def time_to_expiry(self, bar: int) -> float:
        return max((self.total_bars - bar) / BARS_PER_YEAR, 0.0)

    def atm_iv(self, spot: float) -> float:
        ret = spot / self.p.spot0 - 1.0
        iv = self.p.implied_vol - self.p.vol_beta * ret
        return min(max(iv, self.p.iv_floor), self.p.iv_cap)

    def price(self, spot: float, bar: int, strike: float, right: str) -> float:
        p = self.p
        T = self.time_to_expiry(bar)
        if T <= 0.0:
            return max(spot - strike, 0.0) if right == "CE" else max(strike - spot, 0.0)
        F = spot * math.exp(p.rate * T)
        iv = iv_at(strike, F, self.atm_iv(spot), p.skew, p.curv)
        return bs_price(spot, strike, T, p.rate, iv, right == "CE")

    def round_strike(self, x: float) -> int:
        step = self.p.strike_step
        return int(round(x / step) * step)
