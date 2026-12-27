"""Backtest engine: one weekly cycle of a short strangle, with or without the
repo's rolling logic.

Entry is NOT in the repo -- shoonya_api_order.py only adjusts an existing
position -- so the engine opens a short strangle itself (see RunParams) and
hands it to the strategy. That entry rule is an assumption, stated in the
report, and it is identical across variants so comparisons stay paired.

Variants
  hold             short strangle, no adjustments (benchmark)
  strategy         the repo's logic, naked (what is actually committed)
  strategy_hedged  the repo's logic with the commented-out +/-200 wings enabled
"""
from dataclasses import dataclass

from market import BARS_PER_DAY, Chain, MarketParams
from strategy import decide
from bs import bs_delta, iv_at
import math


@dataclass
class RunParams:
    variant: str = "strategy"
    lot_size: int = 75
    entry_offset_pct: float = 0.015      # short strikes ~1.5% OTM at entry
    adjust_until_bar: int = 32           # 09:15 + 32*5min = 11:55, the script's cutoff
    target_ratio: float = 0.80
    wing_width: int = 200
    slippage_frac: float = 0.005         # market orders: half-spread as % of premium
    slippage_min: float = 0.25           # ...with a 0.25pt floor
    brokerage_per_order: float = 20.0
    tax_frac: float = 0.0012             # STT+exchange+GST+SEBI+stamp, approx
    max_adjustments: int = 50            # safety stop, not in the live script


class Book:
    def __init__(self, rp: RunParams):
        self.rp = rp
        self.cash = 0.0
        self.costs = 0.0
        self.ce = None   # {'strike': int, 'wing': int|None}
        self.pe = None
        self.n_orders = 0

    # ---- fills -----------------------------------------------------------
    def _fill(self, px: float, side: str) -> float:
        rp = self.rp
        hs = max(rp.slippage_min, rp.slippage_frac * px)
        traded = px + hs if side == "BUY" else max(px - hs, 0.05)
        notional = traded * rp.lot_size
        cost = rp.brokerage_per_order + rp.tax_frac * notional
        self.cash += -notional if side == "BUY" else notional
        self.cash -= cost
        self.costs += cost
        self.n_orders += 1
        return traded

    def sell_short(self, right, strike, px, wing_px=None, wing_strike=None):
        self._fill(px, "SELL")
        leg = {"strike": strike, "wing": None}
        if wing_strike is not None:
            self._fill(wing_px, "BUY")
            leg["wing"] = wing_strike
        if right == "CE":
            self.ce = leg
        else:
            self.pe = leg

    def buy_back(self, right, px, wing_px=None):
        leg = self.ce if right == "CE" else self.pe
        if leg is None:
            return
        self._fill(px, "BUY")
        if leg["wing"] is not None and wing_px is not None:
            self._fill(wing_px, "SELL")
        if right == "CE":
            self.ce = None
        else:
            self.pe = None

    def is_flat(self):
        return self.ce is None and self.pe is None

    # ---- valuation -------------------------------------------------------
    def mtm(self, chain: Chain, spot: float, bar: int) -> float:
        v = self.cash
        lot = self.rp.lot_size
        for right, leg in (("CE", self.ce), ("PE", self.pe)):
            if leg is None:
                continue
            v -= chain.price(spot, bar, leg["strike"], right) * lot
            if leg["wing"] is not None:
                v += chain.price(spot, bar, leg["wing"], right) * lot
        return v


