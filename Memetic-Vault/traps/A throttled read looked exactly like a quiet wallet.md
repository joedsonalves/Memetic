---
tags: [trap, mimetic, rpc, wallets]
date: 2026-09-22
---

# A throttled read looked exactly like a quiet wallet

The worst kind of bug this project can have, and it shipped inside
[[Mimetic mode]] and was caught the same day by running the profiler against
a wallet whose behaviour was already known.

## What happened

Solana's public RPC answers a **throttled batch with HTTP 200**, and puts the
refusal inside the array, per item:

```json
{"jsonrpc":"2.0","error":{"code":429,
 "message":"Too many requests for a specific RPC call"},"id":5}
```

An item like that has no `result`. `chain.transactions` read a missing
`result` as an empty transaction, `parse_trade({})` returned `None`, and
`None` means *that was not a trade*.

So a transaction the node refused to describe became indistinguishable from a
transaction that was not a trade — and therefore a **busy wallet became
indistinguishable from a quiet one.**

## What it cost

A wallet with 244 buys and 273 sells over six-minute holds — a textbook
scalper, exactly what this mode hunts — profiled as:

```
no trades on the chain in the window - nothing to measure
```

and would have been **permanently refused for not trading**, on the strength
of somebody else's rate limit. The refusal is written to `targets` with a
reason; nothing re-examines it.

## Why nothing caught it

Every guard in the project was pointing the other way.

`errors.py` opens with exactly this rule — *a call that did not succeed must
never be indistinguishable from a call that succeeded and found nothing* —
and `_post` does raise on a transport failure. But this was not a transport
failure. **The HTTP status was 200.** The failure was one level down, inside
a payload that parsed perfectly.

The tests could not have found it either: every fixture returned well-formed
transactions, because a well-formed transaction is what the documentation
describes.

## What was done

- `transactions()` returns **what it read and what it could not**.
- A per-item error counts as **unread**, never as nothing.
- A throttled batch **stops the loop** rather than continuing. Every call sent
  during a cooldown extends it — the lesson `gmgn.py` already learned about
  GMGN's limiter, on a different vendor.
- `trades_since()` carries the count out.
- `hunt.profile_one` **refuses to decide** about a wallet whose read came back
  more than `DT_MAX_UNREAD_SHARE` short. It stays a candidate; the attempt is
  already counted, so it goes to the back of the queue rather than round
  again.
- `mimic.poll` moves its cursor anyway, **and says why**: holding it would
  re-read the same window every pass and never catch up, and a copied signal
  is perishable. It reports the gap instead.
- `WALLET_BATCH = 5`, not `depth.py`'s 12. Measured: a batch of 5 came back
  whole; a batch of 12 came back with 3 results and 9 per-item 429s. A
  constant measured against a pool is not a constant that holds against a
  wallet.

## The rule

**A vendor's 200 is not a success.** Parse the body before believing the
status, and make the count of what could not be read part of the return type
rather than something a caller has to remember to ask about.

## The finding underneath it

Once the throttling was visible instead of silent, it turned out to be most
of the reads:

| signatures asked | unread |
|---|---|
| 60 | **77%** |
| 100 | **100%** |

See [[The public RPC is what blocks mimetic mode]].
