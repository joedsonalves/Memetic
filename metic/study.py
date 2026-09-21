"""Running the measurements again, against any archive.

There is no treated database, and there is deliberately not going to be one.

The obvious thing to build, after a day of analysis, is a second file with the
cleaned and labelled data in it. It is the wrong shape for this project.
A treated database is a second ruler: the moment it exists, a measurement can
be made against it that cannot be reproduced against the run it came from, and
[[One ruler per trade]] is the rule that has already cost the most here.

So the archive holds exactly what the bot saw, and the treatment lives in
code that is applied when it is read:

| step | where it lives |
|---|---|
| dropping retraced spikes and pool switches | `replay.despike` |
| labelling a moment by its next 30 minutes | `train.samples` |
| refusing a feature that reads the future | `train.Guarded` |
| scoring a rule out of sample | `train.walk_forward` |
| counting each token once | **here** |

That last one is the reason this module exists rather than living in a
scratchpad. Weighting by token is what turned a +18pp moving-average result
into -0.3pp, and a measurement that convincing needs to be re-runnable by
somebody who doubts it.

    python -m metic.study --db data/archive/memetic-run2-....db --what tickers
    python -m metic.study --db data/archive/memetic-run2-....db --what shape
    python -m metic.study --db data/archive/memetic-run2-....db --what entry
    python -m metic.study --what all            # the live database

Every number this prints is reproducible from the archive alone.
"""

from __future__ import annotations

import argparse
import collections
import random
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from . import config, replay, signals, store, train

#: The windows the moving-average study uses. Fixed here rather than passed in,
#: because a study whose windows move between runs produces numbers that cannot
#: be compared with the ones already written in the vault.
FAST_SEC, SLOW_SEC = 60, 300

#: A decision needs this much history behind it before it means anything.
WARMUP_SEC = 300

#: Every Nth tick becomes a decision point. The points overlap regardless -
#: that is the whole reason `by_token` exists.
STEP = 3


def med(values: Sequence[float]) -> float:
    return statistics.median(values) if values else float("nan")


def by_token(rows: Iterable[dict], key: str = "peak") -> list[float]:
    """One number per token: the median of that token's own rows.

    **This is the correction that matters most in this module.** Decision
    points inside one token overlap heavily - a token priced for an hour
    contributes a hundred nearly identical rows with a thirty-minute forward
    window on each. Counted per row, one token with 117 qualifying moments
    outvotes fifty tokens with two.

    Measured per row, the best moving-average rule lifted the median peak by
    +17.4pp. Measured per token it lifted it by -0.3pp and failed a
    token-disjoint split. Nothing else changed.
    """
    grouped: dict[str, list[float]] = collections.defaultdict(list)
    for row in rows:
        grouped[str(row.get("token", ""))].append(float(row.get(key, 0.0)))
    return [med(v) for v in grouped.values()]


def summarise(rows: Sequence[dict], base: float | None = None) -> dict:
    """The shape of a set of rows, always counted per token."""
    if not rows:
        return {}
    peaks, ends = by_token(rows, "peak"), by_token(rows, "end")
    return {
        "tokens": len(peaks), "rows": len(rows),
        "peak": med(peaks), "end": med(ends),
        "hit50": 100 * sum(1 for p in peaks if p >= 50) / len(peaks),
        "collapse": 100 * sum(1 for e in ends if e <= -50) / len(ends),
        "ruin": 100 * sum(1 for e in ends if e <= -80) / len(ends),
        "lift": med(peaks) - base if base is not None else 0.0,
    }


