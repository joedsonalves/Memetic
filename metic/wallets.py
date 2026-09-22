"""The wallets, and what standing each one has.

A wallet moves through four states, and it never goes backwards by accident:

    candidate  ->  profiled  ->  following  ->  dropped
                       \\
                        ->  rejected

- **candidate** — seen somewhere. Nothing is known about it yet.
- **profiled** — measured against the day-trade profile and it passed.
- **following** — being polled, and its buys become entry candidates.
- **rejected** — measured and it failed, *with the reason kept*.
- **dropped** — was followed and is not any more, with the reason kept.

**A rejected wallet keeps its row.** The day-trade profile is a guess, exactly
like the token floor was, and "what did my filter cost me" cannot be answered
from the wallets that passed it. `rejected()` is the answer to that question
and it is on the dashboard for the same reason the refusals table is.

**Nothing here decides whether a wallet is good.** That is `hunt.py`, which
measures. This module only records what was decided, and enforces that a
decision is written down with its reason.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from . import store
from .chain import Trade, valid_address

#: How a shortlist is ordered. Not one of them is total realised profit, and
#: that is deliberate: [[Never rank on a number one entry can carry]]. A
#: wallet that made $50,000 on one token and lost on ninety others tops a
#: realised ranking and is the opposite of what day trading is.
RANKINGS = {
    # The default. How often it goes round, times how well the typical round
    # goes - a median, so one enormous trade cannot carry it.
    "edge": "median_pct * trades_per_hour DESC, roundtrips DESC",
    "consistency": "win_rate DESC, roundtrips DESC",
    "speed": "trades_per_hour DESC, roundtrips DESC",
    "roundtrips": "roundtrips DESC, median_pct DESC",
    "recent": "last_seen DESC",
    # Here for comparison, and only for comparison: it is the ranking MemeSol
    # uses, and seeing it beside `edge` is how the difference between the two
    # projects stays visible rather than theoretical.
    "realized": "realized_usd DESC",
}

ACTIVE = ("following",)


def _rank(name: str) -> str:
    return RANKINGS.get(str(name or "").strip().lower(), RANKINGS["edge"])


# --- seeing one ----------------------------------------------------------

def see(conn: sqlite3.Connection, address: str, source: str,
        label: str = "", tags: str = "") -> bool:
    """Record a sighting. True when this is a wallet we had not seen.

    A wallet already known has its `sightings` counted up rather than being
    written again. The count is itself a signal - a wallet that keeps
    appearing in the pools we are already watching is trading our market -
    and it is the cheapest signal there is, because it costs nothing to
    collect.
    """
    address = (address or "").strip()
    if not valid_address(address):
        return False
    at = store.now()
    cursor = conn.execute(
        "INSERT INTO targets (address, label, source, tags, first_seen, "
        "                     last_seen, sightings) "
        "VALUES (?, ?, ?, ?, ?, ?, 1) "
        "ON CONFLICT(address) DO UPDATE SET "
        "  sightings = sightings + 1, last_seen = excluded.last_seen, "
        "  tags = COALESCE(NULLIF(excluded.tags, ''), tags), "
        "  label = COALESCE(NULLIF(targets.label, ''), excluded.label)",
        (address, label[:60], source, tags, at, at))
    # `rowcount` is 1 for both halves of an upsert, so it cannot tell a new
    # wallet from a returning one. The sighting count can.
    found = store.row(conn, "SELECT sightings FROM targets WHERE address = ?",
                      (address,))
    return bool(found) and found["sightings"] == 1


def get(conn: sqlite3.Connection, address: str) -> dict | None:
    return store.row(conn, "SELECT * FROM targets WHERE address = ?",
                     ((address or "").strip(),))


# --- deciding about one --------------------------------------------------

def reject(conn: sqlite3.Connection, address: str, reason: str) -> None:
    """Refuse a wallet, keeping why. A refusal with no reason is not a
    measurement, it is an opinion, and it cannot be argued with later."""
    store.update(conn, "targets",
                 {"state": "rejected", "reject_reason": reason[:300],
                  "last_seen": store.now()},
                 "address = ?", ((address or "").strip(),))


def profiled(conn: sqlite3.Connection, address: str, profile: dict) -> None:
    """Write the measured day-trade profile and mark the wallet passed."""
    data = {k: profile[k] for k in (
        "roundtrips", "median_hold_min", "trades_per_hour", "win_rate",
        "median_pct", "median_sol", "profile_window_h") if k in profile}
    data.update({"profiled_at": store.now(), "state": "profiled",
                 "reject_reason": ""})
    store.update(conn, "targets", data, "address = ?",
                 ((address or "").strip(),))


def follow(conn: sqlite3.Connection, address: str) -> bool:
    """Start copying this wallet's entries.

    A rejected wallet cannot be followed by accident - promoting one takes
    profiling it again, which is the only thing that can clear the refusal.
    """
    address = (address or "").strip()
    found = get(conn, address)
    if not found or found["state"] == "rejected":
        return False
    if found["state"] == "following":
        return True
    store.update(conn, "targets",
                 {"state": "following", "following_since": store.now(),
                  "dropped_at": None},
                 "address = ?", (address,))
    return True


def drop(conn: sqlite3.Connection, address: str, reason: str) -> None:
    """Stop copying, keeping why and keeping the cursor.

    The cursor stays because a wallet dropped for going quiet and picked up
    again a day later must not replay a day of trades as though they were
    happening now.
    """
    store.update(conn, "targets",
                 {"state": "dropped", "dropped_at": store.now(),
                  "reject_reason": reason[:300]},
                 "address = ?", ((address or "").strip(),))


# --- reading them back ---------------------------------------------------

def following(conn: sqlite3.Connection) -> list[dict]:
    """The wallets being polled, oldest poll first.

    Ordered by `last_seen` ascending so a budget that only covers half of
    them covers a different half next time. Ordered any other way, the
    wallets at the bottom of the list are never polled at all.

    `address` breaks the tie, and it is not decoration: `last_seen` is whole
    seconds, so two wallets polled in the same second are equal here and
    sqlite may then return them in any order it likes. An arbitrary order is
    one a wallet can sit at the wrong end of forever. A fixed one only lasts
    until the wallet ahead is polled and its clock moves on.
    """
    return store.rows(
        conn, "SELECT * FROM targets WHERE state = 'following' "
              "ORDER BY last_seen ASC, address ASC")


def shortlist(conn: sqlite3.Connection, limit: int = 40,
              rank_by: str = "edge") -> list[dict]:
    """The wallets worth attention - profiled or already followed."""
    return store.rows(
        conn, "SELECT * FROM targets WHERE state IN ('profiled', 'following') "
              f"ORDER BY {_rank(rank_by)} LIMIT ?", (limit,))


def rejected(conn: sqlite3.Connection, limit: int = 25) -> list[dict]:
    """What the day-trade profile cost, with the reason for each."""
    return store.rows(
        conn, "SELECT address, label, tags, sightings, roundtrips, "
              "median_hold_min, win_rate, realized_usd, reject_reason "
              "FROM targets WHERE state = 'rejected' AND reject_reason != '' "
              "ORDER BY sightings DESC, last_seen DESC LIMIT ?", (limit,))


def pending(conn: sqlite3.Connection, limit: int = 50) -> list[dict]:
    """Candidates not yet profiled, in the order they are worth paying for.

    Untried first, then most-sighted: profiling costs about six RPC calls, and
    a wallet seen nine times in our own pools is a better use of them than one
    seen once.

    `profile_attempts` leads, and it is there because the obvious alternative
    is backwards. Ordering by the clock and touching it on a failure moves the
    wallet that just failed to the FRONT of a most-recent-first queue, so a
    wallet the node cannot read gets retried every pass forever, ahead of
    everyone nobody has tried at all.
    """
    return store.rows(
        conn, "SELECT * FROM targets WHERE state = 'candidate' "
              "ORDER BY profile_attempts ASC, sightings DESC, last_seen DESC "
              "LIMIT ?", (limit,))


def attempted(conn: sqlite3.Connection, address: str) -> None:
    """Note that profiling this wallet was tried, whatever came of it."""
    conn.execute(
        "UPDATE targets SET profile_attempts = profile_attempts + 1 "
        "WHERE address = ?", ((address or "").strip(),))


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    tally = {r["state"]: r["n"] for r in store.rows(
        conn, "SELECT state, COUNT(*) n FROM targets GROUP BY state")}
    return {state: tally.get(state, 0) for state in
            ("candidate", "profiled", "following", "rejected", "dropped")} | {
        "total": sum(tally.values())}


# --- the cursor ----------------------------------------------------------

def cursor(conn: sqlite3.Connection, address: str) -> str:
    found = get(conn, address)
    return (found or {}).get("last_signature") or ""


def set_cursor(conn: sqlite3.Connection, address: str, signature: str) -> None:
    if not signature:
        return
    store.update(conn, "targets",
                 {"last_signature": signature, "last_seen": store.now()},
                 "address = ?", ((address or "").strip(),))


# --- what they did -------------------------------------------------------

def record(conn: sqlite3.Connection, trade: Trade, symbol: str = "",
           seen_at: int = 0) -> bool:
    """Append a trade read off the chain. False when it was already there.

    `lag_sec` is written here rather than computed later, because later the
    only clock available is the one that says how long ago the trade
    happened - not how long ago *we found out*. Those are different numbers
    and the second one is the one that decides whether polling is fast
    enough to copy anybody.
    """
    seen_at = seen_at or store.now()
    try:
        cursor_ = conn.execute(
            "INSERT OR IGNORE INTO wallet_trades "
            "(signature, address, side, token, symbol, amount, "
            " balance_before, balance_after, fraction, sol_delta, at, "
            " seen_at, lag_sec) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (trade.signature, trade.wallet, trade.side, trade.mint, symbol[:30],
             trade.amount, trade.balance_before, trade.balance_after,
             trade.fraction, trade.sol_delta, trade.at, seen_at,
             max(0, seen_at - trade.at)))
    except sqlite3.Error:
        return False
    return bool(cursor_.rowcount)


def settle(conn: sqlite3.Connection, signature: str, outcome: str) -> None:
    """Mark a trade dealt with, and say what happened to it.

    Every trade ends up handled, including the ones nothing was done about.
    A queue that only records the copies grows forever and says nothing about
    why the rest were passed over.
    """
    conn.execute(
        "UPDATE wallet_trades SET handled = 1, outcome = ? WHERE signature = ?",
        (outcome[:200], signature))


def unhandled(conn: sqlite3.Connection, side: str = "buy",
              limit: int = 50) -> list[dict]:
    """Trades read but not yet acted on, oldest first.

    Oldest first because a backlog has to drain in the order it arrived; the
    age gate that throws away a stale signal is `mimic.py`'s job, and it
    needs to see the stale ones to throw them away.
    """
    return store.rows(
        conn, "SELECT * FROM wallet_trades WHERE handled = 0 AND side = ? "
              "ORDER BY at ASC LIMIT ?", (side, limit))


def lag(conn: sqlite3.Connection, since: int = 0) -> dict:
    """How old a copied trade already was when we found out about it.

    The PRD leaves poll-versus-WebSocket to be decided on a measured number
    rather than an argument. This is the number.
    """
    rows = store.rows(
        conn, "SELECT lag_sec FROM wallet_trades WHERE seen_at >= ? "
              "ORDER BY lag_sec", (since,))
    if not rows:
        return {"n": 0, "median": 0.0, "worst": 0.0}
    values = [r["lag_sec"] for r in rows]
    return {"n": len(values), "median": float(values[len(values) // 2]),
            "worst": float(values[-1])}
