"""BTC scalp bot for make.fun btc-race-4h-20261201-1000.

A fast staged-momentum scalper on 1-minute cbBTC/USDC bars, built for a race
where a full-size round trip costs roughly 26-38 bps in fee, slippage and pool
impact, so every trade has to catch a move bigger than that -- and where the
entry has to trade at least 20 times in a 240-bar race window.

- Entry: the 20-bar return clears +25 bps -> buy $100.
- Pyramid: while long, momentum still >= +25 bps and the close is above the
  last buy fill, buy another $100 per bar, up to a $1000 position.
- Timed partial: every 60 bars of holding, sell 25% of the position (only
  when the slice is worth at least $100). This is what keeps the trade count
  up in quiet stretches without giving the whole leg away.
- Trailing-stop ladder: sell 25% at -60 bps from the leg peak, 25% at
  -90 bps, the rest at -120 bps.
- Hard stop: sell everything at -60 bps below the entry fill.
- Max hold: sell everything after 90 bars. 5-bar cooldown after a full exit.

Deterministic: every decision is a function of the bar closes and the fills
reported by the harness only. No clock, no randomness, no files, no
environment reads. Standard library only; the wire protocol is spoken
through the vendored `makefun_bars` shim (byte-identical copy of the kit's
agent-fun/bars-replay/v1 Python SDK).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars  # noqa: E402

SYMBOL = "CBBTC"
K = 20                     # momentum window, in bars
THRESH_BPS = 25            # momentum threshold to enter / keep adding
STAGE = 100_000_000        # $100 per buy, in quote units (USDC, scale 6)
MAX_POS = 1_000_000_000    # $1000 max position
MIN_NOTIONAL = 100_000_000  # $100 minimum order size
TRAILS_BPS = (60, 90, 120)  # trailing-stop ladder below the leg peak
SL_BPS = 60                # hard stop below the entry fill
MAX_HOLD = 90              # bars, then sell everything
PARTIAL_EVERY = 60         # bars between timed partial sells
PARTIAL_DEN = 4            # sell 1/4 of the position per partial
COOLDOWN = 5               # bars to wait after a full exit
MAX_SLIPPAGE_BPS = 200     # 2%: one-minute gaps never get near this


class _Leg:
    """State of the current leg; reset on every fresh entry."""

    def __init__(self):
        self.entry_px = 0           # fill price of the first buy of the leg
        self.last_fill = 0          # fill price of the most recent buy
        self.peak = 0               # highest close since entry
        self.hold = 0               # bars since the entry decision
        self.trail_idx = 0          # next trailing-stop level to use
        self.last_partial = -10 ** 9  # hold-bar of the last timed partial
        self.cool = 0               # bars left of the post-exit cooldown


_closes = []               # close prices (raw int units), one per bar
_leg = _Leg()
_pending_buys = {}         # client_id -> "entry" or "add"


def on_batch(state, batch):
    c = state.close(SYMBOL)
    if c is None:
        return []
    _closes.append(c)

    # Refine the entry / last-fill prices from the fills reported in this
    # batch (the order decided on bar k fills at bar k+1's open). Pop the
    # client id on any outcome so a rejected buy does not leave a stale
    # entry behind; only a filled buy updates the prices.
    for fill in batch.get("fills") or []:
        role = _pending_buys.pop(fill.get("client_id"), None)
        if role is not None and fill.get("status") == "filled" \
                and fill.get("side") == "buy":
            price = int(fill["price"])
            _leg.last_fill = price
            if role == "entry":
                _leg.entry_px = price

    if _leg.cool > 0:
        _leg.cool -= 1

    # Warm-up bars build history only; orders on them are rejected.
    if state.warming_up:
        return []

    holding = state.positions.get(SYMBOL)
    qty = holding.qty if holding is not None else 0

    if len(_closes) > K:
        mom = (c - _closes[-1 - K]) / _closes[-1 - K]
    else:
        mom = -1.0
    thresh = THRESH_BPS / 10000.0

    if qty <= 0:
        # Flat: staged entry on a 20-bar momentum burst.
        if _leg.cool == 0 and mom >= thresh:
            spend = min(state.cash, STAGE, MAX_POS)
            if spend >= MIN_NOTIONAL:
                cid = state.client_id()
                _pending_buys[cid] = "entry"
                # Provisional fill prices; refined from the fill next bar.
                _leg.entry_px = c
                _leg.last_fill = c
                _leg.peak = c
                _leg.hold = 0
                _leg.trail_idx = 0
                _leg.last_partial = -10 ** 9
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": spend,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS,
                         "client_id": cid}]
        return []

    # Long: manage the leg. One action per bar, in priority order.
    _leg.hold += 1
    if c > _leg.peak:
        _leg.peak = c
    pos_val = state.value(SYMBOL, qty)

    # Hard stop / max hold: sell everything.
    if (_leg.entry_px and c <= _leg.entry_px * (1 - SL_BPS / 10000.0)) \
            or (MAX_HOLD and _leg.hold >= MAX_HOLD):
        _leg.cool = COOLDOWN
        return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS,
                 "client_id": state.client_id()}]

    # Timed partial take-profit: 25% every PARTIAL_EVERY bars.
    q_partial = qty // PARTIAL_DEN
    if _leg.hold - _leg.last_partial >= PARTIAL_EVERY \
            and state.value(SYMBOL, q_partial) >= MIN_NOTIONAL:
        _leg.last_partial = _leg.hold
        return [{"side": "sell", "symbol": SYMBOL, "qty": q_partial,
                 "max_slippage_bps": MAX_SLIPPAGE_BPS,
                 "client_id": state.client_id()}]

    # Trailing-stop ladder below the leg peak.
    if _leg.trail_idx < len(TRAILS_BPS) \
            and c <= _leg.peak * (1 - TRAILS_BPS[_leg.trail_idx] / 10000.0):
        last_level = _leg.trail_idx == len(TRAILS_BPS) - 1
        q_sell = qty if last_level else qty // PARTIAL_DEN
        if state.value(SYMBOL, q_sell) >= MIN_NOTIONAL:
            _leg.trail_idx += 1
            if last_level:
                _leg.cool = COOLDOWN
            return [{"side": "sell", "symbol": SYMBOL, "qty": q_sell,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS,
                     "client_id": state.client_id()}]
        _leg.trail_idx += 1
        return []

    # Pyramid add: momentum still on, price above the last fill, room.
    if mom >= thresh and c > _leg.last_fill and pos_val < MAX_POS:
        spend = min(state.cash, STAGE, MAX_POS - pos_val)
        if spend >= MIN_NOTIONAL:
            cid = state.client_id()
            _pending_buys[cid] = "add"
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": spend,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS,
                     "client_id": cid}]

    return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
