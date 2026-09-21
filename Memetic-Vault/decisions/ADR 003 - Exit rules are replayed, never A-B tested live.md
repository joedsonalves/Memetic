---
tags: [adr, exits, replay]
date: 2026-09-21
status: accepted
---

# ADR 003 — Exit rules are replayed, never A/B tested live

## Context

The temptation, when a 5% trail looks bad, is to change it to 10% and watch.
That takes a day, tests one alternative, and **throws away the comparison** —
the market the new rule trades is not the market the old one traded.

## Decision

Every tick is kept, so every exit rule is scored against **the same real price
paths at the same time**, trading nothing.

Two rules make the answers trustworthy:

1. **Replay at the cadence the bot really had.** The gap between polls is part
   of the result, not an inconvenience to smooth over.
2. **An entry with too few ticks is skipped, not estimated.** A path made of
   three prices does not prove anything about an exit rule.

## What replay cannot tell you

Whether the fill would have been *available*. The replay sells at a recorded
price, and in the case that mattered most — a token that fell 99% between two
ticks — there was no bid at any of them. **No rule escapes a rug.**

## Reporting requirements that came out of use

- report the total **without its largest single contributor** beside the total
- keep the **settled** average (over entries the rule actually closed) apart
  from the marked-to-market one, and rank on the settled one
- never report a compounded product of parallel entries

## Related

[[A compounded product of parallel entries]], [[Never rank on a number one entry can carry]]
