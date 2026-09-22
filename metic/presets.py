"""Named sets of settings, and where each one's numbers came from.

A preset is a claim. `measured` says these thresholds were measured; `collect`
says these were deliberately opened up to gather a sample. So each one carries
`why` as well as `values`, the dashboard shows it, and a preset nobody can
justify does not get added.

**A preset never touches money or safety.** `BANKROLL_SOL`, `LIVE_TRADING`,
`MAX_DAILY_LOSS_SOL`, the honeypot and wash-trading switches and the control
group are all absent from every set here, and `apply` refuses to write them
even if one is added by mistake. Switching strategy should not be able to turn
the safety floors off by accident, and it should never silently change the
size of a bet.

`CONTROL_PCT` is protected for a different reason: every preset in here is a
hypothesis, and the control group is the only thing that can tell us a
hypothesis was wrong.
"""

from __future__ import annotations

from typing import Any

from . import settings

#: Never written by a preset, whatever a preset says.
#:
#: Money, because changing strategy must not resize a bet. Safety, because a
#: floor that exists to stop us buying a known honeypot should only ever be
#: moved on purpose. And the control group, because it is what judges every
#: preset here.
PROTECTED = frozenset({
    "BANKROLL_SOL", "STAKE_PCT", "STAKE_MAX_SOL", "MAX_DAILY_LOSS_SOL",
    "COMPOUND_BANKROLL", "LIVE_TRADING", "MODE",
    "SKIP_WASH_TRADING", "MAX_RUG_RATIO", "DEPTH_REQUIRED",
    "CONTROL_PCT", "CONTROL_SAFETY",
    "WATCH_MAX", "WATCH_MIN", "WATCH_SEC",
    "SCREEN_SEC", "PRICE_SEC", "SCREEN_LIMIT", "TICK_KEEP_DAYS",
    "SLIPPAGE_PCT", "PRIORITY_FEE", "FEE_PCT",
})


PRESETS: dict[str, dict[str, Any]] = {
    "measured": {
        "label": "Measured",
        "why": "Every threshold here was measured on run 1 or run 2 and the "
               "parts that did not survive an out-of-sample test ship off. "
               "The liquidity ceiling is the piece that took longest to "
               "believe: above $60k a token reached +50% only 2% of the time.",
        "values": {
            "MIN_LIQUIDITY_USD": 8_000.0,
            "MAX_LIQUIDITY_USD": 60_000.0,
            "MIN_MARKET_CAP_USD": 0.0,
            "MIN_AGE_MIN": 0.0,
            "MAX_AGE_HOURS": 2.0,
            "MIN_SWAPS_RATE": 50.0,
            "MAX_BUY_SHARE": 0.85,
            "MIN_BUY_SHARE": 0.0,
            "MIN_LOOKS": 2,
            "MAX_DEV_HOLD_RATE": 0.85,
            "MAX_TOP10_RATE": 0.85,
            "MAX_SAME_TICKER": 1.0,
            "SAME_TICKER_WINDOW_MIN": 30.0,
            "BLOWOFF_RATIO": 1.10,
            "BLOWOFF_SLOPE_PCT": 8.0,
            "DEAD_ZONE_VOL_PCT": 0.0,
            "TRAIL_PCT": 5.0,
            "TAKE_PROFIT_PCT": 20.0,
            "STOP_PCT": 10.0,
            "MAX_HOLD_MIN": 0.0,
            "MAX_QUIET_MIN": 1.0,
            "ABANDON_WHEN_QUIET": True,
            "MAX_ENTRIES_PER_TOKEN": 0,
            "MAX_WINS_PER_TOKEN": 7,
            "MAX_LOSSES_PER_TOKEN": 0,
            "DEPTH_CHECK": True,
            "MIN_TRADES_IN_WINDOW": 10,
            "MIN_MEDIAN_TRADE_USD": 20.0,
            "MAX_TINY_SHARE_PCT": 60.0,
        },
    },
    "collect": {
        "label": "Collect",
        "why": "Judgement floors open, safety floors untouched. For gathering "
               "an uncensored sample rather than for making money: a narrow "
               "filter produces a small sample, and a small sample is what "
               "this project cannot afford. Expect it to lose - that is the "
               "price of finding out where the floor should be.",
        "values": {
            "MIN_LIQUIDITY_USD": 4_000.0,
            "MAX_LIQUIDITY_USD": 0.0,
            "MIN_MARKET_CAP_USD": 0.0,
            "MIN_AGE_MIN": 0.0,
            "MAX_AGE_HOURS": 0.0,
            "MIN_SWAPS_RATE": 0.0,
            "MAX_BUY_SHARE": 0.0,
            "MIN_BUY_SHARE": 0.0,
            "MIN_LOOKS": 2,
            "MAX_DEV_HOLD_RATE": 0.95,
            "MAX_TOP10_RATE": 0.0,
            "MAX_SAME_TICKER": 0.0,
            "BLOWOFF_RATIO": 0.0,
            "BLOWOFF_SLOPE_PCT": 0.0,
            "DEAD_ZONE_VOL_PCT": 0.0,
            "TRAIL_PCT": 5.0,
            "TAKE_PROFIT_PCT": 0.0,
            "STOP_PCT": 0.0,
            "MAX_QUIET_MIN": 1.0,
            "ABANDON_WHEN_QUIET": True,
            "MAX_WINS_PER_TOKEN": 7,
            "MAX_LOSSES_PER_TOKEN": 0,
            "DEPTH_CHECK": True,
        },
    },
}


def describe() -> list[dict]:
    """What the dashboard needs to draw the buttons."""
    return [{"key": key, "label": preset["label"], "why": preset["why"],
             "fields": len(applicable(key))}
            for key, preset in PRESETS.items()]


def applicable(name: str) -> dict[str, Any]:
    """A preset's values, with the protected keys and any unknown key removed.

    Unknown keys are dropped rather than raising, because a preset written
    against a setting that has since been renamed should cost the rename and
    not the whole dashboard.
    """
    preset = PRESETS.get(name)
    if not preset:
        return {}
    return {k: v for k, v in preset["values"].items()
            if k not in PROTECTED and k in settings.BY_KEY}


def apply(conn, name: str) -> list[str]:
    """Write a preset. Returns the keys that actually changed."""
    values = applicable(name)
    if not values:
        return []
    return settings.save(conn, values)
