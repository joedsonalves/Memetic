---
tags: [measurement, rpc, mimetic, blocker]
date: 2026-09-22
---

# The public RPC is what blocks mimetic mode

Measured on the day [[Mimetic mode]] shipped, against
`https://api.mainnet-beta.solana.com`.

## The measurement

Reading one wallet's recent transactions, `getSignaturesForAddress` followed
by batched `getTransaction`:

| signatures asked | transactions read | unread | window covered |
|---|---|---|---|
| 60 | 6 | **20 (77%)** | 0.44h |
| 100 | 0 | **44 (100%)** | — |

And directly, one batch at a time, on the same wallet's signatures:

| batch size | results | per-item 429s |
|---|---|---|
| 5 | **5** | 0 |
| 12 | 3 | **9** |

`getSignaturesForAddress` itself is fine — it returned all 100 every time.
**The throttling is entirely on `getTransaction`**, which is the call that
says what a transaction actually did.

## Why it blocks this mode and not the last one

`depth.py` has lived with the same limit since the start and it does not
matter there, because it is **sampling**: a token's trade *rate* and *typical
size* are estimated fine from 5 swaps out of 30. Reading 20% of a pool's
window still answers the question asked of it.

Profiling a wallet is not sampling. A round trip needs **both** ends — the
buy that opened the position and the sell that closed it — so a read that
drops 77% of transactions does not lose 77% of the round trips, it loses
almost all of them: any trip with either end missing simply is not there.
And the ones that survive are biased toward the fastest, because a trip
opened and closed inside the surviving fragment is a short one.

So a rate limit that costs `depth.py` some precision costs `hunt.py` the
whole measurement.

## What it means right now

On the public node, `hunt.profile_one` will decline to decide about most
wallets — correctly, since [[A throttled read looked exactly like a quiet
wallet]] is what happens when it decides anyway. The roster will fill slowly
or not at all, and the candidate pile will grow.

**This is not a tuning problem.** Raising `DT_PROFILE_TRADES` asks for more
transactions from the endpoint that is refusing them; lowering
`DT_MIN_ROUNDTRIPS` lowers the bar for a measurement that is not being taken.
Neither buys anything.

## What would fix it

`METIC_RPC` already exists and already points wherever it is told. A paid
endpoint — Helius, QuickNode, Triton — removes the per-item 429 and with it
the entire problem, and it also makes `depth.py`'s trade sizing complete
rather than partial, which has been a known approximation since the start.

This was item 5 on [[What we are going to try next]], filed as a refinement
worth doing eventually. It is now the thing standing in front of phase 3.

## What is not blocked

- **Collecting** candidates. It is free and comes out of calls `depth.py`
  already makes, and it does not use `getTransaction` at the wallet level.
- **Polling** a followed wallet. It reads 20 signatures rather than 60 and
  only needs the newest few, so it degrades into missing some signals rather
  than into measuring nothing. The gap is reported as `missed`.
- **Manual mode**, which is untouched.
