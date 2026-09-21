"""Scoring entry rules against observations that already happened.

`replay.py` does this for exits: every tick is kept, so every exit rule is
scored over the same real price paths without trading anything. This is the
same idea pointed at the other end of the trade.

    replay.py : exit rules  scored over recorded price paths
    train.py  : entry rules scored over recorded observations

The label is **the peak the token reached in the 30 minutes after the
observation**, on a despiked path - the token's potential, independent of what
our exit did with it. Scoring by our own result is useless: every result in
this database came from the same trailing stop, which flattens everything into
-0.45% to -4.16% regardless of the token.

Three disciplines make the answers worth anything, and all three exist because
the obvious version of this is a machine that manufactures false confidence.

**Rules are declared, never learned.** A dict of named predicates, exactly like
`replay.RULES`. With 1,500 samples, forty correlated fields and one day of
market, any optimiser finds gold that is not there. A rule somebody wrote down
and can argue about is a rule that can be wrong out loud.

**Every feature must be readable at the moment of entry.** `down_share`
separates beautifully and is measured over a token's whole life, which at
entry time is mostly the future. A leaked feature does not fail loudly - it
validates perfectly, gets promoted, does nothing live, and the conclusion
drawn is that the market changed. `ALLOWED` is the whitelist and the guarded
row enforces it.

**Nothing is ranked on the half it was chosen from.** `walk_forward` cuts by
the clock, never at random: a rule chosen on one slice is scored on the next,
and only the out-of-sample number is reported.
"""

from __future__ import annotations

import random
import sqlite3
import statistics
from dataclasses import dataclass
from typing import Any, Callable, Sequence

from . import replay, store

#: The 30-minute window. Every entry measurement in the vault is scored
#: against it; a different number here makes new results incomparable with
#: every one already written down.
LABEL_SEC = 30 * 60

#: A path this short does not describe an outcome. Same reasoning as
#: `replay`: an entry with too few ticks is skipped, not estimated.
MIN_TICKS = 5


#: The fields a rule may read: everything that is on a single observation row
#: at or before the moment of entry, and nothing else.
#:
#: What is deliberately absent is the whole point. `peak`, `end` and `trough`
#: are the label. `down_share`, `retention` and `max_drawdown` are computed
#: over a token's whole life and are therefore the future wearing a feature's
#: name. `peak_market_cap` is the same mistake arriving from the screener
#: already made.
ALLOWED = frozenset({
    "token", "symbol", "seen_at", "source",
    "price", "liquidity", "market_cap", "age_min",
    "volume", "swaps", "buys", "sells",
    "price_change_1m", "price_change_5m", "price_change_1h",
    "gap_sec", "volume_rate", "swaps_rate", "buys_rate", "sells_rate",
    "buy_share",
    "holder_count", "top10_rate", "bluechip_rate", "smart_degen_count",
    "renowned_count", "sniper_count", "bundler_rate", "bot_degen_rate",
    "rat_trader_rate", "is_wash_trading",
    "is_honeypot", "rug_ratio", "renounced_mint", "renounced_freeze",
    "burn_ratio", "launchpad", "creator", "initial_liquidity",
})

#: Fields that exist on a sample and must never reach a rule. Named rather
#: than merely absent, so the error says what was wrong instead of "unknown
#: key" - the difference between a five-second fix and an afternoon.
LEAKED = {
    "peak": "the label itself",
    "end": "the label itself",
    "trough": "the label itself",
    "down_share": "measured over the token's whole life",
    "retention": "measured over the token's whole life",
    "max_drawdown": "measured over the token's whole life",
    "peak_market_cap": "the screener's own high-water mark, set in the future",
}


class Leakage(Exception):
    """A rule read something that had not happened yet."""


class Guarded(dict):
    """An observation that refuses to answer for a field a rule may not read.

    A plain dict would return `None` for a leaked field and the rule would
    quietly evaluate to False on every row - a filter that looks merely
    useless rather than broken. This is the one place in the project where a
    raise is friendlier than a default.
    """

    def __getitem__(self, key: str) -> Any:
        self._check(key)
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        self._check(key)
        return super().get(key, default)

    @staticmethod
    def _check(key: str) -> None:
        if key in LEAKED:
            raise Leakage(f"{key!r} cannot be read at entry: {LEAKED[key]}")
        if key not in ALLOWED:
            raise Leakage(f"{key!r} is not an entry-time field - add it to "
                          f"train.ALLOWED if it really is on the observation")


Rule = Callable[[dict], bool]


