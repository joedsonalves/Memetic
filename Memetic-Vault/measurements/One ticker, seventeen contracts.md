---
tags: [measurement, scam, entry, tickers]
date: 2026-09-21
sample: 904 distinct tickers over run 2
---

# One ticker, seventeen contracts

## What Joedson asked

Look for repeated token names on different contracts — a scammer relaunching
the same coin would show up that way — and blacklist them.

It is happening, and the mechanism is not the one either of us assumed.

## The scale

**145 tickers appeared on more than one contract, across 373 contracts.**

| ticker | contracts | inside 30 min |
|---|---|---|
| **MCAT** | **17** | **16** |
| **SI** | **13** | 10 |
| URANUS | 6 | 3 |
| AI, FOMO, INURANUS | 5 | 3–4 |
| AMD, CLIP, CROWD, FTM, COPPERINU, HODL, GROK | 4 | 3–4 |

Twenty-one tickers had three or more contracts arrive inside one thirty-minute
window.

## It is not one scammer, it is a farm

**Every contract in the MCAT swarm had a different creator wallet.** Sixteen
launches, sixteen fresh wallets, inside twenty minutes. Nothing on-chain links
them, which is the point of doing it that way.

And the shape is consistent between MCAT and SI:

```
MCAT  11:45  first contract   $48,951 liquidity    $134,313 cap    <- the real one
      15:49  the swarm begins
      15:49-16:05   sixteen contracts, $2,519 to $26,808 each

SI    12:45  first contract  $145,530 liquidity  $1,838,066 cap    <- the real one
      12:48-16:38   twelve contracts, $5,567 to $50,572 each
```

**In the two large swarms the first contract is the one that ran**, and the
copies arrive to farm the attention it earned.

It is not universal, and the measurement says so: `python -m metic.study
--what tickers` counts it, and across the 21 swarms in run 2 the first
contract is deeper than the median copy in only **7 of them**. INURANUS, FOMO
and COPPERINU all have swarms deeper than the contract they copied.

The filter does not depend on it holding. It refuses on **order of arrival**,
which is a fact about the ticker rather than a claim about liquidity.

## So blacklist the copy, not the name

`MAX_SAME_TICKER` counts **other** contracts seen wearing the ticker inside
`SAME_TICKER_WINDOW_MIN`. Blacklisting the name itself would have refused the
$1.8M original.

The window is as important as the count. A ticker reused six hours apart is
two people picking the same word; ten inside twenty minutes is a swarm. `0`
for the window looks over the whole run and would eventually refuse every
common ticker.

## The honest half

**The copies are not less likely to run.**

| | median peak | median end | collapse | total loss |
|---|---|---|---|---|
| not in a swarm | +10.2% | −9.4% | 17% | 5.2% |
| in a swarm | +10.3% | **−13.9%** | **21%** | 6.3% |

As an entry filter the swarm signal is worth **−0.1pp** on the median peak,
95% CI [−0.6, +0.4], and **−0.5 out of sample**. It does not find better
entries — the copies ride the attention the original earned and move just as
often.

What it avoids is worse endings, and it costs **14% of the book** to buy that.

Both halves are on the tooltip, so nobody has to take a note's word for which
one is true. It is deliberately **not a safety code**, so the control group
keeps buying a share of them: of everything shipped on 2026-09-21 this is the
exclusion that most needs to stay testable.

## The other question, answered

Same ticker on the **same** contract at different moments is not a scam and
not interesting — every token is re-observed once per sweep. The one case
worth a name is a token that goes quiet and comes back, and that is a token
resting, not a contract being relaunched. A contract's supply and mint
authority are fixed once it exists; nobody can "raise it again".

## Re-running this

```
python -m metic.study --db data/archive/<a run>.db --what tickers
```

See [[There is no treated database]].

## Related

- [[A one-sided tape is a manufactured move]] — the same family of trap
- [[What the moving averages actually say]]
