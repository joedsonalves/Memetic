"""Finding our own day traders.

MemeSol finds wallets too, and its shortlist is the wrong shortlist. Its
gates say `too fast to copy` at 500 buys and `too fast to be hunting big
shots` under an hour's hold - which is a precise description of everything
Memetic wants. Its `classify()` calls anything under a twenty-four hour hold
a day trader, and a twenty-four hour hold is not this market. Importing its
verdicts would import its question.

So its wallets are worth having and its answers are not, and this module
takes exactly that position: every wallet arrives here as a **candidate**
carrying only facts - the address, where it came from, GMGN's tags - and is
measured again by a rule that belongs to this project.

## Where candidates come from

**The pools we are already reading.** `depth.py` fetches the transactions on
a token's pool on every entry check, to size the swaps. Those transactions
carry the fee payer, and the fee payer of a swap is the trader. So the people
trading a token that just cleared our own floor arrive for nothing - no extra
call, no extra latency, and no selection bias beyond the one the floor
already has, which is the bias we want. This is the permanent source.

**MemeSol's candidate table, once.** 1,490 wallets it has already collected
and mostly rejected, read straight out of its sqlite file. It is a head start
and nothing more: the import copies the address, the label and the tags, and
deliberately not the ROI, the style, the hold time or the verdict. Those were
measured under the other project's question.

## What is free and what is not

Harvesting costs nothing. Profiling costs calls, so it runs off the hot path
on its own clock, most-sighted wallet first - a wallet seen nine times in our
own pools is a better use of a call than one seen once.

A tag can refuse a wallet before it costs anything at all, and `tags.py` is
where that verdict lives - including the three tags whose verdict is the
opposite of MemeSol's.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from . import store, tags, wallets

#: Where MemeSol keeps its candidates, relative to this project. Both live
#: under the same "MEU PROJETOS" folder, and the import takes a path anyway -
#: this is only the guess that saves typing it.
MEMESOL_DB = (Path(__file__).resolve().parents[3]
              / "MemeSol" / "MemeSol" / "data" / "memesol.db")


def _tag_refusal(tag_list: str) -> str:
    """Why a wallet's tags disqualify it, before anything costs a call."""
    bad = tags.disqualifying(tag_list)
    if not bad:
        return ""
    first = tags.describe(bad[0])
    return f"tagged {', '.join(bad)} - {first['text']}"


def consider(conn: sqlite3.Connection, address: str, source: str,
             label: str = "", tag_list: str = "") -> str:
    """Record a wallet and refuse it on sight if its tags say to.

    Returns 'new', 'seen', 'refused' or '' for an address that is not one.
    The refusal happens here rather than in the profiler because it is free
    and the profiler is not: a `sniper` refused on arrival never costs the
    two calls it would take to discover it is fast and unfollowable.
    """
    if not wallets.see(conn, address, source, label=label, tags=tag_list):
        existing = wallets.get(conn, address)
        if existing and existing["state"] == "candidate":
            reason = _tag_refusal(existing["tags"])
            if reason:
                wallets.reject(conn, address, reason)
                return "refused"
        return "seen" if existing else ""

    reason = _tag_refusal(tag_list)
    if reason:
        wallets.reject(conn, address, reason)
        return "refused"
    return "new"


# --- the free source -----------------------------------------------------

def from_pool(conn: sqlite3.Connection, traders: Any) -> dict:
    """Take the wallets out of a depth reading.

    `depth.Depth.traders` is a byproduct of a call already paid for, so this
    is the one source that scales with how much the bot is already doing
    rather than with how many calls it can afford.
    """
    counted = {"new": 0, "seen": 0, "refused": 0}
    for address in traders or ():
        outcome = consider(conn, address, "pool")
        if outcome in counted:
            counted[outcome] += 1
    return counted


# --- the head start ------------------------------------------------------

def import_memesol(conn: sqlite3.Connection, path: Path | str | None = None,
                   limit: int = 0) -> dict:
    """Read MemeSol's candidate table and bring the addresses across.

    Read-only, by URI, because MemeSol is usually running while this runs.

    **Only facts cross.** The address, the label, the tags. Not the ROI, not
    the hold time, not the style, and above all not the verdict: a wallet
    MemeSol rejected for being too fast to copy is a wallet this project is
    specifically looking for, and one it shortlisted for a 104x on a single
    token is not. Its shortlist and its reject pile arrive here as the same
    thing, which is a list of addresses nobody has measured yet.
    """
    source = Path(path) if path else MEMESOL_DB
    if not source.exists():
        raise FileNotFoundError(f"MemeSol's database is not at {source}")

    other = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    other.row_factory = sqlite3.Row
    try:
        sql = ("SELECT address, name, tags FROM candidates "
               "ORDER BY trades_seen DESC, last_seen DESC")
        if limit:
            sql += f" LIMIT {int(limit)}"
        rows = other.execute(sql).fetchall()
    except sqlite3.Error as exc:
        raise sqlite3.Error(f"could not read {source}: {exc}") from exc
    finally:
        other.close()

    counted = {"read": len(rows), "new": 0, "seen": 0, "refused": 0}
    for row in rows:
        outcome = consider(conn, row["address"], "memesol",
                           label=row["name"] or "", tag_list=row["tags"] or "")
        if outcome in counted:
            counted[outcome] += 1
    conn.commit()
    return counted


def main(argv: list[str] | None = None) -> int:
    """`python -m metic.hunt --import-memesol` - the one-off head start."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Memetic - find wallets worth copying")
    parser.add_argument("--import-memesol", action="store_true",
                        help="bring MemeSol's candidate addresses across")
    parser.add_argument("--from", dest="path", default="",
                        help=f"path to memesol.db (default: {MEMESOL_DB})")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)

    conn = store.connect()
    if args.import_memesol:
        result = import_memesol(conn, args.path or None, limit=args.limit)
        print(f"read {result['read']} from MemeSol: {result['new']} new, "
              f"{result['seen']} already known, "
              f"{result['refused']} refused on their tags")
    else:
        parser.print_help()
        return 2
    counts = wallets.counts(conn)
    print(f"candidates {counts['candidate']}, profiled {counts['profiled']}, "
          f"following {counts['following']}, rejected {counts['rejected']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
