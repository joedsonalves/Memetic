---
tags: [trap, mimetic, wallets, memesol]
date: 2026-09-22
---

# MemeSol's shortlist is the wrong shortlist

Not a mistake that reached the dashboard — one that was **one commit away**
from reaching it, and the reason [[Mimetic mode]] does the work of finding
its own wallets instead of borrowing an answer.

## The obvious version

MemeSol has 1,490 candidate wallets, 266 shortlisted, each with a P&L, an ROI
and a style label already computed. Mimetic mode needs wallets. Import the
shortlist.

## Why it is wrong

Its gates say the quiet part out loud. These are its own refusal strings:

```
"503 buys in the period - too fast to copy; my fills would never land where its did"
"holds 0.4h on average, floor 1h - too fast to be hunting big shots"
```

**Both of those describe exactly what Memetic wants.** Its reject pile is
closer to our shortlist than its shortlist is. And `classify()` calls
anything under a **24-hour** hold a day trader, which is not this market at
all — Memetic's ceiling is 60 minutes.

Two projects, two questions. The answers do not transfer. This is the same
warning as the top of `CLAUDE.md`, and it had already caused one bad
recommendation before this.

## The specific trap inside the data

Reading its candidate table, ordered by hold time, the fastest and most
profitable wallets look like this:

| buys | sells | ROI | hold | realised |
|---|---|---|---|---|
| 5 | 131 | 574% | 0.2h | $6,467 |
| 6 | 74 | 704% | 0.2h | $6,609 |
| 4 | 63 | 1190% | 0.3h | $7,450 |
| 5 | 137 | 724% | 0.3h | $8,230 |

Four buys and sixty-three sells at 1190%. Magnificent on every screening gate
there is, and **not a trader**.

It received the tokens — an airdrop, a fee share, a distribution — and sold
them. The profit has no cost under it, and there is nothing to copy, because
there was never a buy. GMGN has a tag for it, `transfer_in`: *"nothing to
copy — there was no trade."*

A day trader has buys ≈ sells. A distributor does not.

## What was done about it

The chain exposes it for free, and better than a ratio does. Pairing a
wallet's trades into round trips needs a buy to open a position; a sell with
no buy under it matches nothing and is counted separately as an
**orphan sell**. `DT_MAX_TRANSFER_SHARE` then refuses the wallet **by name**:

```
"87 of its sells had no buy under them (94%) - it is selling what it was
 given, not trading"
```

It would also have failed the round-trip count. That is not good enough: a
refusal reading *"too few cycles"* teaches nothing, and six weeks later
nobody can tell that gate apart from a wallet that is simply quiet.

## The rule

**Import facts, never verdicts.** From MemeSol the address, the label and
GMGN's tags crossed over. The ROI, the hold time, the style and the status
did not. Its shortlist and its reject pile arrived here as one undifferentiated
list of addresses nobody has measured yet.

The same rule is why [[Archiving a run]] strips `targets` back to the address
on a reset: a judgement made under one rule is not evidence under another,
and a stale verdict sitting on a row is indistinguishable from a fresh one.
