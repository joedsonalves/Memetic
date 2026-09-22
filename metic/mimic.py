"""Copying the entry. The exit stays mine.

The PRD's M2 and M3, and they are the whole shape of this mode:

- **M2 — the token still has to clear the floor.** Copying somebody into a
  scam is still buying a scam, and a wallet that has won forty times can be
  wrong about the forty-first.
- **M3 — the exits stay mine.** A day trader's exit is a signal, not an
  instruction. `run_exits` runs underneath all of this exactly as it does in
  manual mode, and nothing here can stop it.

So what is actually copied is one thing: *this wallet just opened a position
in that token*. Everything after the entry is this bot's own.

## Why a copied buy is judged against an observation rather than a fresh look

The obvious version asks GMGN about the token at the moment the signal
arrives. It is wrong twice.

It costs **two** calls, not one: `token info` carries liquidity and age but
not `is_honeypot` and not `rug_ratio` - those are `token security`, a second
call with a third set of field names. And it would put a *different payload*
under the same floor. Every threshold in `guard.py` was measured against the
fields on a trending row, and judging some tokens by one shape and some by
another is two rulers inside one rule.

So a copied buy is judged against what the screener already recorded, and a
token with no recent observation is **refused with that as the reason**. That
is a real limit and it is deliberately visible: if `no_recent_look` turns out
to dominate the refusals, the answer is to widen the screener, and the
refusal count is the evidence for doing it. Guessing that now would be
guessing.

## The signal has an age, and it is the point

`wallet_trades.lag_sec` says how old a trade already was when the poll found
it; `MIMIC_MAX_SIGNAL_AGE_SEC` refuses one that got too old. Both numbers are
kept because the PRD leaves poll-versus-WebSocket to be settled on a measured
number, and a copied entry that is consistently ninety seconds late is not a
copy of anything - it is buying whatever the wallet's buy did to the price.

## The control group asks the question worth asking

A share of the buys the floor **refused** is traded anyway and tagged, which
in this mode answers something manual mode cannot: *does our floor add
anything on top of a wallet that already wins?* The floor's own verdict was
that it separates nothing. This is the cheapest experiment that could
overturn it, and it costs a fifth of the entries.

Safety refusals are never eligible, in this mode or any other.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from . import chain, guard, screen, store, wallets
from .errors import MeticError


def follow_the_best(conn: sqlite3.Connection, s: Any) -> list[str]:
    """Promote profiled wallets until the roster is full.

    Automatic, and that is a departure from MemeSol, where adopting a target
    is always a click. The difference is what is at stake: MemeSol is about
    to put real money behind one or two hand-picked wallets, and this is
    paper mode whose entire problem is sample size. A roster of five wallets
    I chose by hand is a sample of five, and this project cannot afford one.

    `MIMIC_AUTO_FOLLOW` turns it off, and then the dashboard's button is the
    only way in - which is the right setting the day this trades live.
    """
    if not s.mimic_auto_follow:
        return []
    room = int(s.mimic_max_targets or 0) - len(wallets.following(conn))
    if room <= 0:
        return []

    started: list[str] = []
    for candidate in wallets.shortlist(conn, limit=room * 4,
                                       rank_by=str(s.mimic_rank_by or "edge")):
        if len(started) >= room:
            break
        if candidate["state"] != "profiled":
            continue
        if wallets.follow(conn, candidate["address"]):
            started.append(candidate["address"])
    return started


def drop_the_quiet(conn: sqlite3.Connection, s: Any) -> list[str]:
    """Stop following a wallet that has stopped trading.

    A roster full of wallets that were day traders last week is a roster that
    produces nothing while looking healthy, and the room it takes up is room
    a working wallet cannot have.
    """
    quiet_min = float(s.mimic_drop_quiet_min or 0)
    if not quiet_min:
        return []
    cutoff = store.now() - int(quiet_min * 60)

    dropped: list[str] = []
    for target in wallets.following(conn):
        since = target["following_since"] or 0
        if since > cutoff:
            continue            # not followed long enough to have gone quiet
        last = store.row(
            conn, "SELECT MAX(at) AS at FROM wallet_trades WHERE address = ?",
            (target["address"],)) or {}
        newest = last.get("at") or since
        if newest <= cutoff:
            idle = (store.now() - newest) / 60
            wallets.drop(conn, target["address"],
                         f"nothing on the chain for {idle:.0f} min, "
                         f"limit {quiet_min:.0f}")
            dropped.append(target["address"])
    return dropped


def poll(conn: sqlite3.Connection, s: Any) -> dict:
    """Read every followed wallet since its cursor. One call each when quiet.

    A wallet that has done nothing costs exactly one `getSignaturesForAddress`
    returning an empty list, which is what makes a roster affordable at all.
    """
    seen = written = failed = missed = 0
    for target in wallets.following(conn):
        address = target["address"]
        try:
            trades, newest, unread = chain.trades_since(
                address, since=wallets.cursor(conn, address),
                limit=int(s.mimic_poll_trades or 20),
                min_sol=float(s.mimic_min_target_sol or chain.MIN_TRADE_SOL))
        except MeticError:
            # One unreadable wallet must not cost the others their turn, and
            # its cursor stays put so nothing is skipped.
            failed += 1
            continue
        at = store.now()
        for trade in trades:
            seen += 1
            written += wallets.record(conn, trade, seen_at=at)
        # The cursor moves even when part of the batch was throttled. Holding
        # it would re-read the same window every pass and never catch up, and
        # a copied signal is perishable anyway: by the time a missed trade
        # could be re-read it is older than the age gate would accept. The
        # gap is reported rather than hidden, because a poll that is
        # routinely missing half its reads is a poll that needs a better node.
        missed += unread
        wallets.set_cursor(conn, address, newest)
    return {"seen": seen, "new": written, "unreadable": failed,
            "missed": missed}


def _recent_look(conn: sqlite3.Connection, token: str, max_age: float) -> dict | None:
    """The newest observation of this token, if it is fresh enough."""
    found = store.row(
        conn, "SELECT * FROM observations WHERE token = ? "
              "ORDER BY seen_at DESC LIMIT 1", (token,))
    if not found:
        return None
    if max_age and store.now() - found["seen_at"] > max_age:
        return None
    return found


def candidates(conn: sqlite3.Connection, s: Any) -> tuple[list[dict], list[dict]]:
    """Turn unhandled copied buys into entry candidates.

    Returns `(passed, refused)`. Every trade looked at ends up handled with
    the reason written against it, including the ones nothing was done about
    - a queue that records only the copies grows forever and says nothing
    about why the rest were passed over.
    """
    floor = screen.floor_from(s)
    max_age = float(s.mimic_max_signal_age_sec or 0)
    look_age = float(s.mimic_max_observation_age_sec or 0)
    now = store.now()

    passed: list[dict] = []
    refused: list[dict] = []

    for trade in wallets.unhandled(conn, side="buy",
                                   limit=int(s.mimic_queue_limit or 50)):
        token, signature = trade["token"], trade["signature"]

        age = now - trade["at"]
        if max_age and age > max_age:
            wallets.settle(conn, signature,
                           f"signal was {age}s old, limit {max_age:.0f}s")
            store.refuse(conn, "stale_signal", token=token,
                         detail=f"{trade['address'][:8]} bought it {age}s ago")
            continue

        if store.is_abandoned(conn, token):
            wallets.settle(conn, signature, "token is abandoned for this run")
            continue

        look = _recent_look(conn, token, look_age)
        if look is None:
            # Not a judgement about the token - a statement that it cannot be
            # judged. See the module docstring: the fix is a wider screener,
            # and this refusal is the evidence for paying for one.
            wallets.settle(conn, signature,
                           f"no look at this token in the last {look_age:.0f}s")
            store.refuse(conn, "no_recent_look", token=token,
                         detail=f"{trade['address'][:8]} bought it and the "
                                f"screener has not seen it recently")
            continue

        observation = dict(look)
        observation["_mimic"] = trade["address"]
        observation["_signature"] = signature

        verdict = guard.check_entry(observation, floor)
        if verdict.ok:
            wallets.settle(conn, signature, "copied")
            passed.append(observation)
            continue

        wallets.settle(conn, signature, f"floor: {verdict.detail}")
        store.refuse(conn, verdict.code, token=token,
                     symbol=observation.get("symbol") or "",
                     detail=verdict.detail, liquidity=observation.get("liquidity"),
                     market_cap=observation.get("market_cap"),
                     age_min=observation.get("age_min"))
        if verdict.abandon:
            store.abandon_token(conn, token, verdict.detail)
            continue
        # Refused on judgement rather than on safety, so it is eligible to
        # be bought anyway as a control. `_code` is the key `pick_control`
        # reads, and it is spelled that way on purpose: the control group is
        # picked by one function for both modes, so the two cannot drift
        # into deciding "refused" differently.
        if not screen.is_safety(verdict.code):
            observation["_code"] = verdict.code
            refused.append(observation)

    return passed, refused