def disjoint_split(rows: Sequence[dict], rule: Callable[[dict], bool],
                   rounds: int = 40, seed: int = 5) -> dict:
    """Score a rule on tokens it was never fitted on, many times over.

    **Split by token, not by the clock.** A token priced for an hour straddles
    any cut inside that hour, so a time split puts its hundred correlated rows
    on both sides and the rule is validated against its own training data.
    That is precisely how the moving-average result survived a walk-forward
    that looked clean.

    Reported as the distribution over many splits rather than one number,
    because a single split is one draw and this is the step where a wrong
    answer is most expensive.
    """
    tokens = sorted({str(r.get("token", "")) for r in rows})
    if len(tokens) < 8:
        return {}
    rng = random.Random(seed)
    lifts, ends = [], []
    for _ in range(rounds):
        rng.shuffle(tokens)
        held = set(tokens[len(tokens) // 2:])
        out = [r for r in rows if str(r.get("token", "")) in held]
        kept = [r for r in out if rule(r)]
        if len(kept) < 5:
            continue
        lifts.append(med(by_token(kept, "peak")) - med(by_token(out, "peak")))
        ends.append(med(by_token(kept, "end")) - med(by_token(out, "end")))
    if not lifts:
        return {}
    lifts.sort()
    return {"splits": len(lifts), "lift": med(lifts),
            "worst": lifts[0], "best": lifts[-1],
            "positive": 100 * sum(1 for x in lifts if x > 0) / len(lifts),
            "end_gain": med(ends)}


# --- the three studies ---------------------------------------------------

def tickers(conn: sqlite3.Connection, out) -> None:
    """One ticker worn by several contracts: a farm cloning what is trending."""
    seen: dict[tuple, int] = {}
    for row in store.rows(conn, "SELECT symbol, token, MIN(seen_at) fs FROM "
                                "observations WHERE symbol <> '' "
                                "GROUP BY symbol, token"):
        seen[(row["symbol"], row["token"])] = row["fs"]
    by_symbol: dict[str, list] = collections.defaultdict(list)
    for (symbol, token), first in seen.items():
        by_symbol[symbol].append((first, token))

    repeated = {s: v for s, v in by_symbol.items() if len(v) > 1}
    print(f"distinct tickers: {len(by_symbol):,}", file=out)
    print(f"tickers on more than one contract: {len(repeated):,} "
          f"across {sum(len(v) for v in repeated.values()):,} contracts", file=out)

    def burst(times: list) -> int:
        """The most contracts sharing a ticker inside any 30-minute window."""
        stamps = sorted(t for t, _ in times)
        return max((sum(1 for t in stamps if a <= t <= a + 1800)
                    for a in stamps), default=0)

    swarms = sorted(((burst(v), len(v), s) for s, v in repeated.items()
                     if burst(v) >= 3), reverse=True)
    print(f"tickers with 3+ contracts inside one 30-minute window: "
          f"{len(swarms)}", file=out)
    print(f"\n{'ticker':<18}{'contracts':>11}{'in 30 min':>11}"
          f"{'first liq $':>13}{'swarm median liq $':>21}", file=out)
    for _, total, symbol in swarms[:15]:
        rows = sorted(by_symbol[symbol])
        liq = {}
        for _, token in rows:
            got = store.row(conn, "SELECT AVG(liquidity) l FROM observations "
                                  "WHERE token = ?", (token,))
            liq[token] = (got or {}).get("l") or 0.0
        first_liq = liq[rows[0][1]]
        rest = [liq[t] for _, t in rows[1:]]
        print(f"{symbol[:17]:<18}{total:>11}{burst(by_symbol[symbol]):>11}"
              f"{first_liq:>13,.0f}{med(rest):>21,.0f}", file=out)
    deeper = sum(1 for _, _, symbol in swarms
                 if _first_is_deeper(conn, by_symbol[symbol]))
    print(f"\nIn {deeper} of {len(swarms)} swarms the first contract is deeper "
          f"than the median copy.", file=out)
    print("That is the shape of the two large ones - MCAT $48,951 against "
          "$6,721,\nSI $145,530 against $9,138 - and it is NOT universal: "
          "several swarms are\ndeeper than what they copied. The floor refuses "
          "the COPY rather than the\nname on the order of arrival alone, which "
          "does not depend on this holding.", file=out)


def _first_is_deeper(conn: sqlite3.Connection, rows: list) -> bool:
    """Is the first contract deeper than the median of the ones after it?

    Counted and printed rather than asserted, because the table above it
    contradicts the claim often enough to matter: INURANUS, FOMO and
    COPPERINU all have swarms deeper than the contract they copied.
    """
    ordered = sorted(rows)
    if len(ordered) < 2:
        return False

    def liquidity(token: str) -> float:
        got = store.row(conn, "SELECT AVG(liquidity) l FROM observations "
                              "WHERE token = ?", (token,))
        return (got or {}).get("l") or 0.0

    return liquidity(ordered[0][1]) > med([liquidity(t) for _, t in ordered[1:]])


def shape(conn: sqlite3.Connection, out) -> None:
    """What a token's own price history says, counted one token at a time."""
    paths: dict[str, list] = collections.defaultdict(list)
    for tick in store.rows(conn, "SELECT token, at, price, liquidity, block_id "
                                 "FROM ticks ORDER BY token, at"):
        paths[tick["token"]].append(tick)

    points: list[dict] = []
    for token, raw in paths.items():
        path = replay.despike(raw)
        if len(path) < 40:
            continue
        for i in range(0, len(path), STEP):
            past, now = path[:i + 1], path[i]
            if now["at"] - path[0]["at"] < WARMUP_SEC or now["price"] <= 0:
                continue
            ahead = [t for t in path[i + 1:]
                     if t["at"] <= now["at"] + train.LABEL_SEC]
            if len(ahead) < 5:
                continue
            fast = signals.mean(past, FAST_SEC)
            slow = signals.mean(past, SLOW_SEC)
            if not fast or not slow:
                continue
            points.append({
                "token": token,
                "ratio": fast / slow,
                "slope": signals.slope_pct_per_min(past, SLOW_SEC) or 0.0,
                "vol": signals.volatility_pct(past, FAST_SEC) or 0.0,
                "peak": 100 * (max(t["price"] for t in ahead) / now["price"] - 1),
                "end": 100 * (ahead[-1]["price"] / now["price"] - 1),
            })

    if not points:
        print("not enough price history in this database", file=out)
        return
    base = med(by_token(points, "peak"))
    print(f"{len(points):,} decision points over "
          f"{len({p['token'] for p in points})} tokens", file=out)
    print("every figure below counts each token once - see by_token()\n", file=out)

    head = (f"{'':<40}{'tokens':>8}{'medPeak':>10}{'medEnd':>10}"
            f"{'+50%':>7}{'-50%':>7}{'lift':>8}")
    print(head, file=out)

    def line(label: str, rule: Callable[[dict], bool]) -> None:
        got = summarise([p for p in points if rule(p)], base)
        if not got:
            return
        print(f"{label:<40}{got['tokens']:>8}{got['peak']:>9.1f}%"
              f"{got['end']:>9.1f}%{got['hit50']:>6.0f}%"
              f"{got['collapse']:>6.0f}%{got['lift']:>+8.1f}", file=out)

    line("everything", lambda p: True)
    for lo, hi in ((0, 0.90), (0.90, 0.97), (0.97, 1.03),
                   (1.03, 1.10), (1.10, 1e9)):
        line(f"  fast/slow {lo:.2f}-{hi:.2f}", lambda p, a=lo, b=hi: a <= p["ratio"] < b)
    line("  BLOW-OFF: ratio>=1.10 and slope>=8", BLOWOFF)
    line("  DEAD: ratio~1 and 1-min range<1%", DEAD)
    line("what is left after both exclusions",
         lambda p: not BLOWOFF(p) and not DEAD(p))

    print("\ntoken-disjoint splits - the rule scored on tokens it never saw",
          file=out)
    got = disjoint_split(points, lambda p: not BLOWOFF(p) and not DEAD(p))
    if got:
        print(f"  over {got['splits']} splits: peak {got['lift']:+.1f}, "
              f"end {got['end_gain']:+.1f}, positive in {got['positive']:.0f}% "
              f"(worst {got['worst']:+.1f}, best {got['best']:+.1f})", file=out)


def BLOWOFF(p: dict) -> bool:
    """A vertical move with nothing under it. Both halves required: a high
    ratio alone is a token that has risen, a steep slope alone is one that is
    moving."""
    return p["ratio"] >= 1.10 and p["slope"] >= 8


def DEAD(p: dict) -> bool:
    return 0.97 <= p["ratio"] < 1.03 and p["vol"] < 1


def entry(conn: sqlite3.Connection, out) -> None:
    """The screener's own fields, scored the way `train.py` scores them."""
    rows = train.samples(conn)
    if len(rows) < 50:
        print("not enough labelled observations in this database", file=out)
        return
    print(f"{len(rows):,} labelled observations\n", file=out)
    print(f"{'rule':<30}{'n':>7}{'kept':>7}{'medPeak':>10}{'medEnd':>9}"
          f"{'-50%':>7}{'lift':>8}", file=out)
    for name, rule in train.RULES.items():
        got = train.score(name, rule, rows)
        flag = "  THIN" if got.thin else ""
        print(f"{name:<30}{got.n:>7}{got.kept:>6.0f}%{got.median_peak:>9.1f}%"
              f"{got.median_end:>8.1f}%{got.collapsed:>6.0f}%"
              f"{got.lift:>+8.1f}{flag}", file=out)

    print("\nwalk-forward by the clock, ranked on the worst fold", file=out)
    for found in train.walk_forward(rows, train.RULES, slices=2):
        fold = found["folds"][0]
        print(f"  {found['name']:<28}train {fold['train'].lift:>+6.1f}  ->  "
              f"valid {fold['valid'].lift:>+6.1f}  (n={fold['valid'].n})", file=out)
    print("\nNote: these are per-observation, which is right here - one "
          "observation is\none look at one token. The moving-average study is "
          "the one that needed\nper-token weighting, because its points "
          "overlap. See by_token().", file=out)


STUDIES = {"tickers": tickers, "shape": shape, "entry": entry}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Re-run a measurement against any database")
    parser.add_argument("--db", default="", help="an archive; omit for the live one")
    parser.add_argument("--what", default="all",
                        choices=[*STUDIES, "all"], help="which study to run")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    path = Path(args.db) if args.db else Path(config.DB_PATH)
    if not path.exists():
        print(f"no database at {path}", file=sys.stderr)
        return 2
    conn = store.connect(path)
    try:
        wanted = list(STUDIES) if args.what == "all" else [args.what]
        for name in wanted:
            print(f"\n{'=' * 78}\n{name.upper()}  -  {path.name}\n{'=' * 78}")
            STUDIES[name](conn, sys.stdout)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
