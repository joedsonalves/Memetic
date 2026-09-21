---
tags: [measurement, entry, scam, buy-share]
date: 2026-09-21
sample: 1,502 entries with a clean 30-minute path; 112 tokens that rose 50%+
---

# A one-sided tape is a manufactured move

## The question Joedson asked

Show the tokens that performed best, **but throw out the ones that only went
up** — because a token that only goes up is, most of the time, a scam.

He is right, and the data gives a sharper reason than the one he offered.

## First I measured it wrong

I flagged "no pullback on the way up" on 37 of 78 tokens and nearly shipped
that. In almost all of them **the peak was at tick 0**: the token fell from
the moment we entered, so there was no climb to pull back from. The statistic
was measuring the absence of a rise and calling it suspicious.

The fix is to measure over the token's **whole recorded life**, not the
30 minutes after one entry, and to require a real rise before asking whether
anything was given back.

## How rare it actually is

Of 112 tokens that rose 50% or more, **4** never gave back 15% and had fewer
than 35% of their moves downward:

| token | rose | kept of peak | max drawdown | down moves | sells | rug |
|---|---|---|---|---|---|---|
| fomo | 331% | 100% | 1% | 22% | 45% | 0.41 |
| NFL | 88% | 100% | 2% | 30% | **23%** | **0.91** |
| IKUN | 71% | 100% | 1% | 19% | 45% | 0.44 |
| OpenAI | 58% | 99% | 1% | 24% | 35% | 0.55 |

**Caveat that has to travel with the table:** in all four the peak sits at the
*end* of our recording. We stopped watching, so "never came down" may be
truncation rather than a honeypot. Four tokens prove nothing on their own.

## What does prove it: the ones we watched to the end

Take the tokens with the same one-sided tape that we happened to keep pricing:

| token | sells | rose | kept of peak |
|---|---|---|---|
| REK | 28% | 175% | **2%** |
| POKEMON | 29% | 607% | **15%** |
| NVIDIA | 26% down moves | 374% | **2%** |
| DISNEY | 24% | 68% | 32% |

Every one of them gave back essentially the entire move.

**So the mechanism is not quite "honeypot".** It is a token being *walked up*
with no organic sell side, and it ends in a cliff. Whether the sells are
blocked or merely absent does not change the trade: do not buy it.

## Throwing them out costs nothing

**None of the top ~40 tokens by potential is flagged.** The best performers —
BOT (+2819%), REMARC (+2522%), FAMILY (+1767%), Blueberry (+1077%) — all have
healthy two-way tapes: 32–50% of their moves are downward and every one of
them gave back 20–73% at some point while climbing.

A token that moves has to breathe. The screen removes a known failure mode
without touching anything that made money.

## The part that can become a filter

`down_share` **contains the future** and can never be an entry filter. See
[[Features must be computable at the moment of entry]].

`buy_share` arrives on the screener payload and is available at decision time.
Inside the busy population (≥50 swaps/min):

| buy share | n | median peak | reached +50% |
|---|---|---|---|
| under 0.45 | 66 | **+2.3%** | 9% |
| 0.45–0.55 | 179 | +36.8% | 39% |
| 0.55–0.65 | 198 | +45.1% | 45% |
| **0.65–0.80** | 91 | **+58.3%** | **57%** |
| 0.80+ | 6 | +24.4% | 33% |

An inverted U. Both ends are dead: nobody buying means no move, and nobody
selling means the move is manufactured.

**And the two filters overlap more than expected.** Of the 98 entries with a
buy share of 0.80 or more, **94% are quiet tokens** — a median of 7 swaps per
minute against 23 across the book. The activity gate already refuses most
one-sided tapes. The buy-share band catches the rest.

## Where this contradicts the earlier note

[[What separates a token with potential]] lists `buy_share` under "carries no
signal at all". That was measured **linearly**, across the whole book, where
the two dead ends cancel each other out and the average looks flat. Bucketed,
and restricted to tokens that actually trade, it is one of the sharper fields
the screener has.

## Related

- [[The entry filter, stacked and validated]] — what this is worth combined
- [[What separates a token with potential]] — the profile it extends
- [[Comparing winners to losers is the wrong direction]] — the method
