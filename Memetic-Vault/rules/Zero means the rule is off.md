---
tags: [rule, settings]
---

# Zero means the rule is off

Every threshold in `settings.py` treats `0` as **disabled**, never as "sell
immediately" or "refuse everything".

This is shared with MemeSol and is the single most repeated source of
dangerous ambiguity in a trading configuration: a stop-loss of 0 must not mean
"stop at zero loss".

Applies to: `MAX_HOLD_MIN`, `TRAIL_PCT`, `MAX_DAILY_LOSS_SOL`,
`MIN_TRADES_IN_WINDOW`, `MIN_MEDIAN_TRADE_USD`, `MAX_TINY_SHARE_PCT`,
`MAX_AVG_TRADE_USD`, `STAKE_MAX_SOL`, `CONTROL_PCT`, `MAX_RUG_RATIO`,
`STALE_PRICE_SEC` and every other numeric gate.

**Nothing that governs money is a constant.** Every threshold is editable live
in the dashboard.
