---
tags: [measurement, exits]
date: 2026-09-21
sample: 290 closed entries with a clean post-exit path
---

# The trail leaves money on the table

## The question

Joedson asked why, out of hundreds of sampled tokens, **nothing ever passed
200%** while two open positions sat above it. He was pointing at the
distribution, not at profit, and he was right that it looked impossible.

## The answer

Things passed 200% constantly. We were stopped out of all of them.

Of 290 closed entries whose price path **after our exit** is clean:

| after our stop fired | entries |
|---|---|
| the token then passed +50% | **49** |
| the token then passed +100% | **15** |
| the token then passed +200% | **7** |

**Median left on the table: +14.8%.**

Blueberry alone appears eight times — we were stopped between −11% and +25%,
and it went to **+628%**. POPEYE and dCAT repeat the same shape.

So the closed book tops out at +113% not because runners are rare, but
because **a 5% trail cannot survive an ordinary pullback inside a big move**.
The open positions above 200% are simply the ones that have not pulled back
yet.

## What the trail actually delivers

| | |
|---|---|
| gap between stop level and fill, median | **−1.37%** |
| gap, mean | −4.82% |
| worst gap | −96.4% |
| exits filling more than 5% below the stop | **21%** |
| median loss (the trail promises ~−5%) | **−6.28%** |
| losses worse than −10% | 18% of losses |

The trail is a 5% rule delivering −6.3%, because the price gaps between
readings.

## Why the trail percentage barely matters

Trails at 5%, 10% and 15% differed on **zero of 92 entries** in one earlier
measurement. Whatever drop breaches 5% breaches 15% in the same block and
fills at the same price. **At this feed resolution the trail percentage is
largely decorative** — the exit price is wherever the gap lands, not where
the stop was placed.

## Rules currently in the replay

`trail 5/10/15/25/40%`, `take +10%/stop −5%`, `take +20%/stop −10%`,
`trail 5% armed at +10%`, `hold 5min then trail 10%`, `hold 15min then
trail 15%`.

The two "hold then trail" rules exist specifically to test whether leaving a
young position alone beats protecting it early.