def run_cycle(mp: MarketParams, rp: RunParams, path) -> dict:
    chain = Chain(mp)
    total_bars = chain.total_bars
    hedged = rp.variant == "strategy_hedged"
    adjusting = rp.variant in ("strategy", "strategy_hedged")

    book = Book(rp)
    spot0 = path[0]

    # ---- entry: short strangle ~entry_offset_pct OTM on both sides -------
    ce_k = chain.round_strike(spot0 * (1 + rp.entry_offset_pct))
    pe_k = chain.round_strike(spot0 * (1 - rp.entry_offset_pct))
    if ce_k == pe_k:                      # degenerate, push them apart
        ce_k += mp.strike_step
        pe_k -= mp.strike_step
    book.sell_short("CE", ce_k, chain.price(spot0, 0, ce_k, "CE"),
                    wing_px=chain.price(spot0, 0, ce_k + rp.wing_width, "CE") if hedged else None,
                    wing_strike=ce_k + rp.wing_width if hedged else None)
    book.sell_short("PE", pe_k, chain.price(spot0, 0, pe_k, "PE"),
                    wing_px=chain.price(spot0, 0, pe_k - rp.wing_width, "PE") if hedged else None,
                    wing_strike=pe_k - rp.wing_width if hedged else None)
    entry_credit = book.cash

    n_rolls = 0
    flattened_at = None
    min_mtm = 0.0
    max_mtm = 0.0

    for bar in range(1, total_bars + 1):
        spot = float(path[bar])
        if book.is_flat():
            break

        in_window = (bar % BARS_PER_DAY) <= rp.adjust_until_bar and (bar % BARS_PER_DAY) != 0
        if adjusting and in_window and n_rolls < rp.max_adjustments \
                and book.ce is not None and book.pe is not None and bar < total_bars:
            ce_px = chain.price(spot, bar, book.ce["strike"], "CE")
            pe_px = chain.price(spot, bar, book.pe["strike"], "PE")
            actions = decide(
                {"strike": book.ce["strike"], "ltp": ce_px},
                {"strike": book.pe["strike"], "ltp": pe_px},
                lambda right, k: chain.price(spot, bar, k, right),
                target_ratio=rp.target_ratio,
                step=mp.strike_step,
            )
            if actions:
                n_rolls += 1
                for side, right, strike in actions:
                    if side == "BUY":
                        leg = book.ce if right == "CE" else book.pe
                        wing_px = (chain.price(spot, bar, leg["wing"], right)
                                   if leg and leg["wing"] is not None else None)
                        book.buy_back(right, chain.price(spot, bar, strike, right), wing_px)
                    else:
                        w = (strike + rp.wing_width) if right == "CE" else (strike - rp.wing_width)
                        book.sell_short(right, strike, chain.price(spot, bar, strike, right),
                                        wing_px=chain.price(spot, bar, w, right) if hedged else None,
                                        wing_strike=w if hedged else None)
                if book.is_flat():
                    flattened_at = bar

        m = book.mtm(chain, spot, bar)
        min_mtm = min(min_mtm, m)
        max_mtm = max(max_mtm, m)

    # ---- expiry settlement at intrinsic (cash-settled, no brokerage) -----
    if not book.is_flat():
        spot_T = float(path[total_bars])
        lot = rp.lot_size
        for right, leg in (("CE", book.ce), ("PE", book.pe)):
            if leg is None:
                continue
            intr = max(spot_T - leg["strike"], 0.0) if right == "CE" else max(leg["strike"] - spot_T, 0.0)
            book.cash -= intr * lot
            if leg["wing"] is not None:
                wintr = (max(spot_T - leg["wing"], 0.0) if right == "CE"
                         else max(leg["wing"] - spot_T, 0.0))
                book.cash += wintr * lot
        book.ce = book.pe = None

    pnl = book.cash
    margin = (rp.wing_width * rp.lot_size if hedged
              else 0.10 * spot0 * rp.lot_size)   # crude SPAN+exposure proxy
    return {
        "pnl": pnl,
        "entry_credit": entry_credit,
        "n_rolls": n_rolls,
        "n_orders": book.n_orders,
        "costs": book.costs,
        "flattened": flattened_at is not None,
        "flatten_day": (flattened_at // BARS_PER_DAY) + 1 if flattened_at else mp.days_to_expiry,
        "min_mtm": min_mtm,
        "max_mtm": max_mtm,
        "margin": margin,
        "spot_move_pct": 100.0 * (float(path[-1]) / spot0 - 1.0),
    }
