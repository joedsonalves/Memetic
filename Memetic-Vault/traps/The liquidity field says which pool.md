---
tags: [trap, pricing, measurement]
date: 2026-09-21
---

# The liquidity field says which pool

## What happened

Chasing the SCAM spike properly — after Joedson pushed back on my first
explanation — the real cause was in a column already stored on every tick.

```
price 7.14e-05   liquidity $12,705    <- the normal pool
price 8.57e-04   liquidity $146,497   <- a DIFFERENT pool
price 7.22e-05   liquidity $12,550    <- back
```

The aggregator prices through a different pool and reports **that pool's
liquidity** alongside. Both numbers jump together because they come from the
same route in the same call.

## How common

Across the 200 busiest tokens in the database: **43% of price jumps of 3x or
more arrive with a liquidity jump of 3x or more.**

## Why it matters

This is [[Two price sources invented 559,000 SOL]] one level down. It is the
same mistake — two rulers — except both rulers are called "Jupiter" and the
switch happens inside a single feed.

## The fix

`replay.switched_pool(before, tick)` returns true when the price jumped ≥3x
**and** the liquidity jumped ≥3x. Such a reading is dropped with no retrace
test at all: the liquidity already said the number is on another ruler.

`replay.signature()` reports `"pool"` as its own verdict, separate from
`"spiked"`, so the dashboard can name what happened.

## The lesson

The tell was already in the table. Before inventing a heuristic from the shape
of the data, check whether the feed already told you the answer in a field you
were not reading.
