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
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import chain, store, tags, wallets
from .errors import MeticError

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


# --- what a day trader looks like on the chain ---------------------------
#
# The PRD's M1: complete buy -> sell cycles, enough of them, held briefly.
# Everything below is arithmetic over a list of trades and touches nothing -
# same discipline as `ladder.py`, and for the same reason. The definition of
# a day trader is the most arguable thing in this project, so it has to be
# possible to argue with it without a network.

#: A position is closed when the balance falls to this share of what it was.
#: Routers and rent leave dust behind, so "sold everything" almost never
#: reconstructs as exactly zero.
CLOSED_SHARE = 0.015


@dataclass(frozen=True)
class RoundTrip:
    """One complete buy -> sell cycle in a single token."""
    token: str
    opened_at: int
    closed_at: int
    cost_sol: float
    proceeds_sol: float

    @property
    def hold_min(self) -> float:
        return max(0.0, (self.closed_at - self.opened_at) / 60)

    @property
    def pct(self) -> float:
        """The return, in SOL, on what it actually staked.

        In SOL and never in dollars: the chain gives the SOL on both sides,
        and converting would need a price at two separate moments - a second
        ruler inside a measurement that does not need one.
        """
        if self.cost_sol <= 0:
            return 0.0
        return (self.proceeds_sol - self.cost_sol) / self.cost_sol * 100


@dataclass
class _Open:
    opened_at: int = 0
    cost_sol: float = 0.0
    proceeds_sol: float = 0.0


def round_trips(trades: list[chain.Trade]
                ) -> tuple[list[RoundTrip], list[chain.Trade]]:
    """Pair a wallet's trades into complete cycles.

    Also returns the **sells that never had an opening buy**, which is the
    most useful thing this function finds and not what it was written for.

    They come back as the trades themselves rather than as a count, and that
    is the whole correction: counted, this gate refused a genuine scalper
    because two of its eight transactions were sweeping $9 of leftover dust
    back into SOL. Weighed in SOL it does not, because a distributor's
    unbought sells ARE its activity while a scalper's are its rounding.

    MemeSol's candidate table is full of wallets showing 5 buys against 131
    sells at 700% ROI, and every one of them looks magnificent to a screening
    gate. They are not traders. They received tokens - an airdrop, a fee
    share, a distribution - and sold them, so the profit has no cost under it
    and there is nothing to copy, because there was never a buy. GMGN calls
    this `transfer_in`; the chain shows it plainly, as a sell out of a
    balance the wallet was never seen paying for.

    A position opens on a buy into nothing and closes when the balance is
    gone. Both facts come off the transaction rather than from a
    reconstruction, which is the whole reason the chain is the right eye.
    """
    open_now: dict[str, _Open] = {}
    done: list[RoundTrip] = []
    orphans: list[chain.Trade] = []

    for trade in sorted(trades, key=lambda t: t.at):
        if trade.side == "buy":
            position = open_now.get(trade.mint)
            if position is None:
                position = _Open(opened_at=trade.at)
                open_now[trade.mint] = position
            position.cost_sol += trade.sol_size
            continue

        position = open_now.get(trade.mint)
        if position is None:
            orphans.append(trade)    # it sold what it was never seen buying
            continue
        position.proceeds_sol += trade.sol_size

        held_before = trade.balance_before
        if held_before <= 0 or trade.balance_after <= held_before * CLOSED_SHARE:
            done.append(RoundTrip(
                token=trade.mint, opened_at=position.opened_at,
                closed_at=trade.at, cost_sol=position.cost_sol,
                proceeds_sol=position.proceeds_sol))
            del open_now[trade.mint]

    return done, orphans


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def profile(trades: list[chain.Trade], window_hours: float = 24.0,
            now: int = 0) -> dict:
    """Measure a wallet. This only counts; `judge()` decides.

    `mean_pct` is reported beside `mean_pct_ex_best` - the same mean without
    the single best round trip. That pairing is a rule in this project rather
    than a nicety: one trade can carry an average entirely, and a wallet
    whose mean collapses without its best is a swing trader wearing a day
    trader's costume. The median is the ranking for the same reason, and the
    two disagreeing is itself the signal.
    """
    now = now or int(time.time())
    cutoff = now - int(window_hours * 3600) if window_hours else 0
    inside = [t for t in trades if t.at >= cutoff]

    done, orphans = round_trips(inside)
    returns = [r.pct for r in done]
    holds = [r.hold_min for r in done]
    costs = [r.cost_sol for r in done]

    # In SOL, not in transactions. A scalper sweeping leftover dust back into
    # SOL produces the same COUNT of unbought sells as a distributor dumping
    # what it was handed, and about a hundredth of the value.
    orphan_sol = sum(t.sol_size for t in orphans)
    traded_sol = orphan_sol + sum(costs)

    # The span the wallet was actually seen over, not the window asked for. A
    # wallet whose entire visible history is twenty minutes long has not been
    # trading slowly for a day, and dividing by 24 would say that it had.
    span_sec = (max(t.at for t in inside) - min(t.at for t in inside)) if inside else 0
    span_h = max(span_sec / 3600, 1 / 60) if inside else 0.0

    without_best = sorted(returns)[:-1]

    return {
        "trades": len(inside),
        "roundtrips": len(done),
        "orphan_sells": len(orphans),
        "orphan_sol": round(orphan_sol, 6),
        "orphan_share": round(orphan_sol / traded_sol, 4) if traded_sol else 0.0,
        "median_hold_min": round(_median(holds), 2),
        "trades_per_hour": round(len(inside) / span_h, 3) if span_h else 0.0,
        "win_rate": (round(sum(1 for r in returns if r > 0) / len(returns), 4)
                     if returns else 0.0),
        "median_pct": round(_median(returns), 3),
        "mean_pct": round(sum(returns) / len(returns), 3) if returns else 0.0,
        "mean_pct_ex_best": (round(sum(without_best) / len(without_best), 3)
                             if without_best else 0.0),
        "median_sol": round(_median(costs), 5),
        "profile_window_h": round(span_h, 2),
    }


