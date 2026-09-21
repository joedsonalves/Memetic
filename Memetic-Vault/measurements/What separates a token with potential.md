---
tags: [measurement, strategy, entry]
date: 2026-09-21
sample: 972 entries with a clean 30-minute price path
---

# What separates a token with potential

## The method, which took two attempts to get right

Scoring by **our own trade result** is useless: every result in the database
was produced by the same 5% trailing stop, which flattens everything into
−0.45% to −4.16% regardless of the token.

Scoring by **what winners looked like** is worse than useless — see
[[Comparing winners to losers is the wrong direction]].

What works: bucket by the feature, and measure **the peak the token reached in
the 30 minutes after entry**, on a despiked path. That is the token's
potential, independent of what we did with it.

## Results

### Age at entry — the strongest single signal

| age | n | median peak | reached +50% |
|---|---|---|---|
| **0–10 min** | 279 | **+36.8%** | **40%** |
| 10–30 min | 243 | +25.4% | 24% |
| 30–120 min | 214 | +21.4% | 20% |
| 120+ min | 236 | +8.2% | 8% |

### Liquidity — and the floor is pointing the wrong way

| liquidity | n | median peak | reached +50% |
|---|---|---|---|
| under $10k | 214 | +14.9% | 22% |
| **$10k–$25k** | 447 | **+29.8%** | 30% |
| $25k–$60k | 172 | +28.2% | 28% |
| **$60k+** | 139 | **+5.8%** | **2%** |

### Trade frequency

| swaps/min | n | median peak | reached +50% |
|---|---|---|---|
| under 20 | 243 | +10.0% | 8% |
| 20–50 | 137 | +23.8% | 26% |
| **50–120** | 194 | **+39.0%** | **38%** |
| 120+ | 144 | +32.5% | 34% |

### Market cap

| market cap | n | median peak | reached +50% |
|---|---|---|---|
| under $15k | 329 | +19.6% | 29% |
| $15k–$30k | 110 | +23.9% | 27% |
| **$30k–$80k** | 254 | **+29.0%** | 25% |
| $80k+ | 279 | +11.6% | 15% |

### Momentum (5-minute price change at entry)

| 5m change | n | median peak | reached +50% |
|---|---|---|---|
| negative | 442 | +15.2% | 19% |
| 0–10% | 134 | +11.1% | 10% |
| 10–30% | 112 | +23.7% | 21% |
| 30–80% | 105 | +25.9% | 33% |
| **80%+** | 179 | **+43.0%** | **42%** |

## What carries no signal at all

Holder count, top-10 concentration, bundler rate, bot-degen rate, buy share,
initial liquidity, burn ratio. All flat between winners and losers **and**
flat when bucketed. They are not filters, they are decoration.

## The profile this implies

**Young (under 10 min), liquidity $10k–$25k, 50–120 swaps/min, market cap
$30k–$80k, already moving on the 5-minute.**

That is close to the opposite of "a consolidated token", and it contradicts
the floor that was shipped: `MIN_LIQUIDITY_USD` ≥ $20k and `MIN_AGE_MIN` > 15
exclude the two best buckets outright.

## The caveat that must travel with this note

**Peak in 30 minutes is potential, not capture.** The trail leaves +14.8% on
the table at the median ([[The trail leaves money on the table]]). A good
entry with a bad exit still loses. Both halves have to change together.
