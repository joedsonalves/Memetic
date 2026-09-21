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

#: The aggregator sometimes prices a token through a different pool, and the
#: `liquidity` it reports changes with it. Measured on 7s5kfdQE: 7.14e-05 at
#: $12,705 of liquidity, then 8.57e-04 at $146,497, then 7.22e-05 at $12,550 -
#: a 12x "move" that is really two pools being quoted alternately. Across the
#: 200 busiest tokens, **43% of price jumps of 3x or more arrive with a
#: liquidity jump of 3x or more**. That makes liquidity a far sharper tell
#: than the shape of the price alone, and it costs nothing: the field is
#: already stored on every tick.
POOL_RATIO = 3.0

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


def patient(hold_sec: float, trail_pct: float,
             hard_stop_pct: float = 0.0) -> Callable[[float, Path], Outcome]:
    """No trailing stop at all for the first `hold_sec`, then trail.

    The rule this database asked for. Of 290 closed entries whose path after
    the exit was clean, **49 saw the token pass +50% after we were stopped
    out, 15 passed +100%, and 7 passed +200%** - which is the whole reason the
    closed book tops out at +113% while two open positions sit above +200%.
    A 5% trail cannot survive an ordinary pullback inside a move that big.

    So the trail is switched off while the position is young and a plain stop
    holds the downside, which is the opposite trade-off from `armed_trail`:
    that one waits for proof before protecting, this one waits for time before
    interfering. Both are guesses until this scores them.
    """
    def rule(entry: float, path: Path) -> Outcome:
        start = path[0]["at"] if path else 0
        peak = entry
        floor = entry * (1 - hard_stop_pct / 100) if hard_stop_pct else 0.0
        for i, tick in enumerate(path):
            price = tick["price"]
            if price > peak:
                peak = price
            if tick["at"] - start < hold_sec:
                if floor and _at_most(price, floor):
                    return Outcome(price / entry, price, i + 1,
                                   f"stop -{hard_stop_pct:g}% while young")
                continue
            if _at_most(price, peak * (1 - trail_pct / 100)):
                return Outcome(price / entry, price, i + 1,
                               f"trail {trail_pct:g}% after {hold_sec / 60:g}min")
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
    "hold 5min, then trail 10%": patient(300, 10, hard_stop_pct=30),
    "hold 15min, then trail 15%": patient(900, 15, hard_stop_pct=40),
    "trail 25%": trailing(25),
    "trail 40%": trailing(40),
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


def switched_pool(before: dict, tick: dict) -> bool:
    """Did the quote move because the price moved, or because the pool did?

    A price and its liquidity are read from the same route in the same call.
    When both jump together the aggregator answered from somewhere else, and
    the two numbers are not on the same ruler - the same mistake as pricing an
    entry from one feed and its exit from another, one level down.
    """
    a, b = before.get("liquidity"), tick.get("liquidity")
    if not a or not b:
        return False
    price_jumped = (before["price"] > 0 and tick["price"] > 0
                    and max(tick["price"] / before["price"],
                            before["price"] / tick["price"]) >= SPIKE_RATIO)
    return price_jumped and max(b / a, a / b) >= POOL_RATIO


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
    base_i = 0
    i = 1
    while i < len(ticks):
        # Compare against the last tick still standing, never against one just
        # discarded. A pool switch lasting two readings had its first dropped
        # and its second kept, because the second agreed with the first - and
        # that one surviving reading was a +1542% entry in the rule table.
        before, tick = ticks[base_i], ticks[i]
        if before["price"] <= 0 or tick["price"] <= 0:
            base_i = i
            i += 1
            continue
        if max(tick["price"] / before["price"],
               before["price"] / tick["price"]) < SPIKE_RATIO:
            base_i = i
            i += 1
            continue
        if switched_pool(before, tick):
            # A different pool, not a different price. No retrace needed: the
            # liquidity already said this number is on another ruler.
            keep[i] = False
            i += 1
            continue
        # An excursion started. Does it come back, and how fast?
        for j in range(i + 1, len(ticks)):
            later = ticks[j]["price"]
            if later <= 0:
                continue
            if max(later / before["price"], before["price"] / later) <= NEIGHBOUR_TOLERANCE:
                if ticks[j]["at"] - ticks[i]["at"] <= SPIKE_MAX_SEC:
                    for k in range(i, j):
                        keep[k] = False
                base_i = j
                i = j + 1
                break
        else:
            break       # never came back: a real move, and the path ends in it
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
    if any(switched_pool(a, b) for a, b in zip(blocks, blocks[1:])):
        return {"blocks": len(prices_), "max_jump": worst, "path": "pool"}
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

    **It does not multiply the multiples.** It used to, on the reasoning that a
    ladder compounds - and within one token it does. But these entries run in
    *parallel*, twenty at a time, each staking about a SOL out of a hundred.
    Multiplying 211 of them together describes a strategy that puts the entire
    bankroll into one trade, waits, then puts all of it into the next. Nobody
    runs that, and it is what printed 2,637x next to a +0.68% median.

    What is reported instead is what the bot actually does: stake the same
    amount on every entry and add up the results. That number can be read
    directly as "per SOL staked", and it cannot be carried by one row.
    """
    rules = rules or DEFAULT_RULES
    entries = paths(conn, min_ticks)
    results = []

    for name, rule in rules.items():
        outcomes = [rule(e["entry_price"], e["path"]) for e in entries]
        if not outcomes:
            continue
        multiples = [o.multiple for o in outcomes]
        # Equal stake on every entry, results added. This is what the bot does:
        # about a SOL per entry, twenty entries live at once.
        per_sol = sum(m - 1 for m in multiples) / len(multiples)
        total_sol = sum(m - 1 for m in multiples)
        wins = sum(1 for m in multiples if m > 1)

        # A rule that has not fired is not being compared - it is being marked
        # to the same open book as every other rule. `trail 25%` and `trail 5%`
        # printed the identical figure while one had closed 229 entries and the
        # other 6, because 96% of the second's number was unrealised. So the
        # settled average is kept apart, over the entries the rule really
        # closed, and it is the only one worth ranking on.
        settled = [o.multiple for o in outcomes if o.reason != "still open"]
        settled_pct = (sum(m - 1 for m in settled) / len(settled) * 100
                       if settled else 0.0)

        # Which single entry decided this, and what is left without it. A
        # compounded product is a multiplication, so one entry can carry all of
        # it while looking like a row among sixty. That was not a hypothetical
        # here: three entries in one token were the whole figure, and the table
        # gave no way to see it.
        top = max(range(len(multiples)), key=lambda i: abs(multiples[i] - 1))
        rest = [m for i, m in enumerate(multiples) if i != top]
        without_top = (sum(m - 1 for m in rest) / len(rest) * 100) if rest else 0.0
        token_of_top = entries[top]["symbol"] or entries[top]["token"][:8]

        results.append({
            "rule": name,
            "entries": len(outcomes),
            "per_entry_pct": per_sol * 100,
            "settled_pct": settled_pct,
            "settled": len(settled),
            "total_sol": total_sol,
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
    # Ranked on what actually closed, and a rule that has closed almost
    # nothing sinks rather than borrowing the open book's mark.
    results.sort(key=lambda r: (r["settled"] >= 20, r["settled_pct"]), reverse=True)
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
