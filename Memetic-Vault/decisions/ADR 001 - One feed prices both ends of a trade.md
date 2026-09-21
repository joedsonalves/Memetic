---
tags: [adr, pricing]
date: 2026-09-21
status: accepted
---

# ADR 001 — One feed prices both ends of a trade

## Context

Entries were priced from GMGN's screening payload and exits from Jupiter's
tick feed. The two disagree by more than 1.5x on 14 of 40 tokens, and the
compounding ladder turned those gaps into a fake 559,288 SOL.

## Decision

**The feed that will price the exit prices the entry.** `run_entries` makes
one batched call to that feed for every candidate and **refuses to enter**
when it returns nothing for a token.

The screener's `price` field is a **screening field only**: good enough to
decide whether a token deserves a second look, never good enough to open a
position against.

## Consequences

- an entry costs one extra batched call — 50 mints per request, ~200ms
- a token Jupiter cannot price is never traded, however attractive it looks
- the same principle extends to pool switching inside a single feed, which is
  the same error wearing one name ([[The liquidity field says which pool]])

## Related

[[Two price sources invented 559,000 SOL]], [[One ruler per trade]]
