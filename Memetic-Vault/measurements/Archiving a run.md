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
