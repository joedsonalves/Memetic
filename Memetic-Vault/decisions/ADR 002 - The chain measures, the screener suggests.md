---
tags: [adr, depth, chain]
date: 2026-09-21
status: accepted
---

# ADR 002 — The chain measures, the screener suggests

## Context

GMGN's trending call returns up to 100 tokens fully described for one request
— the cheapest thing the bot does. But its activity numbers are running
totals, so any rate derived from them is partly a measure of our own polling.

Meanwhile the chain is free and exact, and the depth question ("can I get in
and out of this quickly, with real money on the other side?") is the one
measurement that actually predicted a token's potential.

## Decision

Three layers, each doing only what it is good at:

| layer | job | cost |
|---|---|---|
| **GMGN trending** | find candidates, re-check liquidity on held tokens | 1 call / cycle, 100 tokens |
| **Jupiter price v3** | price every open position and every entry | 1 call / 50 mints, ~200ms |
| **Solana RPC** | measure trade depth before entering | 2 calls / candidate, cached pool |

The chain check runs **only after the cheap floors have thinned the list**,
because it costs two calls per token and the screener's fields cost none.

## Consequences

- pool addresses are cached in a `pairs` table; a token's main pool does not
  change
- control entries skip the depth check, as they skip every judgement floor
- an unreadable node **decides nothing by itself** — `DEPTH_REQUIRED` decides
- partial reads are normal: the public node 429s on batched `getTransaction`

## Related

[[Trade depth read from the chain]], [[Ten trades of fifty cents is not ten trades]]
