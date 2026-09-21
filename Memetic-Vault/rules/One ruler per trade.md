---
tags: [rule, pricing]
---

# One ruler per trade

**The feed that prices the exit prices the entry. Always.**

Violations found so far, each one expensive:

| violation | result |
|---|---|
| GMGN for entry, Jupiter for exit | a fake 559,288 SOL |
| Jupiter routing through two different pools | a fake 566,639x |
| the pool's WSOL balance vs its token balance | a $1,102 trade read as $1.18 |

The general form: **any two numbers compared must come from the same source in
the same reading.** When a feed reports a price and a liquidity together, they
are one observation; when the liquidity changes by 3x, the price is from
somewhere else and is not comparable to the one before it.

Corollary: a token the exit feed cannot price is never entered, however
attractive the screener makes it look.
