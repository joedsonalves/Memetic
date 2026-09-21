---
tags: [adr, data, archive]
date: 2026-09-21
status: accepted
---

# ADR 005 — A run ends when the floor changes

## Context

A strategy changed halfway through a database is a database that cannot answer
anything. Every measurement over it averages two different bots — and the
averaging is **invisible**, because what changed is the settings and the
settings are not on the rows. Nothing in a query says "this half came from a
$20k floor and this half from $8k".

The first strategy chosen from data ([[The entry filter, stacked and
validated]]) changed the floor materially: liquidity, age, market cap, a new
activity gate, a new buy-share ceiling and two new exit rules.

## Decision

**When the floor changes materially, the run ends.** `python -m metic.archive`
copies the whole database somewhere safe and empties the live one.

Three things in that order, and only that order:

1. **Copy with sqlite's backup API**, not a file copy. The database runs in WAL
   with a live writer; copying the `.db` alone captures a file whose most
   recent writes are in a `-wal` that did not come with it.
2. **Verify**: reopen, integrity-check, and count against the source. A copy
   that is short raises.
3. **Then clear.** A reset after a failed archive is the one irreversible
   thing here.

## What is kept and what is cleared

| | |
|---|---|
| **archived** | everything — observations, ticks, refusals, entries, ladders, and the settings the run ran under |
| **kept live** | `pairs`, a pool-address cache; rebuilding it costs an API call per token to learn something already known |
| **cleared** | every run table, the id sequences, and **the stored settings overrides** |

The overrides are the half that matters. They are the *previous* strategy's,
and a stored `MIN_LIQUIDITY_USD` of 6,000 silently vetoes a new default of
8,000 — the new floor never runs while every log line says it did. This
database really did hold that value, and a `MAX_AGE_HOURS` of 5 over a new
default of 2.

`--keep-settings` exists for anyone who disagrees, and its help text says what
it costs.

## Consequences

- **Nothing is deleted.** The archive opens on its own, and `train.py` and
  `replay.py` take a path, so every measurement in this vault stays
  reproducible against the run that produced it.
- A measurement that wants more data has to say **which run** it means. That
  is the cost, and it is cheaper than the alternative, which is a number that
  is quietly the average of two strategies.
- Ids restart, or a fresh run opens at entry #1,650 and every id written down
  here becomes ambiguous between two runs.

## Related

[[Archiving a run]], [[The entry filter, stacked and validated]]
