---
tags: [strategy, roadmap]
date: 2026-09-21
status: agreed direction, not yet built
---

# What we are going to try next

Ordered by expected value, which is not the order they are easiest in.

## 1. Re-aim the floor at the measured profile — and keep the control group

Change `MIN_LIQUIDITY_USD`, `MIN_AGE_MIN`, `MIN_MARKET_CAP_USD` toward:

| setting | now | proposed | why |
|---|---|---|---|
| `MIN_LIQUIDITY_USD` | 20,000 | 10,000 | $10k–$25k is the best band; $60k+ is dead |
| `MAX_LIQUIDITY_USD` | — (none) | 60,000 | **new**: the ceiling is the useful half |
| `MIN_AGE_MIN` | 15 | 0 | 0–10 min is the best bucket by a wide margin |
| `MAX_AGE_HOURS` | — | 2 | 120+ min reaches +50% only 8% of the time |
| `MIN_MARKET_CAP_USD` | 50,000 | 30,000 | $30k–$80k is the band |

**Critical:** the control group must keep running through this, or the new
floor will be just as unjudgeable as the old one.

Risk to state plainly: younger tokens are where rugs live. The safety floors
(honeypot, wash trading, rug ratio) do **not** relax, and abandoning on a
liquidity collapse becomes more important, not less.

## 2. Fix the exit, because it costs more than the entry

Candidates already in the replay and waiting for enough settled entries:

- `hold 5min, then trail 10%` — leave a young position alone before protecting
- `hold 15min, then trail 15%`
- `trail 5% armed at +10%` — currently the best settled performer at +9.36%
- `take +20% / stop -10%` — best settled at +18.72%, but it caps the runner

The honest state: **the comparison is not settled.** Wide trails have closed
3–20 entries of 250, and a wide trail only closes the collapses, so its
realised number is selected against it. This needs entries to close under each
rule before it can be ranked.

What the data already says: something that does not touch a position for the
first few minutes is worth testing, because 49 tokens passed +50% *after* we
left.

## 3. Sell in pieces instead of all at once

Not yet implemented and not yet measured. The 7 tokens that passed +200% after
our exit would each have paid for many stopped-out losers if even a third of
the position had stayed on. A partial exit at a target with a trail on the
remainder is the obvious shape.

## 4. Mimetic mode — copy day-traders found on the chain

**Shipped 2026-09-22.** See [[Mimetic mode]] for what it does and what it
deliberately does not. The argument for it is unchanged: the control group's
verdict is that our token selection is worth no more than chance, and a
wallet that already wins skips that problem entirely.

What was not obvious going in, and is now written down in
[[MemeSol's shortlist is the wrong shortlist]]: MemeSol's wallets are worth
having and its *answers* are not. Its gates refuse "too fast to copy" and
"too fast to be hunting big shots", which is a precise description of what
this project wants, so its reject pile was closer to our shortlist than its
shortlist was.

Nothing is measured yet. Run 3 started in this mode with the floors that
could not be measured before shipping switched off, same discipline as the
entry filter.

## 5. Better RPC — **now the blocker, not a refinement**

This was filed here as worth doing eventually. [[Mimetic mode]] moved it to
the front: the public node refuses **77% of a wallet read at 60 signatures
and 100% at 100**, all of it on `getTransaction`.

`depth.py` survives that because it is sampling — a token's trade rate and
typical size estimate fine from 5 swaps out of 30. Profiling a wallet does
not, because a round trip needs *both* ends, so dropping 77% of transactions
drops almost every round trip rather than 77% of them.

`METIC_RPC` already points wherever it is told. A paid endpoint fixes wallet
profiling and makes `depth.py`'s sizing complete at the same time. See
[[The public RPC is what blocks mimetic mode]].

## 6. Live trading

Still off. `LIVE_TRADING` stays off until the exit rule is settled and the
floor change has been judged against its control group. There is no case for
spending real money on a −3.91% strategy.
