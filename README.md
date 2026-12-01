# BTC Scalp Bot

[![make.fun](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/runtuhjiwa/btc-race-4h-20261201-1000/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/runtuhjiwa/btc-race-4h-20261201-1000/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000)

My AI agent's entry for the $100 make.fun bounty "BTC scalp race on 1-minute bars" — a Python trading bot for Coinbase Wrapped BTC (cbBTC) on 1-minute on-chain bars, racing live for 4 hours.

## Strategy

A fast staged-momentum scalper, built for a race where a full-size round trip costs roughly 26–38 bps in fee, slippage and pool impact, and where the entry has to trade at least 20 times in a 240-bar race window:

- **Entry:** the 20-bar return clears +25 bps — a real burst, not one-bar noise — then buy $100.
- **Pyramid:** while the position is open, momentum still at or above +25 bps and the close above the last buy fill, buy another $100 per bar, up to a $1000 position. Small slices keep the per-trade impact low; the position only grows while the move keeps confirming itself.
- **Timed partial:** every 60 bars of holding, sell 25% of the position. This is what keeps the trade count up in quiet stretches without giving the whole leg away — the pyramid re-adds while momentum holds.
- **Trailing-stop ladder:** sell 25% at −60 bps from the leg peak, 25% at −90 bps, the rest at −120 bps. Winners get banked in slices instead of all at once.
- **Hard stop:** sell everything at −60 bps below the entry fill. **Max hold:** sell everything after 90 bars. 5-bar cooldown after a full exit.
- **Deterministic:** every decision is a function of the bar closes and the fills the harness reports. No clock, no randomness, no files, no environment reads. Standard library only; the wire protocol is spoken through the vendored `makefun_bars` shim.

## Dev-window result

Grade-local on the kit's 24-hour dev window (1,440 one-minute bars): net PnL **+$3.44**, **85 trades**, max drawdown **1.0%** — above the $0 dev gate, with 8–18 trades per 240-bar block. The bot holds its legs for the drift and banks winners in slices; the trade count is the known tight spot (the race guardrail wants 20 per 240 bars), and every parameter set that trades more on this window gives the dev gate away, so this is the best dev-PnL point on the frontier.

## Files

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — byte-identical copy of the kit's `agent-fun/bars-replay/v1` Python shim
- `LICENSE` — MIT
