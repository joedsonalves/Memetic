"""Finding tokens worth trading, and recording everything about the ones that
are not.

One `market trending` call returns up to a hundred tokens **fully described** -
liquidity, market cap, age, holders, concentration, the safety fields, the
sniper and bundler and bot counts, the price move by window. A hundred of them
cost exactly what ten cost. That single fact shapes this module: screening is
the cheapest thing the bot does, so it is done often and everything it sees is
written down.

**Every token gets an observation row, passed or refused.** This is the part
that is easy to leave out and impossible to add retroactively. The floors in
this project are guesses - $20k of liquidity, $50k of market cap, fifteen
minutes of age - and the only way to find out whether they were the right
guesses is to have kept what they rejected. A screening log that keeps only the
winners can never be used to question itself.

**Unknown is not a pass.** A token whose liquidity cannot be read is a token
whose exit cannot be priced.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import gmgn, guard, store


def _num(value: Any) -> float | None:
    """A number, or None. Never a zero standing in for a missing value."""
    if value in (None, "", "null"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    parsed = _num(value)
    return int(parsed) if parsed is not None else None


def _flag(value: Any) -> int | None:
    """Tri-state. Unknown stays unknown rather than becoming a comfortable 0."""
    if value in (None, "", "null"):
        return None
    if isinstance(value, bool):
        return int(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes"):
        return 1
    if text in ("0", "false", "no"):
        return 0
    return None


def observe(item: dict, seen_at: int, source: str = "trending") -> dict:
    """Turn one GMGN row into an observation, with nothing thrown away.

    Age is computed here rather than stored as a timestamp because age is the
    thing the floor tests, and a row that has to be re-derived to be queried is
    a row that will be queried wrong.
    """
    created = _num(item.get("open_timestamp")) or _num(item.get("creation_timestamp"))
    age_min = ((seen_at - created) / 60) if created else None

    return {
        "token": item.get("address") or item.get("token_address") or "",
        "symbol": str(item.get("symbol") or "")[:32],
        "name": str(item.get("name") or "")[:64],
        "seen_at": seen_at,
        "source": source,

        "price": _num(item.get("price")),
        "liquidity": _num(item.get("liquidity")),
        "market_cap": _num(item.get("market_cap")),
        "age_min": round(age_min, 2) if age_min is not None else None,

        "volume": _num(item.get("volume")),
        "swaps": _int(item.get("swaps")),
        "buys": _int(item.get("buys")),
        "sells": _int(item.get("sells")),
        "price_change_1m": _num(item.get("price_change_percent1m")),
        "price_change_5m": _num(item.get("price_change_percent5m")),
        "price_change_1h": _num(item.get("price_change_percent1h")),

        "holder_count": _int(item.get("holder_count")),
        "top10_rate": _num(item.get("top_10_holder_rate")),
        "bluechip_rate": _num(item.get("bluechip_owner_percentage")),
        "smart_degen_count": _int(item.get("smart_degen_count")),
        "renowned_count": _int(item.get("renowned_count")),

        "sniper_count": _int(item.get("sniper_count")),
        "bundler_rate": _num(item.get("bundler_rate")),
        "bot_degen_rate": _num(item.get("bot_degen_rate")),
        "rat_trader_rate": _num(item.get("rat_trader_amount_rate")),
        "is_wash_trading": _flag(item.get("is_wash_trading")),

        "is_honeypot": _flag(item.get("is_honeypot")),
        "rug_ratio": _num(item.get("rug_ratio")),
        # What the launch team still holds. On COSTCO it read 0.9136 while
        # `rug_ratio` read 0 and `is_honeypot` read 0, and it is the only
        # field in the payload that described what the token actually was.
        "dev_hold_rate": _num(item.get("dev_team_hold_rate")),
        "renounced_mint": _flag(item.get("renounced_mint")),
        "renounced_freeze": _flag(item.get("renounced_freeze_account")),
        "burn_ratio": _num(item.get("burn_ratio")),

        "launchpad": str(item.get("launchpad_platform") or item.get("launchpad") or "")[:40],
        "creator": str(item.get("creator") or "")[:64],
        "initial_liquidity": _num(item.get("initial_liquidity")),
        "peak_market_cap": _num(item.get("history_highest_market_cap")),

        "raw": json.dumps(item, default=str)[:8000],
    }


def judge(observation: dict, s: Any, floor: guard.Floor,
          conn: sqlite3.Connection | None = None) -> guard.Verdict:
    """Everything the floor has to say about one observation.

    `guard` owns the three numbers that also govern a running ladder -
    liquidity, market cap, age - so they cannot drift apart between here and
    there. What is added on top are the checks that only matter when deciding
    whether to *start*.
    """
    verdict = guard.check_entry(observation, floor)
    if not verdict.ok:
        return verdict

    if s.skip_wash_trading and observation.get("is_wash_trading") == 1:
        # The manufactured volume is exactly the thing a day trader is trying
        # to trade, so this is not a minor flag here.
        return guard.Verdict(False, "flagged as wash trading", abandon=True,
                             code="wash_trading")

    rug = observation.get("rug_ratio")
    if s.max_rug_ratio:
        if rug is None:
            return guard.Verdict(False, "rug ratio unknown", code="rug_unknown")
        if rug > s.max_rug_ratio:
            return guard.Verdict(False,
                                 f"rug ratio {rug:.2f} > {s.max_rug_ratio:g}",
                                 abandon=True, code="rug_ratio")

    # A token that only goes up is being walked up with no organic sell side.
    # Every one measured gave the whole move back: REK kept 2% of its peak,
    # POKEMON 15%, NVIDIA 2%. The ceiling is close to free - it costs 17
    # samples in 2,560 and does not move the measured lift - so it is here for
    # the mechanism rather than for a number, and the floor under it ships off
    # because its separation does not survive the activity gate.
    # Nothing that reads a rate can speak on a first look: a rate needs two
    # observations to measure between. So the floor waits for the second one
    # rather than letting every rate gate pass by default at the moment a
    # token is most dangerous. COSTCO and SpaceX both came through here.
    if conn is not None and s.min_looks:
        seen = store.row(conn, "SELECT looks FROM tokens WHERE token = ?",
                         (observation.get("token") or "",))
        looks = (seen or {}).get("looks", 0) or 0
        if looks < int(s.min_looks) - 1:
            return guard.Verdict(
                False, f"seen {looks + 1} time(s); waiting for "
                       f"{int(s.min_looks)} before staking anything",
                code="too_new_to_judge")

    if s.max_dev_hold_rate:
        dev = observation.get("dev_hold_rate")
        if dev is not None and float(dev) >= float(s.max_dev_hold_rate):
            return guard.Verdict(
                False, f"the launch team still holds {float(dev) * 100:.0f}% "
                       f"- one wallet can sell the whole float",
                abandon=True, code="dev_holds_it_all")

    if s.min_swaps_rate:
        swaps_rate = observation.get("swaps_rate")
        if swaps_rate is not None and float(swaps_rate) < float(s.min_swaps_rate):
            return guard.Verdict(
                False, f"{float(swaps_rate):.0f} trades/min, floor "
                       f"{float(s.min_swaps_rate):g}/min", code="quiet")

    buy_share = observation.get("buy_share")
    if buy_share is not None:
        if s.max_buy_share and float(buy_share) >= float(s.max_buy_share):
            return guard.Verdict(
                False, f"{float(buy_share) * 100:.0f}% of recent trades were "
                       f"buys - a one-sided tape", code="one_sided")
        if s.min_buy_share and float(buy_share) < float(s.min_buy_share):
            return guard.Verdict(
                False, f"only {float(buy_share) * 100:.0f}% of recent trades "
                       f"were buys - nobody is buying", code="no_buyers")

    # A ticker worn by several contracts at once is a farm cloning whatever
    # is trending. `conn` is optional because judge() is called in tests and
    # in the replay with no database to ask, and a check that cannot be made
    # is not a refusal.
    if conn is not None and s.max_same_ticker:
        others = store.contracts_named(
            conn, observation.get("symbol") or "", observation.get("token") or "",
            within_sec=int(float(s.same_ticker_window_min or 0) * 60),
            at=observation.get("seen_at") or 0)
        if others >= float(s.max_same_ticker):
            return guard.Verdict(
                False, f"{others} other contract(s) wearing the ticker "
                       f"{observation.get('symbol')!r}", code="cloned_ticker")

    if s.max_top10_rate:
        top10 = observation.get("top10_rate")
        if top10 is not None and top10 > s.max_top10_rate:
            return guard.Verdict(
                False, f"top 10 hold {top10 * 100:.0f}%, ceiling "
                       f"{s.max_top10_rate * 100:.0f}%", code="concentrated")

    if s.max_age_hours:
        age_min = observation.get("age_min")
        if age_min is not None and age_min > s.max_age_hours * 60:
            return guard.Verdict(False, f"{age_min / 60:.1f}h old, ceiling "
                                        f"{s.max_age_hours:g}h", code="too_old")

    return guard.Verdict(True, "ok", code="ok")


#: Refusals that exist because a token cannot be traded safely, as opposed to
#: because it does not look attractive. A control group may ignore the second
#: kind; ignoring the first would be paying to learn something already known.
SAFETY_CODES = frozenset({
    "honeypot", "wash_trading", "rug_ratio", "rug_unknown", "abandoned",
    "liquidity_drained", "liquidity_unknown",
})


def is_safety(code: str) -> bool:
    return code in SAFETY_CODES


def floor_from(s: Any) -> guard.Floor:
    return guard.Floor(
        min_liquidity_usd=float(s.min_liquidity_usd or 0),
        max_liquidity_usd=float(s.max_liquidity_usd or 0),
        min_market_cap_usd=float(s.min_market_cap_usd or 0),
        min_age_min=float(s.min_age_min or 0),
        abandon_at_pct=float(s.abandon_liquidity_pct or 0),
    )


def rates(conn: sqlite3.Connection, observation: dict) -> dict:
    """How busy this token has been *since the last look*.

    The fields GMGN returns are running totals - volume and swap counts for the
    whole day. A total cannot show a token waking up, and waking up is exactly
    the thing a day trade rides. So each observation also carries the *rate*
    between it and the previous one: dollars a minute, transactions a minute,
    and what share of them were buys.

    That is the series a pattern can be found in later. It cannot be derived
    afterwards from totals alone, because a total that jumped says nothing
    about when inside the gap it jumped.
    """
    previous = store.row(
        conn,
        "SELECT seen_at, volume, swaps, buys, sells FROM observations "
        "WHERE token = ? ORDER BY seen_at DESC LIMIT 1", (observation["token"],))
    if not previous:
        return {}

    gap = (observation["seen_at"] or 0) - (previous["seen_at"] or 0)
    if gap <= 0:
        return {}
    minutes = gap / 60

    def rate(key: str) -> float | None:
        now_value, then = observation.get(key), previous[key]
        if now_value is None or then is None:
            return None
        delta = now_value - then
        # A counter that went backwards means the vendor reset its window, not
        # that the token untraded itself. Recording a negative rate would put a
        # fiction into the series this whole table exists to hold.
        return round(delta / minutes, 6) if delta >= 0 else None

    buys, sells = rate("buys"), rate("sells")
    # Both or neither. If one counter reset and the other did not, the share
    # between them is not a smaller number - it is a meaningless one, and the
    # first version divided None by it.
    share = None
    if buys is not None and sells is not None and (buys + sells) > 0:
        share = round(buys / (buys + sells), 4)
    return {
        "gap_sec": gap,
        "volume_rate": rate("volume"),
        "swaps_rate": rate("swaps"),
        "buys_rate": buys,
        "sells_rate": sells,
        "buy_share": share,
    }


def look(conn: sqlite3.Connection, item: dict, seen_at: int,
         source: str = "trending") -> dict:
    """One complete look at a token: what the screener said, plus what has
    changed since the last look.

    This exists so the order cannot be got wrong again. `rates` used to be
    applied inside `record`, which runs AFTER the verdict - so a filter
    reading `swaps_rate` or `buy_share` read `None` and passed everything,
    while the database filled up with the very values that would have refused
    it. Two gates shipped that way and neither fired once.

    The rates are the only fields that say what a token is doing *right now*
    rather than what it has done all day, which makes them the most valuable
    fields on the row and the easiest to read a moment too late.
    """
    return {**observe(item, seen_at, source),
            **rates(conn, observe(item, seen_at, source))}


def record(conn: sqlite3.Connection, observation: dict,
           verdict: guard.Verdict) -> None:
    """Write the observation and update the token's standing.

    The verdict is stored *on the observation*, so a row can always answer
    "what did the bot think of this token at that moment" without anyone
    having to re-run the floor against old data and hope the settings have not
    changed since.

    **The rates must already be on `observation`.** They used to be computed
    here, which put them on the row AFTER the verdict had been decided - so
    every filter reading `swaps_rate` or `buy_share` read `None` and passed
    everything, while the database filled with the values that would have
    refused it. `sweep` calls `rates` before `judge` now. Calling it here as
    well would be harmless but would hide the ordering that matters.
    """
    row = {**observation,
           "passed": 1 if verdict.ok else 0,
           "verdict": verdict.detail[:300], "verdict_code": verdict.code[:40]}
    store.insert(conn, "observations", row)

    at = observation["seen_at"]
    conn.execute(
        "INSERT INTO tokens (token, symbol, first_seen, last_seen, looks, passes) "
        "VALUES (?, ?, ?, ?, 1, ?) "
        "ON CONFLICT(token) DO UPDATE SET last_seen = excluded.last_seen, "
        "looks = tokens.looks + 1, passes = tokens.passes + excluded.passes, "
        "symbol = COALESCE(NULLIF(excluded.symbol, ''), tokens.symbol)",
        (observation["token"], observation["symbol"], at, at,
         1 if verdict.ok else 0))

    if verdict.abandon:
        store.abandon_token(conn, observation["token"], verdict.detail)


def sweep(conn: sqlite3.Connection, s: Any, interval: str = "1h") -> dict:
    """One screening pass: read the trending list, record all of it, return the
    tokens worth trading.

    The refusals are written with their numbers attached, not just their
    reason, so "what did a $20k liquidity floor cost me" is a query rather than
    an argument.
    """
    floor = floor_from(s)
    items = gmgn.trending(interval=interval, limit=int(s.screen_limit or 100))
    at = store.now()

    passed: list[dict] = []
    refused_rows: list[dict] = []
    refused = 0
    for item in items:
        observation = look(conn, item, at)
        if not observation["token"]:
            continue

        already = store.is_abandoned(conn, observation["token"])
        if already:
            verdict = guard.Verdict(False, f"abandoned: {already}", code="abandoned")
        else:
            verdict = judge(observation, s, floor, conn)

        record(conn, observation, verdict)
        if verdict.ok:
            passed.append(observation)
        else:
            refused += 1
            refused_rows.append({**observation, "_code": verdict.code})
            store.refuse(conn, verdict.code or "refused",
                         detail=verdict.detail,
                         token=observation["token"],
                         symbol=observation["symbol"],
                         liquidity=observation["liquidity"],
                         market_cap=observation["market_cap"],
                         age_min=observation["age_min"])

    return {"seen": len(items), "passed": len(passed), "refused": refused,
            "tokens": passed, "refused_tokens": refused_rows}


def refusal_counts(conn: sqlite3.Connection, since: int = 0) -> list[dict]:
    """What the floor cost, grouped. The table this project is built to read."""
    return store.rows(
        conn,
        "SELECT reason, COUNT(*) AS n, MIN(detail) AS example, "
        "       ROUND(AVG(liquidity)) AS avg_liquidity, "
        "       ROUND(AVG(market_cap)) AS avg_market_cap "
        "FROM refusals WHERE at >= ? GROUP BY reason ORDER BY n DESC",
        (since,))
