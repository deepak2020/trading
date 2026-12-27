"""Faithful port of check_position() from shoonya_api_order.py.

The live script reads positions from the broker, finds the short CE and PE legs,
and on a premium divergence rolls the *decayed* (untested) leg inward to the
strike whose premium is closest to 80% of the tested leg's premium. If both
legs sit on the same strike it just buys both back.

`decide()` reproduces that decision exactly, including:
  * trigger  abs(CE - PE) > CE   (i.e. PE > 2*CE)  -> roll the CE down
  * trigger  abs(CE - PE) > PE   (i.e. CE > 2*PE)  -> roll the PE up
  * the ladder starting *at* the leg's own strike and stepping 50 toward the
    other leg's strike, inclusive of the other leg's strike
  * `closest_value` tie-breaking (numpy argmin -> first minimum)
  * equal strikes -> buy back both legs, no re-entry

Actions are ("BUY"|"SELL", "CE"|"PE", strike).
"""

TARGET_RATIO = 0.80
STRIKE_STEP = 50


def _closest_index(values, target):
    """numpy argmin on |values - target|: first minimum wins, as in the repo."""
    best_i, best_d = 0, abs(values[0] - target)
    for i in range(1, len(values)):
        d = abs(values[i] - target)
        if d < best_d:
            best_i, best_d = i, d
    return best_i


def decide(ce, pe, price_at, target_ratio=TARGET_RATIO, step=STRIKE_STEP):
    """ce/pe: dicts {'strike': int, 'ltp': float} for the short legs (or None).

    price_at(right, strike) -> premium, standing in for searchscrip+get_quotes.
    """
    if ce is None or pe is None:
        return []

    ce_ltp, pe_ltp = ce["ltp"], pe["ltp"]
    ce_k, pe_k = ce["strike"], pe["strike"]
    diff = abs(ce_ltp - pe_ltp)

    # --- put side tested, call side has decayed: roll the CE down ---------
    if diff > ce_ltp and ce_k != pe_k:
        actions = [("BUY", "CE", ce_k)]
        ladder, prices = [], []
        i = ce_k
        while i >= pe_k:
            ladder.append(i)
            prices.append(price_at("CE", i))
            i -= step
        if ladder:
            k = ladder[_closest_index(prices, target_ratio * pe_ltp)]
            actions.append(("SELL", "CE", k))
        return actions

    # --- call side tested, put side has decayed: roll the PE up -----------
    if diff > pe_ltp and ce_k != pe_k:
        actions = [("BUY", "PE", pe_k)]
        ladder, prices = [], []
        i = pe_k
        while i <= ce_k:
            ladder.append(i)
            prices.append(price_at("PE", i))
            i += step
        if ladder:
            k = ladder[_closest_index(prices, target_ratio * ce_ltp)]
            actions.append(("SELL", "PE", k))
        return actions

    # --- strikes have converged to a straddle: flatten --------------------
    if ce_k == pe_k and (diff > ce_ltp or diff > pe_ltp):
        return [("BUY", "PE", pe_k), ("BUY", "CE", ce_k)]

    return []