def judge(measured: dict, s: Any) -> str:
    """Why this wallet is not worth following. '' means it is.

    Every floor here is a setting and every one is a guess, exactly as the
    token floor was before it got measured. `0` turns one off.
    """
    if not measured["trades"]:
        return "no trades on the chain in the window - nothing to measure"

    most = float(s.dt_max_transfer_share or 0)
    if most and measured["orphan_share"] * 100 > most:
        return (f"{measured['orphan_share'] * 100:.0f}% of the SOL it moved "
                f"came from {measured['orphan_sells']} sell(s) with no buy "
                f"under them - it is selling what it was given, not trading")

    need = int(s.dt_min_roundtrips or 0)
    if need and measured["roundtrips"] < need:
        return (f"{measured['roundtrips']} complete buy-to-sell cycles in "
                f"{measured['profile_window_h']:.1f}h, floor {need}")

    ceiling = float(s.dt_max_hold_min or 0)
    if ceiling and measured["median_hold_min"] > ceiling:
        return (f"holds {measured['median_hold_min']:.0f} min at the median, "
                f"ceiling {ceiling:.0f} - that is not this market")

    floor = float(s.dt_min_median_pct or 0)
    if floor and measured["median_pct"] < floor:
        return (f"typical round trip {measured['median_pct']:+.1f}%, floor "
                f"{floor:+.1f}%")

    rate = float(s.dt_min_win_rate or 0)
    if rate and measured["win_rate"] * 100 < rate:
        return (f"wins {measured['win_rate'] * 100:.0f}% of its round trips, "
                f"floor {rate:.0f}%")

    size = float(s.dt_min_median_sol or 0)
    if size and measured["median_sol"] < size:
        return (f"typical entry {measured['median_sol']:.3g} SOL, floor "
                f"{size:.3g} - too small to be trading seriously")
    return ""


def profile_one(conn: sqlite3.Connection, s: Any) -> dict | None:
    """Read one candidate off the chain and decide about it. None when done.

    Most-sighted first: a wallet seen nine times in our own pools is a better
    use of the calls than one seen once.
    """
    waiting = wallets.pending(conn, limit=1)
    if not waiting:
        return None
    address = waiting[0]["address"]
    # Counted before the attempt, not after. A read that throws, times out or
    # takes the process down with it must still have cost this wallet its
    # place in the queue.
    wallets.attempted(conn, address)

    try:
        trades, newest, unread = chain.trades_since(
            address, limit=int(s.dt_profile_trades or 60))
    except MeticError as exc:
        # A wallet that could not be read is not a wallet that did nothing,
        # so it stays a candidate rather than being refused. The attempt is
        # already counted, which is what sends it behind everybody nobody has
        # tried yet.
        return {"address": address, "unreadable": str(exc)}

    # A partial read is not evidence, and refusing on one is permanent. The
    # public node answers a throttled batch with HTTP 200 and a per-item 429
    # inside it, so a busy wallet comes back looking quiet; judging that read
    # marks it "not trading" forever on the strength of somebody else's rate
    # limit. It stays a candidate, and the attempt is already counted, which
    # is what sends it to the back of the queue instead of round again.
    tolerance = float(s.dt_max_unread_share or 0)
    asked = len(trades) + unread
    if tolerance and unread and unread / asked * 100 > tolerance:
        return {"address": address, "partial": unread, "trades": len(trades)}

    measured = profile(trades, window_hours=float(s.dt_window_hours or 24))
    measured["unread"] = unread
    reason = judge(measured, s)
    if reason:
        wallets.reject(conn, address, reason)
        return {"address": address, "rejected": reason, **measured}

    wallets.profiled(conn, address, measured)
    store.update(conn, "targets",
                 {"mean_pct": measured["mean_pct"],
                  "mean_pct_ex_best": measured["mean_pct_ex_best"],
                  "orphan_sells": measured["orphan_sells"]},
                 "address = ?", (address,))
    # The cursor starts at the newest thing it has already done. A wallet
    # followed without one would replay its whole recent history as though it
    # were happening now.
    wallets.set_cursor(conn, address, newest)
    return {"address": address, "profiled": True, **measured}


#: In-process, not history. The database has no business knowing when a timer
#: last fired.
_last_tick: float = 0.0


def tick(conn: sqlite3.Connection, s: Any) -> dict:
    """A little profiling, on its own slow clock.

    Bounded by the wall clock rather than by the cycle, because a cycle is
    seconds long and finding a wallet is never urgent. Copying a trade is
    always more urgent than finding somebody new to copy.
    """
    global _last_tick
    done = {"profiled": 0, "rejected": 0, "unreadable": 0}
    budget = int(s.hunt_profile_per_cycle or 0)
    if not budget:
        return done

    interval = float(s.hunt_interval_sec or 0)
    now = time.monotonic()
    if interval and now - _last_tick < interval:
        return done
    _last_tick = now

    while budget:
        result = profile_one(conn, s)
        if result is None:
            break
        if result.get("profiled"):
            done["profiled"] += 1
        elif result.get("rejected"):
            done["rejected"] += 1
        else:
            # Unreadable or only partly read. Both mean the same thing here:
            # nothing was decided, and the wallet is still a candidate.
            done["unreadable"] += 1
        budget -= 1
    return done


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
