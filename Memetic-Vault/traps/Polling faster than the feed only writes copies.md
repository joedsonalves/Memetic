---
tags: [trap, measurement, storage]
date: 2026-09-21
---

# Polling faster than the feed only writes copies

## What happened

A statistic said **79% of ticks are frozen** — the price unchanged from the
one before. That was read as "these tokens barely trade", which would have
made every trailing stop meaningless.

## The cause

It was describing our polling loop, not the market. Measured over one hour on
the busiest token:

| | |
|---|---|
| consecutive ticks carrying the **same `blockId`** | **1,090 of 1,580** |
| block advanced **and** price moved | **489 of 490** |

We polled every 3s against a feed that advances roughly every 9s and recorded
the same answer three times. When the block *did* advance, the price had
almost always moved. So an unchanged price nearly never meant a quiet market.

## What it corrupted

- "79% frozen" — a fact about us
- a one-block bad quote looked like a level that held for three
- moving averages would have been weighted by polling speed rather than time
- `median_ticks` in the replay meant nothing

## The fix

`prices.save` drops a tick whose block the token has already been written at.
The price is unchanged by definition, so nothing is lost but the duplicates.

**The test is `<=`, not `!=`.** The feed answers out of order:

```
1789979304  block=449001403
1789979306  block=449001408
1789979308  block=449001403   <- older, two seconds later
```

Comparing only against the row before let the stale read back in. Blocks only
move forward, so a block id no higher than the last recorded is a staler view
of a moment already written down.

## Ticks with no block id

DexScreener carries none. Those always write — there is no block to compare
and their cadence is our own.
