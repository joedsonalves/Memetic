---
tags: [measurement, entry, moving-averages, signals]
date: 2026-09-21
sample: 18,237 decision points over 379 tokens, run 2
---

# What the moving averages actually say

## The shape of every answer

Bucket by the ratio between a 60s and a 300s mean, by the slope, by the
distance from the mean, by volatility — and the picture is the same every
time. A **U around "nothing is happening"**, with both tails raising the peak
and the collapse rate together.

| fast/slow mean | n | median peak | median end | collapse |
|---|---|---|---|---|
| under 0.90 | 2,968 | +19.6% | −24.4% | 27% |
| 0.97–1.00 | 3,610 | **+3.0%** | −1.4% | 6% |
| 1.00–1.03 | 4,187 | **+4.3%** | +0.1% | 7% |
| 1.03–1.10 | 2,844 | +24.3% | −5.5% | 21% |
| 1.10+ | 2,121 | +26.6% | **−30.3%** | 34% |

Slope, volatility and price-versus-mean all do the same thing. **These are not
direction signals. They are volatility detectors**, and volatility is
symmetric — which is the trap [[The entry filter, stacked and validated]]
already fell into from the other side.

## There is no entry trigger here

The best combination lifted the median peak by **−0.3pp** once each token was
counted once. It failed a token-disjoint split. See
[[The impressive number was how I counted]] for how convincing it looked first.

## There are two things worth avoiding

### The blow-off top

Fast mean **≥1.10×** the slow one **and** slope **≥8 %/min**. Both halves
required: a high ratio alone is a token that has simply risen, a steep slope
alone is a token that is moving.

| | |
|---|---|
| median peak | +16.5% — it reaches +50% **as often as anything else** |
| median end | **−46.7%** |
| collapsed past −50% | **49%** |
| lost essentially everything | 17% |

Same upside, ruinous downside. Excluded, over 40 random token-disjoint splits:
median end **+2.0**, collapse rate **−1.7**, positive in 95% and 88% of splits.

**That is small, and it is not being dressed up.** It refuses 17% of decision
points to buy about two points on the ending. It ships on because the
mechanism is plain and the sign is consistent, not because the number is big.

### The dead zone

Means within 3% of each other **and** the last minute ranging under 1%.
Median peak 4.6% against 11.6%; collapses only 8% of the time.

These are **harmless, not dangerous**. Excluding them frees a slot rather than
avoiding a loss, and `MAX_OPEN_TOKENS` is 0. It ships **off**, and should be
turned on together with a cap on open tokens.

## Both need history, and absent history passes

They only speak about a token already being priced. A token's first entry
never has history, and refusing it would refuse every ladder's opening rung —
the same rule the depth check and the activity gate follow.

## Related

- [[The impressive number was how I counted]]
- [[One ticker, seventeen contracts]]
