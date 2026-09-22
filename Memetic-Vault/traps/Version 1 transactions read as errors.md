---
tags: [trap, rpc, wallets, depth]
date: 2026-09-22
---

# Version 1 transactions read as errors

Found in MemeSol first, and this is a fact about reading the chain rather than
a verdict about trading, so it transfers.

## What happened

Both RPC readers asked `getTransaction` for
`"maxSupportedTransactionVersion": 0`. Solana has a version 1 transaction
format now, and the node answers a v1 transaction with an error in place of
the transaction:

    -32015 Transaction version (1) is not supported by the requesting client.
    Please try the request again with ... "maxSupportedTransactionVersion": 1

- **`depth.py`** read the error item as a transaction that moved no token.
  Every v1 swap on a pool was left out of the depth reading, and its fee payer
  out of the trader harvest.
- **`chain.py`** counted it as unread — the same shape as a throttle — and
  stopped. `trades_since` moves its cursor on a partial read, so those trades
  were gone. A day trader who signs v1 looked like a wallet that never traded.

In MemeSol the same bug hid two of three copied wallets for two days, without
a line in the log. It was caught by counting: trades recorded per wallet next
to GMGN's own count for that wallet — 0 against 505.

## The fix

`MAX_TX_VERSION = 1` in `depth.py`, used by both readers (PRs #55, #56). The
parsed v1 shape is the one the parsers already read. Checked live on a
wallet that signs v1.

## Related

- [[A throttled read looked exactly like a quiet wallet]] — the same symptom
  from a different cause: an error item inside an HTTP 200.