@dataclass(frozen=True)
class Score:
    """What a rule did over a set of samples.

    `median_peak` is the headline, but it is never read alone. `n` says
    whether the rule is being compared at all - a rule that fires on three
    samples is borrowing everyone else's mark, the trap `replay` already hit -
    and `collapsed` is the cost the headline hides, because a filter that
    selects for movement selects for movement in both directions.
    """
    name: str
    n: int
    kept: float               # % of the sample the rule accepted
    median_peak: float
    median_end: float
    reached_50: float
    reached_100: float
    collapsed: float          # % that ended 50% or more below the entry
    lift: float               # median_peak minus the unfiltered median

    @property
    def thin(self) -> bool:
        """Too few to compare. Reported, never silently dropped."""
        return self.n < 30


def samples(conn: sqlite3.Connection, since: int = 0,
            until: int = 0) -> list[Guarded]:
    """Every observation that has a usable 30-minute path after it.

    Both the tokens we bought and the ones we only watched - that is the
    entire reason `watch.py` exists. A refused token with a recorded path is
    worth exactly as much here as a bought one, and is the only way a rule can
    be scored over the region the current floor rejects.
    """
    where = ["seen_at >= ?"]
    args: list[Any] = [since]
    if until:
        where.append("seen_at < ?")
        args.append(until)
    rows = store.rows(
        conn, f"SELECT * FROM observations WHERE {' AND '.join(where)} "
              f"ORDER BY seen_at", tuple(args))

    by_token: dict[str, list[dict]] = {}
    for tick in store.rows(conn, "SELECT token, at, price, liquidity, block_id "
                                 "FROM ticks ORDER BY token, at"):
        by_token.setdefault(tick["token"], []).append(tick)

    out: list[Guarded] = []
    for observation in rows:
        start_at = observation["seen_at"]
        path = [t for t in by_token.get(observation["token"], [])
                if start_at <= t["at"] <= start_at + LABEL_SEC]
        path = replay.despike(path)
        if len(path) < MIN_TICKS:
            continue
        prices = [t["price"] for t in path]
        start = prices[0]
        if start <= 0:
            continue
        sample = Guarded({k: observation[k] for k in observation.keys()
                          if k in ALLOWED})
        # The label is attached with dict.__setitem__, so it lives on the row
        # but cannot be read back through __getitem__ or .get.
        dict.__setitem__(sample, "peak", 100 * (max(prices) / start - 1))
        dict.__setitem__(sample, "end", 100 * (prices[-1] / start - 1))
        dict.__setitem__(sample, "trough", 100 * (min(prices) / start - 1))
        dict.__setitem__(sample, "_at", start_at)
        out.append(sample)
    return out


def label(sample: dict, key: str = "peak") -> float:
    """Read the label. The only sanctioned way past the guard."""
    return float(dict.get(sample, key, 0.0) or 0.0)


def check_rule(rule: Rule, sample: dict | None = None) -> None:
    """Run a rule once against a guarded row and let `Leakage` escape.

    Cheap, and it turns a silently useless filter into an error at the moment
    the rule is written rather than after a day of collecting results from it.
    """
    rule(Guarded({k: 1.0 for k in ALLOWED}) if sample is None else sample)


