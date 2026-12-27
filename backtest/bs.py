"""Black-Scholes pricing and a simple strike-dependent IV surface.

Scalar implementations: the backtest loops over thousands of 5-minute bars and
calls these a few times per bar, which is far cheaper with `math` than with
numpy scalars. No scipy dependency (math.erf gives the normal CDF).
"""
import math

_SQRT2 = math.sqrt(2.0)
TICK = 0.05  # exchange tick: an option cannot be quoted below 0.05


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / _SQRT2))


def bs_price(S: float, K: float, T: float, r: float, sigma: float, is_call: bool) -> float:
    """European option price, floored at the 0.05 tick like a real quote."""
    if T <= 0.0:
        intrinsic = max(S - K, 0.0) if is_call else max(K - S, 0.0)
        return intrinsic
    sigma = max(sigma, 1e-6)
    sqrtT = math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * sqrtT)
    d2 = d1 - sigma * sqrtT
    disc = math.exp(-r * T)
    if is_call:
        px = S * norm_cdf(d1) - K * disc * norm_cdf(d2)
    else:
        px = K * disc * norm_cdf(-d2) - S * norm_cdf(-d1)
    return max(px, TICK)


def bs_delta(S: float, K: float, T: float, r: float, sigma: float, is_call: bool) -> float:
    if T <= 0.0:
        if is_call:
            return 1.0 if S > K else 0.0
        return -1.0 if S < K else 0.0
    sigma = max(sigma, 1e-6)
    d1 = (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * math.sqrt(T))
    return norm_cdf(d1) if is_call else norm_cdf(d1) - 1.0


def iv_at(K: float, F: float, atm_iv: float, skew: float, curv: float,
          floor: float = 0.04, cap: float = 1.50) -> float:
    """IV for a strike, as vol points off ATM.

    m = ln(K/F). `skew` is vol points per unit of -m, so a positive skew makes
    downside strikes richer than upside ones (NIFTY's usual put skew). This
    matters a lot here: the strategy triggers on the *ratio* of CE to PE
    premium, which skew directly shifts.
    """
    m = math.log(K / F)
    iv = atm_iv - skew * m + curv * m * m
    return min(max(iv, floor), cap)
