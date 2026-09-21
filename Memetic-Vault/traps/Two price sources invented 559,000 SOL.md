---
tags: [trap, pricing, catastrophic]
date: 2026-09-21
cost: the entire trade book had to be deleted
---

# Two price sources invented 559,000 SOL

## What happened

The dashboard showed a bankroll of **559,288 SOL** grown from 100, next to a
**26% win rate**. Both numbers were computed correctly. Only one of them was
true.

## The cause

`run_entries` priced an entry from **GMGN's screener payload** — the `price`
field that arrives with liquidity, market cap and age — while `run_exits`
priced the position from **Jupiter's tick feed**.

They do not agree. Measured across 40 tokens held at the same moment:

| token | GMGN | Jupiter | ratio |
|---|---|---|---|
| FCAT | 3.78e-06 | 1.20e-04 | **31.7x** |
| ZOOKO | 5.39e-06 | 2.88e-05 | 5.3x |
| Walmart | 0.00214 | 1.60e-05 | **0.01x** |

**14 of 40 tokens differed by more than 1.5x.** Every gap was booked as profit
the instant the position opened, before the market did anything at all. Then
the compounding ladder multiplied it:

```
FCAT #11    246 SOL  ->    3,698 SOL
FCAT #12  3,698 SOL  ->   54,433 SOL
FCAT #13 54,433 SOL  ->  761,911 SOL
```

Seven entries in one token turned a 15x measurement error into a fortune.

## The fix

`run_entries` now batches one call to **the same feed that will price the
exit**, and refuses to enter when that feed has no price for the token. A
position that cannot be priced by the stop is not a position.

## The rule that came out of it

**One ruler per trade.** See [[One ruler per trade]]. The screener's price is a
screening field — good enough to decide whether a token is worth a second look,
never good enough to open a position against.

## How it was caught

The win rate. 26% of trades winning cannot produce 5,592x. When two numbers on
one screen cannot both be true, the cheerful one is the one to doubt.
