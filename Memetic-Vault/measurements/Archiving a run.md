---
tags: [operations, archive, data]
date: 2026-09-21
---

# Archiving a run

## Run 1 — closed 2026-09-21 11:25

```
data/archive/memetic-before-the-first-strategy-20260921-112518.db

  80,358 observations      1,650 entries
 256,065 ticks               214 ladders
  71,818 refusals          integrity: ok

settings it ran under:
  MIN_LIQUIDITY_USD 6000   MIN_MARKET_CAP_USD 30000   MIN_AGE_MIN 5
  MAX_AGE_HOURS 5          MAX_WINS_PER_TOKEN 7       PRICE_SEC 2
  MAX_ENTRIES_PER_TOKEN 0
```

Every measurement in this vault dated 2026-09-21 was made against this file.
It opens on its own, and `train.py` and `replay.py` take a path.

The trade book inside it is **not** the one the early notes describe: that one
was deleted on the same day after [[Two price sources invented 559,000 SOL]],
and the research data was preserved. So the entry counts here are larger than
the numbers quoted in [[Where the money actually is]], which were taken
earlier in the day.

## Run 2 — closed 2026-09-21 17:42

```
data/archive/memetic-run2-clean-collection-20260921-174213.db

  39,028 observations      4,492 entries       780 watches
  82,224 ticks               777 ladders       integrity: ok
  32,261 refusals

  of those ticks, 47,278 are `source='watch'` - tokens the floor REFUSED,
  priced for thirty minutes and never traded. 57% of the price history in
  this run is from the region the old training set could not see.
```

Joedson called this one clean, and for price data it is: no two-feed
contamination, one ruler throughout. **It is not clean for judging the
floor.** Two settings changes land inside it — the gates that were never
firing (PR #32) and `MAX_QUIET_MIN` 30 → 1 (PR #34) — so a measurement of the
*filter* over this run averages three configurations. A measurement of price
paths, which is what [[What the moving averages actually say]] and
[[One ticker, seventeen contracts]] both are, is unaffected: a tick is a tick.

## How

```
python -m metic.archive --label before-the-first-strategy
python -m metic.archive --list
```

It copies, verifies, then clears — see [[ADR 005 - A run ends when the floor
changes]] for why that order is not negotiable and what survives.

## What to check afterwards, every time

1. the archive's `integrity_check` says `ok` and the row counts match
2. the live `settings` table is **empty**, or the new floor is not the floor
3. `screen.floor_from(settings.load(conn))` prints what you think it does

The third is the one worth actually running. The floor that governs money is
assembled from settings at runtime, and reading the defaults in the source is
not the same as reading what the process will use.

## Related

- [[ADR 005 - A run ends when the floor changes]]
- [[The entry filter, stacked and validated]] — why run 1 ended
