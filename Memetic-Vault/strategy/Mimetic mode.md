---
tags: [strategy, mimetic, wallets]
date: 2026-09-22
---

# Mimetic mode — trading behind a day trader

Phase 3 of the PRD, shipped 2026-09-22 across six pull requests. `MODE` is a
switch: `manual` trades the floor, `mimetic` copies wallets. Run 2 was
archived so run 3 holds one strategy and one only — see [[Archiving a run]].

## Why it exists

[[The control group verdict]]: our token selection is worth no more than
chance. A wallet that already wins skips that problem entirely — the
selection is delegated to somebody whose record can be measured, and what is
left to get right is the exit, which is the part this project has actually
learned something about.

## What is copied, and what is not

| | |
|---|---|
| copied | **the entry only.** This wallet just opened a position in that token |
| not copied | the exit, the sizing, the scale-ins, the scale-outs |

M3 in the PRD, and it is not a detail: a day trader's exit is a signal, not
an instruction. `run_exits` runs underneath mimetic mode exactly as it does
in manual mode. If a target rides a token to zero we are not obliged to
follow it there.

M2: the token still has to clear the floor. Copying somebody into a scam is
still buying a scam, and a wallet that has won forty times can be wrong about
the forty-first.

## Memetic is not MemeSol, and this is where it shows

MemeSol finds wallets too. **Its shortlist is the wrong shortlist**, and not
by accident — its gates say the quiet part out loud:

- `find_max_buys` → *"too fast to copy; my fills would never land where its
  did"*
- `find_min_hold_hours` → *"holds 0.4h on average, floor 1h — too fast to be
  hunting big shots"*

Both of those describe exactly what Memetic wants. Its `classify()` calls
anything under a **24-hour** hold a day trader; `DT_MAX_HOLD_MIN` here
defaults to **60 minutes**, which refuses almost everything MemeSol
shortlisted. That is the intent.