def score(name: str, rule: Rule, rows: Sequence[dict]) -> Score:
    """Score one rule over one set of samples."""
    check_rule(rule, rows[0] if rows else None)
    kept = [r for r in rows if rule(r)]
    if not kept or not rows:
        return Score(name, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    peaks = [label(r) for r in kept]
    ends = [label(r, "end") for r in kept]
    base = statistics.median([label(r) for r in rows])
    n = len(kept)
    median_peak = statistics.median(peaks)
    return Score(
        name=name, n=n, kept=100 * n / len(rows),
        median_peak=median_peak,
        median_end=statistics.median(ends),
        reached_50=100 * sum(1 for p in peaks if p >= 50) / n,
        reached_100=100 * sum(1 for p in peaks if p >= 100) / n,
        collapsed=100 * sum(1 for e in ends if e <= -50) / n,
        lift=median_peak - base,
    )


def without_largest(name: str, rule: Rule, rows: Sequence[dict]) -> Score:
    """The same score with the token contributing most rows removed.

    [[Never rank on a number one entry can carry]]. One token appearing twenty
    times can be an entire result while looking like a row among sixty, and
    this project has already shipped that number twice.
    """
    kept = [r for r in rows if rule(r)]
    if not kept:
        return score(name, rule, rows)
    counts: dict[str, int] = {}
    for r in kept:
        token = str(dict.get(r, "token", ""))
        counts[token] = counts.get(token, 0) + 1
    biggest = max(counts, key=lambda k: counts[k])
    return score(f"{name} (minus {biggest[:8]})", rule,
                 [r for r in rows if str(dict.get(r, "token", "")) != biggest])


def walk_forward(rows: Sequence[dict], rules: dict[str, Rule],
                 slices: int = 2) -> list[dict]:
    """Cut by the clock, score each rule on the slice after the one it was
    chosen from, and rank on the worst out-of-sample lift.

    **Never cut at random.** A random split puts the same token, often the same
    minute of the same token, on both sides - and a rule validated against its
    own training data is a rule validated against nothing. The clock is the
    only split that reproduces the thing actually faced, which is a rule
    written yesterday meeting today.

    Ranked on the **worst** fold rather than the average, because a rule that
    works in one regime and fails in another is not a rule, and an average
    hides exactly that.
    """
    ordered = sorted(rows, key=lambda r: dict.get(r, "_at", 0))
    if slices < 2 or len(ordered) < slices * MIN_TICKS:
        return []
    size = len(ordered) // slices
    cuts = [ordered[i * size:(i + 1) * size] for i in range(slices - 1)]
    cuts.append(ordered[(slices - 1) * size:])

    out: list[dict] = []
    for name, rule in rules.items():
        folds = [{"fold": i + 1,
                  "train": score(name, rule, cuts[i]),
                  "valid": score(name, rule, cuts[i + 1])}
                 for i in range(len(cuts) - 1)]
        out.append({"name": name, "folds": folds,
                    "worst_lift": min((f["valid"].lift for f in folds),
                                      default=0.0)})
    out.sort(key=lambda r: -r["worst_lift"])
    return out


def bootstrap(rows: Sequence[dict], rule: Rule, rounds: int = 2000,
              seed: int = 7) -> tuple[float, float, float]:
    """A 95% interval on the lift, and how often it is positive.

    With 143 samples a median peak of 42% has an error bar wide enough to
    contain a rule that does nothing. A rule whose interval touches zero is
    not ranked - it is a rule that cannot yet be told apart from chance, which
    is a different statement from a rule that failed.
    """
    kept = [label(r) for r in rows if rule(r)]
    base = [label(r) for r in rows]
    if len(kept) < 5 or len(base) < 5:
        return (0.0, 0.0, 0.0)
    rng = random.Random(seed)
    lifts = []
    for _ in range(rounds):
        a = [rng.choice(kept) for _ in kept]
        b = [rng.choice(base) for _ in base]
        lifts.append(statistics.median(a) - statistics.median(b))
    lifts.sort()
    lo = lifts[int(0.025 * len(lifts))]
    hi = lifts[int(0.975 * len(lifts)) - 1]
    positive = 100 * sum(1 for x in lifts if x > 0) / len(lifts)
    return (lo, hi, positive)


# --- the rules ----------------------------------------------------------
#
# Written down so they can be argued with. Each one is a hypothesis, and the
# help text in `settings.py` says the same thing about the live floor.

def _n(value: Any, default: float = 0.0) -> float:
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def band(field: str, low: float, high: float) -> Rule:
    """Inside a band. `high` of 0 means no ceiling, as everywhere else."""
    def rule(o: dict) -> bool:
        value = _n(o.get(field), -1.0)
        return value >= low and (high <= 0 or value <= high)
    return rule


def below(field: str, limit: float) -> Rule:
    def rule(o: dict) -> bool:
        return _n(o.get(field)) < limit
    return rule


def all_of(*rules: Rule) -> Rule:
    def rule(o: dict) -> bool:
        return all(r(o) for r in rules)
    return rule


#: The stack measured on 2026-09-21, and the pieces it is made of, so the
#: contribution of each can be read rather than assumed.
RULES: dict[str, Rule] = {
    "liquidity $8k-$60k": band("liquidity", 8_000, 60_000),
    "age <= 120 min": band("age_min", 0, 120),
    "swaps >= 50/min": band("swaps_rate", 50, 0),
    "buy share 0.55-0.80": band("buy_share", 0.55, 0.80),
    "rug ratio < 0.8": below("rug_ratio", 0.8),
    "the stack": all_of(
        band("liquidity", 8_000, 60_000),
        band("age_min", 0, 120),
        band("swaps_rate", 50, 0),
        band("buy_share", 0.55, 0.80),
        below("rug_ratio", 0.8),
    ),
    "the stack, no buy share": all_of(
        band("liquidity", 8_000, 60_000),
        band("age_min", 0, 120),
        band("swaps_rate", 50, 0),
        below("rug_ratio", 0.8),
    ),
}
