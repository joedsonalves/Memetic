---
tags: [rule, training, leakage]
---

# Features must be computable at the moment of entry

**Every feature an entry rule reads must come from a single observation row
recorded at or before the entry.** If computing it needs a tick that had not
happened yet, it is not a feature. It is the answer.

## How I nearly shipped one

Screening tokens that "only went up", I built `down_share` — the share of a
token's price moves that were downward — and it separated beautifully. It
would have made a superb filter and it is completely unusable: it is measured
over the token's whole life, which at entry time is mostly in the future.

The same applies to `retention` (how much of the peak was kept),
`max_drawdown`, `peak_market_cap`, and to anything derived from the 30-minute
path. **The 30-minute peak is the label. It can never also be an input.**

## Why it is worth a rule and a test

A leaked feature does not fail loudly. It produces a filter that validates
perfectly, gets promoted, and then does nothing at all in live trading —
and because the backtest was clean, the conclusion drawn will be that the
market changed.

The trap is sharpest in exactly the place we are working now, because the
observation and the outcome live in the same database, one join apart.

## The mechanical form

`train.py` declares the fields a rule may read. A rule reaching for anything
else raises rather than returning a number, and a test asserts it.

The check that catches the subtle cases: **a rule scored on a path truncated
at the entry must return the same verdict as one scored on the full path.**
If it does not, it read the future.

## Related

- [[A one-sided tape is a manufactured move]]
- [[The entry filter, stacked and validated]]
- [[Comparing winners to losers is the wrong direction]]
