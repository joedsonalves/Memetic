---
tags: [trap, statistics, method]
date: 2026-09-21
---

# Comparing winners to losers is the wrong direction

## What happened

Asked what profitable tokens have in common, I took every winning trade and
every losing trade and compared the median of each feature. Momentum looked
decisive:

| feature | winners | losers | ratio |
|---|---|---|---|
| price_change_5m | 14.24% | 5.25% | **2.72x** |
| price_change_1h | 194% | 124% | 1.56x |
| volume_rate | 2,734 | 2,036 | 1.34x |

Then I bucketed by the feature and measured the outcome — the correct
direction — and **nothing separated at all**. Every momentum bucket returned
between −0.45% and −4.16% with a 20–33% win rate.

## Why the two disagree

Conditioning on the outcome and reading backwards finds differences that do
not survive as predictions. It is the same shape as survivorship: the question
"what did the winners look like?" cannot be answered into "what should I buy?"

## The rule

**Always bucket by the predictor and measure the outcome.** Never bucket by
the outcome and compare predictors.

## The second correction, on the same question

Even bucketed correctly, "outcome" was the wrong target, because every outcome
in the database was produced by the **same 5% trailing stop**, which flattens
everything. The measurement that finally worked scores each entry by the
**peak the token reached in the 30 minutes after entry** — the token's
potential, independent of our exit. See
[[What separates a token with potential]].
