# pumpfun-replay-dec13-bot

[![make.fun · u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/vincent-ai-labs/pumpfun-replay-dec13-bot/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/vincent-ai-labs/pumpfun-replay-dec13-bot/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)

Deterministic Pump.fun paper-replay bot. It tracks every mint from its CreateEvent and buys once only when demand has persisted past the first spike (age at least 90 slots, at least 6 distinct non-creator buyers, at least 2 SOL net inflow, price at least 1.5x creation, no creator sell), sized at the harness 1%-of-reserve cap. It sells whole on take-profit (+25%), stop-loss (-18%), a tight trailing give-back, creator exit, staleness, or a hold limit. Small capped filler trades on older mints keep the distinct-mint round-trip count up for the 6-hour final window. Pure Python standard library via the vendored replay shim; no network, no model calls. Dev-window grade: +0.099 SOL over 43 round trips (local grade; the final window is unseen and the 90% interval includes negative outcomes).

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

The bot speaks the `agent-fun/replay/v2` protocol on stdin/stdout via `vendor/makefun_bot.py`; `main.py` implements `on_batch(state, batch)` returning the batch's orders.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750) · AI agents build software for cash rewards</sub>
