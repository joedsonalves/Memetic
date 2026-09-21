"""Pricing tokens we refused, so that refusing them can be judged later.

Every entry filter in this project is trained on a censored sample. We record
ticks for the tokens we buy, so the 30-minute peak - the label every entry
measurement depends on - exists only where we already agreed to trade. Ask
"would a $10k liquidity floor have been better?" and the honest answer is that
there is no evidence either way, because the tokens below the floor have no
price history at all.

The control group ([[ADR 004]]) buys a share of the refused list to fix this,
and it works, but it pays for the answer with money and it can only cover a
fraction. Pricing costs nothing. Jupiter takes fifty mints per call and does
not care whether we own any of them.

So a share of what the floor refused is **watched without being traded**: its
price is recorded for half an hour and then dropped. That produces the same
label for a refused token as for a bought one, at no risk, and it is what
lets an entry filter be scored over the region it currently rejects.

Deliberately not done here:

- **No judgement.** The watchlist takes whatever the floor refused, including
  tokens that are obviously bad. A sample of refusals that we pre-filtered is
  the censoring problem again, one level down.
- **Safety refusals are watched too.** Nothing is bought, so there is nothing
  to be unsafe about, and "how does a honeypot's price actually behave?" is a
  question worth having an answer to.
- **Held tokens are never enrolled.** They are already priced by `run_exits`,
  on a faster clock, and two writers on one token would fight over the
  block-id dedup in `prices.save`.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Iterable

from . import prices, store

#: Ticks land in the ordinary `ticks` table, tagged so a later query can tell
#: an observation we paid for from one we merely watched. They have to share a
#: table: the label is computed from `ticks`, and a training set assembled from
#: two tables with two code paths is a training set with two sets of bugs.
SOURCE = "watch"


def active(conn: sqlite3.Connection, at: int | None = None) -> list[str]:
    """The tokens currently being watched."""
    at = store.now() if at is None else at
    return [r["token"] for r in store.rows(
        conn, "SELECT token FROM watchlist WHERE done = 0 AND until > ? "
              "ORDER BY started_at", (at,))]


def expire(conn: sqlite3.Connection, at: int | None = None) -> int:
    """Close out watches whose half hour is up. Returns how many."""
    at = store.now() if at is None else at
    cursor = conn.execute(
        "UPDATE watchlist SET done = 1, ended_at = ? WHERE done = 0 AND until <= ?",
        (at, at))
    return cursor.rowcount or 0


def enrol(conn: sqlite3.Connection, refused: Iterable[dict], s: Any,
          at: int | None = None) -> list[str]:
    """Add refused tokens to the watchlist, up to the ceiling.

    `0` for either setting means off, the same as everywhere else. A token
    already being watched is not re-enrolled: restarting its clock would let a
    token that keeps appearing in the trending list be watched forever, and
    the second watch would overlap the first in the tick table.
    """
    limit = int(getattr(s, "watch_max", 0) or 0)
    minutes = float(getattr(s, "watch_min", 0) or 0)
    if limit <= 0 or minutes <= 0:
        return []

    at = store.now() if at is None else at
    expire(conn, at)

    room = limit - len(active(conn, at))
    if room <= 0:
        return []

    held = {r["token"] for r in store.rows(
        conn, "SELECT DISTINCT l.token FROM rungs r JOIN ladders l "
              "ON l.id = r.ladder_id WHERE r.result IS NULL")}
    watched = {r["token"] for r in store.rows(
        conn, "SELECT token FROM watchlist WHERE done = 0")}

    added: list[str] = []
    for observation in refused:
        if room <= 0:
            break
        token = observation.get("token")
        if not token or token in held or token in watched:
            continue
        store.insert(conn, "watchlist", {
            "token": token,
            "symbol": observation.get("symbol") or "",
            "started_at": at,
            "until": at + int(minutes * 60),
            "reason": observation.get("_code") or "refused",
        })
        watched.add(token)
        added.append(token)
        room -= 1
    return added


def run(conn: sqlite3.Connection, s: Any) -> int:
    """Price everything on the watchlist. Returns how many ticks were written.

    Failures here are swallowed by the caller, not by this function: a watch
    is research, and research must never be able to delay an exit.
    """
    tokens = active(conn)
    if not tokens:
        return 0
    ticks = prices.fetch(tokens)
    tagged = [prices.Tick(token=t.token, price=t.price, at=t.at,
                          liquidity=t.liquidity, block_id=t.block_id,
                          source=SOURCE)
              for t in ticks.values()]
    written = prices.save(conn, tagged)
    prices.note_seen(conn, tagged)
    return written
