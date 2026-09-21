"""Scoring exit rules against price paths that already happened.

The temptation, when a 5% trail looks bad, is to change it to 10% and see what
happens. That takes a day, tests one alternative, and throws away the
comparison - because the market the new rule trades is not the market the old
one traded.

There is no need. Every tick is recorded, so **every exit rule can be scored
against the same real price paths, at the same time, without trading
anything.** A trail at 5%, a trail at 10%, a fixed take-profit at 10%, a
take-profit that arms a trail behind it - all replayed over the identical
sequence of prices that the live entries actually saw.

Two rules make the answers trustworthy:

- **It replays at the cadence the bot really had.** The gap between polls is
  part of the result, not an inconvenience to smooth over. A rule scored on
  a perfect continuous price is a rule scored on a market nobody trades in.
- **An entry with too few ticks is skipped, not estimated.** A path made of
  three prices does not prove anything about an exit rule, and a comparison
  padded with those is a comparison of noise.

What this cannot tell you: whether the fill would have been *available*. The
replay sells at a recorded price, and in the one case that mattered most -
a token that fell 99% between two ticks - there was no bid at any of them.
Rules are compared on the paths they shared; none of them escapes a rug.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Callable, Sequence

from . import prices, store

Path = Sequence[dict]          # ticks, oldest first

#: `100 * (1 + 10/100)` is 110.00000000000001, so a price of exactly 110 does
#: not clear a +10% target. Thresholds are therefore compared with a relative
#: tolerance: a rule that misses an exact touch is measuring floating point
#: rather than the market.
EPS = 1e-9

#: A block that moves a price by more than this **and is contradicted by the
#: next block** is a bad route quote, not a price. Real moves persist: a rug
#: stays down, a runner stays up. Only a round trip is impossible.
SPIKE_RATIO = 3.0

#: How close an excursion must come back to where it started to count as
#: having retraced rather than having moved.
NEIGHBOUR_TOLERANCE = 2.0

#: A move that retraces within this long was never a price anyone could trade
#: at. Beyond it, it was a real level that really held, however briefly.
SPIKE_MAX_SEC = 60


def _at_least(price: float, threshold: float) -> bool:
    return price >= threshold * (1 - EPS)


def _at_most(price: float, threshold: float) -> bool:
    return price <= threshold * (1 + EPS)


# --- the rules ----------------------------------------------------------

@dataclass(frozen=True)
class Outcome:
    multiple: float            # 1.05 means +5%
    exit_price: float
    ticks_held: int
    reason: str


def trailing(pct: float) -> Callable[[float, Path], Outcome]:
    """A trailing stop from the entry price - what the bot runs today."""
    def rule(entry: float, path: Path) -> Outcome:
        peak = entry
        for i, tick in enumerate(path):
            price = tick["price"]
            if price > peak:
                peak = price
            elif _at_most(price, peak * (1 - pct / 100)):
                return Outcome(price / entry, price, i + 1, f"trail {pct:g}%")
        last = path[-1]["price"] if path else entry
        return Outcome(last / entry, last, len(path), "still open")
    return rule


def take_profit(target_pct: float, stop_pct: float) -> Callable[[float, Path], Outcome]:
    """A fixed target with a fixed stop - no trailing at all.

    The plainest alternative, and the one worth measuring before believing:
    it takes the win at exactly the target instead of riding past it, which is
    a real cost on the rare entry that would have run.
    """
    def rule(entry: float, path: Path) -> Outcome:
        up, down = entry * (1 + target_pct / 100), entry * (1 - stop_pct / 100)
        for i, tick in enumerate(path):
            price = tick["price"]
            if _at_least(price, up):
                return Outcome(price / entry, price, i + 1, f"target +{target_pct:g}%")
            if _at_most(price, down):
                return Outcome(price / entry, price, i + 1, f"stop -{stop_pct:g}%")
        last = path[-1]["price"] if path else entry
        return Outcome(last / entry, last, len(path), "still open")
    return rule


def armed_trail(arm_pct: float, trail_pct: float,
                stop_pct: float = 0.0) -> Callable[[float, Path], Outcome]:
    """A trail that only starts after the position is up `arm_pct`.

    MemeSol's shape, brought over to be tested rather than assumed: until the
    trade has proven something there is a plain stop, and after that the trail
    protects the gain. It is the compromise between the other two rules, and
    the only way to know whether it beats them here is this.
    """
    def rule(entry: float, path: Path) -> Outcome:
        peak = entry
        armed = False
        floor = entry * (1 - stop_pct / 100) if stop_pct else 0.0
        for i, tick in enumerate(path):
            price = tick["price"]
            if price > peak:
                peak = price
            if not armed and _at_least(price, entry * (1 + arm_pct / 100)):
                armed = True
            if armed:
                if _at_most(price, peak * (1 - trail_pct / 100)):
                    return Outcome(price / entry, price, i + 1,
                                   f"trail {trail_pct:g}% after +{arm_pct:g}%")
            elif floor and _at_most(price, floor):
                return Outcome(price / entry, price, i + 1, f"stop -{stop_pct:g}%")
        last = path[-1]["price"] if path else entry
        return Outcome(last / entry, last, len(path), "still open")
    return rule


#: The set compared by default. Deliberately includes the rule in production,
#: so every number has something to be read against.
DEFAULT_RULES: dict[str, Callable[[float, Path], Outcome]] = {
    "trail 5% (live)": trailing(5),
    "trail 10%": trailing(10),
    "trail 15%": trailing(15),
    "take +10% / stop -5%": take_profit(10, 5),
    "take +20% / stop -10%": take_profit(20, 10),
    "trail 5% armed at +10%": armed_trail(10, 5, stop_pct=10),
}


# --- making a path out of ticks -----------------------------------------

def collapse(ticks: list[dict]) -> list[dict]:
    """One tick per block.

    The feed advances every few seconds and the bot polls faster than that, so
    the raw table holds the same observation two or three times over. Those
    copies cannot change what an exit rule does - a price already seen triggers
    nothing new - but they distort every count built on top: ticks held, how
    long a level lasted, how much of the record a single quote occupies.
    """
    out: list[dict] = []
    for tick in ticks:
        block = tick.get("block_id")
        if out and block is not None and out[-1].get("block_id") == block:
            continue
        out.append(tick)
    return out


def despike(ticks: list[dict]) -> list[dict]:
    """Drop excursions that fully retrace within seconds.

    One token in this database, ticker SCAM, printed 3.486e-05 for two minutes,
    then 5.498e-04 - **15.8x** - for about nine seconds, then 3.534e-05 again.
    Entries replayed against it booked +1569%, +1516% and +1477%, and those
    three numbers were the entire 566,639x the rule table was reporting.

    Nobody could have sold into that print. There was no bid at 5.5e-04; it was
    a route quote through a pool that could not have filled a dollar. A rule
    scored against it is scored against money that does not exist.

    The test is **duration, not size**. A memecoin really can do 15x - that is
    the whole reason for trading them - but a real 15x does not return to its
    starting price a few seconds later. So an excursion is removed only when it
    comes back to where it started, within `SPIKE_MAX_SEC`. A rug stays down, a
    runner stays up, and neither is touched however violent it was.

    An excursion still in progress at the end of a path has nothing after it to
    retrace into, so it is kept: unprovable rather than innocent. `score`
    reports what the single largest entry contributed for exactly that reason.
    """
    if len(ticks) < 3:
        return ticks
    keep = [True] * len(ticks)
    i = 1
    while i < len(ticks) - 1:
        base, price = ticks[i - 1]["price"], ticks[i]["price"]
        if base <= 0 or price <= 0 or max(price / base, base / price) < SPIKE_RATIO:
            i += 1
            continue
        # An excursion started. Does it come back, and how fast?
        for j in range(i + 1, len(ticks)):
            later = ticks[j]["price"]
            if later <= 0:
                continue
            if max(later / base, base / later) <= NEIGHBOUR_TOLERANCE:
                if ticks[j]["at"] - ticks[i]["at"] <= SPIKE_MAX_SEC:
                    for k in range(i, j):
                        keep[k] = False
                i = j
                break
        else:
            break       # never came back: a real move, and the path ends in it
        i += 1
    return [t for t, ok in zip(ticks, keep) if ok]


#: Below this, every move in a path was small enough that the block after it
#: agreed. Above it, one reading carried the result and deserves to be named.
GRADUAL_JUMP = 1.5


def signature(ticks: list[dict]) -> dict:
    """How a price path was built: block by block, or in one reading.

    The question this answers is the one worth asking of any large number the
    dashboard shows - "is that real?" - and it is answerable without leaving
    the database, because a real climb and a bad quote do not look alike.

    BMW went from 0.000508 to 0.001242 across 541 blocks with a largest single
    move of 1.02x. SCAM went 15.8x in one block and came back. Both showed a
    big percentage; only one of them was a price.

    Three verdicts, and none of them is a prediction about where the token goes
    next. They describe only how much of the number rests on a single reading.
    """
    blocks = collapse(ticks)
    prices_ = [t["price"] for t in blocks if t["price"] > 0]
    if len(prices_) < 3:
        return {"blocks": len(prices_), "max_jump": 0.0, "path": "short"}

    jumps = [b / a for a, b in zip(prices_, prices_[1:])]
    worst = max(max(jumps), 1 / min(jumps))
    if len(despike(blocks)) != len(blocks):
        verdict = "spiked"       # an excursion in here retraced within seconds
    elif worst >= GRADUAL_JUMP:
        verdict = "jumped"       # real so far, but one reading carries it
    else:
        verdict = "gradual"      # every move was confirmed by the next block
    return {"blocks": len(prices_), "max_jump": worst, "path": verdict}


# --- replaying the entries that really happened -------------------------

def paths(conn: sqlite3.Connection, min_ticks: int = 6) -> list[dict]:
    """Every entry the bot opened, with the prices that followed it.

    Open entries count too: their path so far is as real as a closed one's,
    and excluding them would quietly bias the comparison towards whatever the
    live rule happens to close early.
    """
    out = []
    for row in store.rows(
            conn,
            "SELECT r.id, r.entry_price, r.opened_at, r.closed_at, l.token, "
            "       l.symbol FROM rungs r JOIN ladders l ON l.id = r.ladder_id "
            "WHERE r.entry_price > 0 ORDER BY r.opened_at"):
        until = row["closed_at"] or store.now()
        ticks = despike(collapse(
            [t for t in prices.history(conn, row["token"],
                                       since=row["opened_at"], limit=3000)
             if t["at"] <= until]))
        if len(ticks) < min_ticks:
            continue        # too short to prove anything about a rule
        out.append({**row, "path": ticks})
    return out


def score(conn: sqlite3.Connection, rules: dict | None = None,
          min_ticks: int = 6) -> list[dict]:
    """Run every rule over every path and total the results.

    `total` is the product of the multiples, not their sum - these entries
    compound into each other in a ladder, and averaging them would describe a
    strategy nobody is running.
    """
    rules = rules or DEFAULT_RULES
    entries = paths(conn, min_ticks)
    results = []

    for name, rule in rules.items():
        outcomes = [rule(e["entry_price"], e["path"]) for e in entries]
        if not outcomes:
            continue
        multiples = [o.multiple for o in outcomes]
        compounded = 1.0
        for m in multiples:
            compounded *= m
        wins = sum(1 for m in multiples if m > 1)

        # Which single entry decided this, and what is left without it. A
        # compounded product is a multiplication, so one entry can carry all of
        # it while looking like a row among sixty. That was not a hypothetical
        # here: three entries in one token were the whole figure, and the table
        # gave no way to see it.
        top = max(range(len(multiples)), key=lambda i: abs(multiples[i] - 1))
        without_top = compounded / multiples[top] if multiples[top] else compounded
        token_of_top = entries[top]["symbol"] or entries[top]["token"][:8]

        results.append({
            "rule": name,
            "entries": len(outcomes),
            "compounded": compounded,
            "without_top": without_top,
            "top_symbol": token_of_top,
            "top_pct": (multiples[top] - 1) * 100,
            "resolved": sum(1 for o in outcomes if o.reason != "still open"),
            "mean_pct": (sum(multiples) / len(multiples) - 1) * 100,
            "median_pct": (sorted(multiples)[len(multiples) // 2] - 1) * 100,
            "best_pct": (max(multiples) - 1) * 100,
            "worst_pct": (min(multiples) - 1) * 100,
            "win_rate": wins / len(multiples) * 100,
            "still_open": sum(1 for o in outcomes if o.reason == "still open"),
            "median_ticks": sorted(o.ticks_held for o in outcomes)[len(outcomes) // 2],
        })
    results.sort(key=lambda r: r["compounded"], reverse=True)
    return results


def per_entry(conn: sqlite3.Connection, rules: dict | None = None,
              min_ticks: int = 6) -> list[dict]:
    """The same comparison, entry by entry - where a total hides the story."""
    rules = rules or DEFAULT_RULES
    out = []
    for entry in paths(conn, min_ticks):
        row = {"symbol": entry["symbol"], "token": entry["token"],
               "ticks": len(entry["path"]), "results": {}}
        for name, rule in rules.items():
            outcome = rule(entry["entry_price"], entry["path"])
            row["results"][name] = round((outcome.multiple - 1) * 100, 2)
        out.append(row)
    return out
