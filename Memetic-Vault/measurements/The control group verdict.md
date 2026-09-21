---
tags: [measurement, control-group]
date: 2026-09-21
---

# The control group verdict

## Why it exists

**A filter cannot be judged from the trades it allowed.** There are no trades
on the tokens it rejected, so "was $20k of liquidity the right line?" has no
evidence either way.

So `CONTROL_PCT` (default 20%) of **refused** tokens are traded anyway and
tagged. Selection is by a hash of the address, not at random, so a token lands
in the same group every time it is seen — a token drifting between groups
between sweeps would make the comparison meaningless while looking perfectly
reasonable.

Safety refusals are never eligible. Buying a known honeypot for science is not
science.

## The verdict, as of 2026-09-21

| group | entries | mean | win rate | worst |
|---|---|---|---|---|
| passed the floor | 97 | **−5.04%** | 20.6% | **−94.1%** |
| refused (control) | 90 | −4.53% | 18.9% | −36.0% |

**The floor is not separating anything.** The approved group has a slightly
worse average and a far worse tail.

## By refusal reason

| reason | n | mean |
|---|---|---|
| market_cap_small | 42 | −6.27% |
| too_old | 22 | −3.51% |
| too_young | 14 | −9.37% |
| **liquidity_thin** | **12** | **+5.33%** (7 wins of 12) |

The liquidity filter — the one believed in most — is refusing the only group
that made money. **n=12 proves nothing**, but this is exactly the kind of
thing the control group exists to surface, and it is consistent with
[[What separates a token with potential]], where $60k+ liquidity reached +50%
only 2% of the time.

## Caveat

Both groups traded under the same 5% trail, which flattens outcomes. The
control group measures the floor *as experienced through that exit rule*.
