---
tags: [trap, pricing, replay]
date: 2026-09-21
---

# A nine-second quote was 566,639x

## What happened

With entry and exit finally on one feed, the **exit-rule replay** table
reported `take +10% / stop -5%` at **566,639x** beside a 48% win rate.

## The cause

Three entries in one token, ticker SCAM. It printed:

```
3.486e-05   (flat for two minutes)
5.498e-04   <- 15.8x, for about nine seconds
3.534e-05   (back where it started)
```

Replayed, those three entries booked **+1569%, +1516% and +1477%**, and they
were the entire figure. Remove them and the same table read 8.8x, with every
trailing rule at 1.6x.

## What I got wrong about it first

I told Joedson it was a quote with no bid behind it. **That was one entry's
window.** Looking at the whole token, it sits at elevated levels for nine
minutes at a stretch across fourteen distinct blocks. See
[[The liquidity field says which pool]] for what is really going on.

## The fix

`replay.despike` removes an excursion **only when it fully retraces within
`SPIKE_MAX_SEC` (60s)**. The test is duration, not size:

- a memecoin really can do 15x — that is the entire reason for trading them
- a real 15x does not return to its starting price nine seconds later
- a rug stays down, a runner stays up, and neither is touched however violent

An excursion still running at the end of a path is **kept**: there is nothing
after it to contradict it. Unprovable, not innocent.

## The second bug inside the first

`despike` compared each tick against the **raw previous one** instead of the
last one still standing. A pool switch lasting two readings had its first
dropped and its second kept — because the second agreed with the first — and
that surviving reading was a **+1542%** entry. It now tracks the last
surviving tick as its base.

## Related

- [[Never rank on a number one entry can carry]]
- [[A compounded product of parallel entries]]
