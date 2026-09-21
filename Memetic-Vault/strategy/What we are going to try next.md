---
tags: [strategy, roadmap]
date: 2026-09-21
status: agreed direction, not yet built
---

# What we are going to try next

Ordered by expected value, which is not the order they are easiest in.

## 1. Re-aim the floor at the measured profile — and keep the control group

Change `MIN_LIQUIDITY_USD`, `MIN_AGE_MIN`, `MIN_MARKET_CAP_USD` toward:

| setting | now | proposed | why |
|---|---|---|---|
| `MIN_LIQUIDITY_USD` | 20,000 | 10,000 | $10k–$25k is the best band; $60k+ is dead |
| `MAX_LIQUIDITY_USD` | — (none) | 60,000 | **new**: the ceiling is the useful half |
| `MIN_AGE_MIN` | 15 | 0 | 0–10 min is the best bucket by a wide margin |
| `MAX_AGE_HOURS` | — | 2 | 120+ min reaches +50% only 8% of the time |
| `MIN_MARKET_CAP_USD` | 50,000 | 30,000 | $30k–$80k is the band |

**Critical:** the control group must keep running through this, or the new
floor will be just as unjudgeable as the old one.

Risk to state plainly: younger tokens are where rugs live. The safety floors
(honeypot, wash trading, rug ratio) do **not** relax, and abandoning on a
liquidity collapse becomes more important, not less.

## 2. Fix the exit, because it costs more than the entry

Candidates already in the replay and waiting for enough settled entries:

- `hold 5min, then trail 10%` — leave a young position alone before protecting
- `hold 15min, then trail 15%`
- `trail 5% armed at +10%` — currently the best settled performer at +9.36%
- `take +20% / stop -10%` — best settled at +18.72%, but it caps the runner

The honest state: **the comparison is not settled.** Wide trails have closed
3–20 entries of 250, and a wide trail only closes the collapses, so its
realised number is selected against it. This needs entries to close under each
rule before it can be ranked.

What the data already says: something that does not touch a position for the
first few minutes is worth testing, because 49 tokens passed +50% *after* we
left.

## 3. Sell in pieces instead of all at once

Not yet implemented and not yet measured. The 7 tokens that passed +200% after
our exit would each have paid for many stopped-out losers if even a third of
the position had stayed on. A partial exit at a target with a trail on the
remainder is the obvious shape.

## 4. Mimetic mode — copy day-traders found on the chain

From the PRD, still unbuilt. The control group's verdict is that our token
selection is worth no more than chance. A wallet that already wins skips that
problem entirely. MemeSol's `chain.py` has the machinery
(`getSignaturesForAddress`, `getTransaction`, `preTokenBalances` →
exact sell fractions).

## 5. Better RPC

The public node 429s on batched `getTransaction`, so trade sizes are read from
5–12 of every 30 swaps. A paid endpoint (Helius, QuickNode) would make the
depth check complete rather than partial. Not urgent while the count gate does
the heavy lifting.

## 6. Live trading

Still off. `LIVE_TRADING` stays off until the exit rule is settled and the
floor change has been judged against its control group. There is no case for
spending real money on a −3.91% strategy.
