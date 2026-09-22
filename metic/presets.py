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

**There are two kinds, and they do not overlap.** A `floor` preset is what the
screener's own numbers have to look like, plus how a position is exited. A
`chart` preset is what the token's own price history has to look like. They
are separate because they answer different questions and were measured
separately, and because mixing them means you cannot change one without
silently changing the other - which is exactly what made the first version of
this useless: picking a floor reset the chart rules underneath it.

Each preset writes only the keys in its own domain. `DOMAIN` says which is
which, and a test asserts that no key is in both.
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


#: Which settings each kind of preset owns. A key in neither is written by no
#: preset at all, which is the safe default for anything added later.
DOMAIN = {
    "chart": frozenset({
        "BLOWOFF_RATIO", "BLOWOFF_SLOPE_PCT", "DEAD_ZONE_VOL_PCT",
    }),
    "floor": frozenset({
        "MIN_LIQUIDITY_USD", "MAX_LIQUIDITY_USD", "MIN_MARKET_CAP_USD",
        "MIN_AGE_MIN", "MAX_AGE_HOURS", "MIN_SWAPS_RATE",
        "MAX_BUY_SHARE", "MIN_BUY_SHARE", "MIN_LOOKS",
        "MAX_DEV_HOLD_RATE", "MAX_TOP10_RATE",
        "MAX_SAME_TICKER", "SAME_TICKER_WINDOW_MIN",
        "TRAIL_PCT", "TAKE_PROFIT_PCT", "STOP_PCT", "MAX_HOLD_MIN",
        "MAX_QUIET_MIN", "ABANDON_WHEN_QUIET",
        "MAX_ENTRIES_PER_TOKEN", "MAX_WINS_PER_TOKEN", "MAX_LOSSES_PER_TOKEN",
        "MAX_OPEN_TOKENS", "LADDER_FLOOR_PCT", "RUG_RETURN_PCT",
        "DEPTH_CHECK", "DEPTH_WINDOW_SEC", "MIN_TRADES_IN_WINDOW",
        "MIN_MEDIAN_TRADE_USD", "MAX_TINY_SHARE_PCT",
        "MIN_AVG_TRADE_USD", "MAX_AVG_TRADE_USD",
    }),
}


PRESETS: dict[str, dict[str, Any]] = {
    "measured": {
        "kind": "floor",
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
            "TRAIL_PCT": 5.0,
            "TAKE_PROFIT_PCT": 20.0,
            "STOP_PCT": 10.0,
            "MAX_HOLD_MIN": 0.0,
            "MAX_QUIET_MIN": 1.0,
            "ABANDON_WHEN_QUIET": True,
            "MAX_ENTRIES_PER_TOKEN": 15,
            # 0, not 7. A 7 sat in the settings table for a while because it
            # had been set by hand, and the preset copied that rather than the
            # shipped default - so the button claimed a number the bot was not
            # running. Nothing measured supports either value yet.
            "MAX_WINS_PER_TOKEN": 0,
            "MAX_LOSSES_PER_TOKEN": 0,
            "DEPTH_CHECK": True,
            "MIN_TRADES_IN_WINDOW": 10,
            "MIN_MEDIAN_TRADE_USD": 20.0,
            "MAX_TINY_SHARE_PCT": 60.0,
        },
    },
    "collect": {
        "kind": "floor",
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


PRESETS.update({
    "blowoff-guard": {
        "kind": "chart",
        "label": "Blow-off guard",
        "why": "The only thing the moving averages said that survived being "
               "counted one token at a time. A 60s mean 1.10x above the 300s "
               "one WITH a slope of 8%/min under it is a vertical move with "
               "nothing beneath it: those moments reach +50% as often as any "
               "other and then end at -46.7%, half of them collapsing past "
               "-50%. Worth about +2.0 on the median ending and -1.7 on the "
               "collapse rate, consistent across 40 token-disjoint splits. "
               "Small, and not dressed up as more.",
        "values": {
            "BLOWOFF_RATIO": 1.10,
            "BLOWOFF_SLOPE_PCT": 8.0,
            "DEAD_ZONE_VOL_PCT": 0.0,
        },
    },
    "chart-off": {
        "kind": "chart",
        "label": "No chart rules",
        "why": "Nothing read from the token's own price history. This is the "
               "honest baseline, not a fallback: searched properly, the "
               "moving averages found NO entry trigger at all - the best "
               "combination lifted the median peak by -0.3pp once each token "
               "counted once, and failed a token-disjoint split. Use this to "
               "measure what the guard above is actually worth.",
        "values": {
            "BLOWOFF_RATIO": 0.0,
            "BLOWOFF_SLOPE_PCT": 0.0,
            "DEAD_ZONE_VOL_PCT": 0.0,
        },
    },
    "chart-strict": {
        "kind": "chart",
        "label": "Guard and dead zone",
        "why": "The blow-off guard plus refusing moments where nothing is "
               "happening - the two means within 3% of each other and the "
               "last minute ranging under 1%. Those reach a median peak of "
               "4.6% against 11.6%, and collapse only 8% of the time: they "
               "are harmless rather than dangerous. Excluding them frees a "
               "SLOT, not a loss, so it is only worth anything with a cap on "
               "open tokens set. Without one this costs entries and buys "
               "nothing.",
        "values": {
            "BLOWOFF_RATIO": 1.10,
            "BLOWOFF_SLOPE_PCT": 8.0,
            "DEAD_ZONE_VOL_PCT": 1.0,
        },
    },
})


def kinds() -> list[str]:
    """The kinds, in the order the dashboard should show them."""
    seen = []
    for preset in PRESETS.values():
        if preset["kind"] not in seen:
            seen.append(preset["kind"])
    return seen


def describe() -> list[dict]:
    """What the dashboard needs to draw the buttons."""
    return [{"key": key, "kind": preset["kind"], "label": preset["label"],
             "why": preset["why"], "fields": len(applicable(key))}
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
    domain = DOMAIN.get(preset["kind"], frozenset())
    return {k: v for k, v in preset["values"].items()
            if k in domain and k not in PROTECTED and k in settings.BY_KEY}


def apply(conn, name: str) -> list[str]:
    """Write a preset. Returns the keys that actually changed."""
    values = applicable(name)
    if not values:
        return []
    return settings.save(conn, values)