So its 1,490 candidates were imported as **addresses only** — the label and
GMGN's tags crossed, the ROI, the hold time, the style and the verdict did
not. Its shortlist and its reject pile arrived here as the same thing: a list
nobody has measured yet. See [[MemeSol's shortlist is the wrong shortlist]].

Three tag verdicts are inverted in `metic/tags.py`:

| tag | MemeSol | Memetic |
|---|---|---|
| `paper_hand` | neutral | **good** — the job description |
| `diamond_hand` | neutral | **bad** — days behind somebody who meant to hold |
| `fomo` | hard to copy | **neutral, on purpose** — see below |

`fomo` is the honest one. Buying into something already running is most of
what day trading *is*, so refusing it would refuse the style being hunted —
but it is the style our own lag hurts most. `wallet_trades.lag_sec` settles
that, not a tag table.

`sniper` and `arbitrager` stay bad for a reason worth stating rather than
inheriting: both are genuinely skilled and genuinely **uncopyable**. The edge
is being first, and by the time the trade is visible it is spent. Copying one
is paying their slippage without their speed.

## Where wallets come from

**The pools we already read.** Every entry check fetches a token's pool
transactions to size the swaps; those transactions carry the fee payer, and
on a swap the fee payer is the trader. So whoever is trading a token that
just cleared our own floor arrives at **no extra call and no extra wait**,
with no selection bias beyond the floor's own — which is the bias we want.
This is the only source that scales with how much the bot is already doing
rather than with how many calls it can afford.

**MemeSol's table, once.** A head start, described above.

## The profile — what a day trader is here

Measured off the chain, `metic/hunt.py`. A position opens on a buy into
nothing and closes when the balance is gone; both facts come off the
transaction rather than from a reconstruction. Returns are **in SOL and never
in dollars** — the chain gives SOL on both sides, and converting would need a
price at two separate moments, which is a second ruler inside a measurement
that does not need one.

| setting | default | note |
|---|---|---|
| `DT_MIN_ROUNDTRIPS` | 6 | a guess. Nobody has measured it |
| `DT_MAX_HOLD_MIN` | 60 | the setting that separates this from MemeSol |
| `DT_MAX_TRANSFER_SHARE` | 50% | the distributor gate, **measured in SOL** |
| `DT_MAX_UNREAD_SHARE` | 20% | do not judge a wallet on a throttled read |
| `DT_MIN_MEDIAN_PCT` | **off** | a floor means nothing until something is measured |
| `DT_MIN_WIN_RATE` | **off** | see the warning below |

**The win-rate floor ships off and should stay off until it is measured.** A
high win rate is what a wallet taking tiny profits and holding its losers
looks like, which is the most common way to look good and lose money. Read it
beside the typical round trip or not at all.

## Measurement rules, applied here

Rule 4 — *every aggregate beside the same aggregate without its largest
contributor* — bites harder here than anywhere else in this project, because
**a wallet is followed because it looked good and the entry that made it look
good is in the same column.** So:

- the profile reports `mean_pct` beside `mean_pct_ex_best`;
- the dashboard reports each wallet's realised total beside the same total
  without its best entry;
- the ranking is the **median** round trip, never the total realised.

Rule 5 — *a rule that has not fired is not being compared* — is why settled
copies and open copies are separate columns. An open position is a survivor,
not a result. See [[Where the money actually is]].

## The control group asks something new

In manual mode the control tests whether the floor is worth anything. In
mimetic mode it tests something manual mode cannot: **does our floor add
anything on top of a wallet that already wins?** A fifth of the buys the
floor refused are traded anyway and tagged. Safety refusals are never
eligible, here or anywhere.

## The known limit, stated rather than hidden

A copied buy is judged against **the observation the screener already
recorded**, and a token with no recent look is refused as `no_recent_look`.

Asking GMGN fresh would cost two calls rather than one — `token info` carries
liquidity and age but **not** `is_honeypot` and **not** `rug_ratio`, which
are `token security` with a third set of field names — and it would put a
different payload under a floor whose every threshold was measured against a
trending row. That is [[One ruler per trade]], broken.

**Watch `no_recent_look` in the refusals.** If it dominates, the answer is a
wider screener, and that count is the evidence for paying for one. Guessing
now would be guessing.

## The number that decides the next architectural question

`wallet_trades.lag_sec` — how old a trade already was when the poll found it
— is written at the moment of reading, on every copied trade, refused or not.
PRD §7 leaves polling versus WebSocket to be settled on a measured number
rather than an argument. The dashboard shows the median and the worst over 24
hours.

A copy that is consistently ninety seconds late is not a copy of anything: it
is buying whatever the wallet's own buy did to the price, which is the one
trade guaranteed to be on the wrong side.

## Two bugs, both found by running it against known wallets

Neither could have been found by a test, because both are about what real
transactions look like rather than about what the rules say.

**[[MemeSol's shortlist is the wrong shortlist]]** — the distributor gate
refused a genuine scalper, because two of its eight transactions were
sweeping leftover dust back into SOL and one of those balances was USDC. Two
fixes: the stablecoins joined WSOL in `chain.CURRENCIES`, because a wallet
moving between currencies is changing money rather than taking a view; and
the orphan share is weighed in **SOL** rather than counted, because a
scalper's dust sweeps and a distributor's dumps have the same count and a
hundredfold difference in value.

**[[A throttled read looked exactly like a quiet wallet]]** — the RPC returns
HTTP 200 with a per-item 429 inside, which was read as "that was not a trade"
and therefore as "this wallet does not trade". A 244-buy scalper profiled as
*nothing to measure*. This one is the worse of the two, because the refusal
it produces is permanent.

## The blocker

[[The public RPC is what blocks mimetic mode]]. Collecting and polling are
fine; **profiling** is not, and until `METIC_RPC` points somewhere paid the
roster will fill slowly or not at all. The code now declines to decide rather
than deciding wrongly, which is the right failure and still a failure.

## Open questions

1. **Is 60 minutes the right hold ceiling?** Nobody has measured it. It was
   chosen to exclude MemeSol's population, which is a reason to believe it is
   in the right direction and no reason at all to believe the number.
2. **Is six round trips enough to judge a wallet?** Same problem.
3. **Does the floor add anything on top of a winning wallet?** The control
   group will answer it, and this is the question most worth the wait.
4. **Is polling fast enough?** The lag column will answer it.
5. **How much does `no_recent_look` cost?** The refusals will answer it.
