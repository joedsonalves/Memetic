---
tags: [trap, statistics, method, moving-averages]
date: 2026-09-21
---

# The impressive number was how I counted

## What happened

Asked for a moving-average entry strategy, I built the backtest carefully.
18,237 decision points over 379 tokens. Every feature read from ticks
**before** the moment; every label from ticks after it. No leakage — the rule
from [[Features must be computable at the moment of entry]] was obeyed exactly.

The best combination — fast mean (60s) 1.03–1.10× the slow mean (300s), slope
1–5 %/min, volatility under 12%, price not extended past 1.05× the fast mean —
produced this:

| | |
|---|---|
| median 30-min peak | **10.1% → 27.5%** |
| median end | −3.7% → **+5.5%** |
| collapse rate | 17% → **17%**, unchanged |
| walk-forward by the clock | **+18.9pp**, 95% CI [+16.1, +22.5] |

The first filter in this project to raise the upside without raising the
downside. I had the settings written before I checked it properly.

## It was not real

**The decision points overlap.** Sampling every third tick with a 30-minute
forward window means one token contributes a hundred nearly identical rows.
The rule fired on 1,721 points across **191 tokens**, and the top five tokens
carried 423 of them.

Weighted so that each token contributes one number — the median of its own
qualifying points:

```
                     points weighted     tokens weighted
the same rule            +17.4pp              -0.3pp
token-disjoint split   train +3.5    ->    valid -2.3
```

Removing the five largest contributors took the median end from +5.5% to
−5.1%. The eighteen points of lift were the shape of my sampling, not the
shape of the market.

## Why the clock split did not catch it

Because the same token appears on both sides of a split by time. A token being
priced for an hour straddles any cut inside that hour, and its hundred
correlated rows are then "training" and "validation" of each other.

**A time split is not enough when the unit of observation repeats.** The split
has to be by the thing that repeats — here, by token.

## The third time

| | |
|---|---|
| [[A compounded product of parallel entries]] | multiplied 250 parallel trades → 2,637x |
| [[Comparing winners to losers is the wrong direction]] | conditioned on the outcome → momentum looked decisive |
| this one | counted one token a hundred times → +18pp out of a flat market |

Three for three, the impressive number was an artefact of how I counted rather
than anything the market did. The pattern is always the same: **an aggregate
built from units that are not independent.**

## The check that should run every time

1. How many **tokens**, not rows?
2. What does the largest contributor carry?
3. Does it survive with **one number per token**?
4. Is the split by the unit that repeats?

`train.without_largest` does (2) already. The others were on me, and (3) is
the one that killed this.

## What survived

See [[What the moving averages actually say]]. Nothing about when to enter.
Something small, and consistent, about when to stay out.
