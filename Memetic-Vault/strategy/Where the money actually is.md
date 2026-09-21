---
tags: [strategy, core]
date: 2026-09-21
---

# Where the money actually is

Everything measured so far points at one conclusion, and it is not the one I
expected when the bot was built.

## The scoreboard, honestly

```
realised total: -10.560 SOL on 270.0 SOL staked across 343 entries  (-3.91%)
343 exits, every single one by trailing stop
26% win rate, median closed trade -4.45%
```

**The system loses money.** The open book looks healthy — 73% positive,
median +3.35% — but that is selection: the trail closes losers in minutes and
leaves winners open, so any snapshot of open positions is a survivor list.
This misled Joedson three times in one day, and the dashboard is to blame for
it, not him.

## The three findings that matter

### 1. The exit is costing more than the entry

Of 290 closed entries with a clean post-exit path, **49 tokens went on to pass
+50%, 15 passed +100%, and 7 passed +200%** after our stop fired. Median left
on the table: **+14.8%**. Blueberry stopped us out eight times and ran to
+628%.

The 5% trail delivers −6.28% on the median loss and fills more than 5% below
its own stop on 21% of exits. And trail percentages between 5% and 15% are
indistinguishable at this feed resolution, because the exit price is wherever
the gap lands.

**A better entry filter cannot fix this.** It is the bigger of the two
problems.

### 2. Our floor selects against the profile that moves

| the floor says | the data says |
|---|---|
| liquidity ≥ $20k | $60k+ reaches +50% only **2%** of the time |
| age > 15 min | **0–10 min** old has the best median peak (+36.8%) |
| market cap ≥ $50k | $30k–$80k is the peak band; $80k+ falls off |

The control group agrees: tokens the floor **refused** performed slightly
better than the ones it approved, and the `liquidity_thin` refusals were the
only positive group in the set.

### 3. Trade depth is the one entry filter that measures something

Requiring 10 real trades in 10 seconds took the median 30-minute peak from
+21.2% to +34.4%. Nothing else in the screener's 40 fields does that. Holder
count, top-10 concentration, bundler rate, bot-degen rate, buy share — all
flat, in both directions.

## What this means for the design

**Memetic is a fast-market bot.** Enter young, busy, mid-cap tokens and take
the move. The evidence says the entry side should be *widened* toward younger
and thinner than the current floor allows, while the exit side stops giving
the whole move back.

The two changes have to happen together and be measured together, because a
wider entry with the current exit just loses faster.
