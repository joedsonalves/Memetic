---
tags: [measurement, entry, training, validation]
date: 2026-09-21
sample: 1,502 entries with a clean 30-minute path
---

# The entry filter, stacked and validated

The first entry filter in this project that was tested on data it was not
chosen from.

## The stack

Each row adds one condition to the row above. Scored by the token's 30-minute
peak on a despiked path — its potential, not our result.

| | n | median peak | ≥+50% | ≥+100% | median end | ≤−50% |
|---|---|---|---|---|---|---|
| everything | 1502 | +19.4% | 25% | 13% | −10.8% | 17% |
| + liquidity $8k–$60k | 1083 | +28.3% | 31% | 16% | −11.6% | 18% |
| + age ≤ 120 min | 951 | +29.2% | 33% | 17% | −16.7% | 21% |
| + swaps ≥ 50/min | 451 | +41.7% | 45% | 26% | −31.1% | 33% |
| **+ buy share 0.55–0.80** | 257 | **+52.2%** | 51% | 29% | −26.5% | 30% |
| + rug ratio < 0.8 | 242 | +52.4% | 51% | 30% | −23.0% | 26% |

Not carried by one token: 58 tokens in the winning set, and removing the
largest contributor (REK, 16 entries) **improves** it to +54.0%. That check is
[[Never rank on a number one entry can carry]] and it is not optional.

## The out-of-sample test

Split by the clock, never at random. Train on the first half of the day,
score on the second, and the rule is never re-chosen on the validation half.

```
train 751 entries  09-21 05:09 -> 07:16
valid 751 entries  09-21 07:16 -> 10:26

                    n   medPeak   +50%   +100%
TRAIN all         751     19.4%    25%     12%
TRAIN rule         99     60.6%    60%     32%
VALID all         751     18.5%    26%     15%
VALID rule        143     42.2%    45%     28%

lift on validation: +23.8 pp   95% CI [+14.5, +46.3]   P(lift > 0) = 100%
keeps 19% of entries
```

It survives. The shrinkage from +41pp in training to +24pp in validation is
the normal cost of having chosen the rule on the training half, and it is
exactly why the split exists.

## The caveat that must travel with this note

**Train and validation are two hours apart on the same day.** That is one
market regime. This is evidence the rule is not fitted to noise; it is *not*
evidence that it generalises to another day. Nothing here should be promoted
to a permanent belief until it has survived a second day.

## And the thing the headline number hides

The filter raises the peak from +19.4% to +52.4% — and it makes the median
**outcome worse**, from −10.8% to −23.0%, with collapses rising from 17% to
26%.

**It selects volatility, not safety.** It finds tokens that move, in both
directions. Run against the current 5% trail it will simply lose faster:
see [[The trail leaves money on the table]]. The entry and the exit have to
change together, which is the whole argument of
[[Where the money actually is]].

## Related

- [[A one-sided tape is a manufactured move]] — where the buy-share band came from
- [[Features must be computable at the moment of entry]] — the rule that keeps this honest
- [[The control group verdict]] — 68% of these entries are control entries
