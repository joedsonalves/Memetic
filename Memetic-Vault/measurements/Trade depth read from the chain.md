---
tags: [measurement, depth, chain]
date: 2026-09-21
---

# Trade depth read from the chain

## Why the chain and not the screener

The screener reports `swaps` and `volume` as **running totals**, so a rate has
to be reconstructed between two looks — which measures our polling as much as
the market. The chain needs no reconstruction: every swap is a signature on
the **pool** account with a block time on it.

A mint has no swaps on it. The swaps are on the pool, which is why
`pair_address()` exists and why it is cached.

## Costs, measured

| call | result |
|---|---|
| DexScreener → pair address | 0.21s, cached forever after |
| `getSignaturesForAddress(pair, limit=100)` | **0.52s**, covers ~222s on a busy token |
| 30 × `getTransaction` batched in one POST | 0.85s — but **429s**, only 5–9 return |
| 12 × `getTransaction` batched | usable |

The public node throttles batched `getTransaction`. The batch is 12 and
partial reads are expected.

## Filter performance

696 entries, scored by the peak the token reached in the 30 minutes after
entry:

| filter | entries | median peak | reached +50% |
|---|---|---|---|
| none | 696 | +21.2% | 25% |
| **10 trades / 10s** | 302 | **+34.4%** | 36% |
| that, and $50 average | 147 | **+42.1%** | **41%** |
| 30 trades / 10s | 83 | +30.7% | 25% |
| $100 average | 116 | +11.8% | 13% |
| $300 average | 26 | +4.7% | **0%** |

**More is not better.** 30 trades / 10s is worse than 10 — it selects tokens
already past their move. And a high average trade size is a *negative*
signal: few large trades is a token being **moved** rather than traded.

## Scale, for setting thresholds

| percentile | average trade size |
|---|---|
| 10th | $3.28 |
| 25th | $20.00 |
| **50th** | **$43.84** |
| 75th | $76.44 |
| 90th | $157.40 |
| 99th | $959.74 |

Only **0.1%** of observations average $3,000 or more. A $3,000 floor would
refuse essentially every token — this is kept as a test because the number
sounded reasonable when it was proposed.

13.2% of observations show ≥30 trades in 10 seconds.

## Current gates

| setting | default |
|---|---|
| `MIN_TRADES_IN_WINDOW` | 10 |
| `DEPTH_WINDOW_SEC` | 10 |
| `MIN_MEDIAN_TRADE_USD` | 20 |
| `MAX_TINY_SHARE_PCT` | 60 (share under $5) |
| `MAX_AVG_TRADE_USD` | 0 (off) |
| `DEPTH_REQUIRED` | off |

See [[Ten trades of fifty cents is not ten trades]] for why the median and the
dust share exist.
