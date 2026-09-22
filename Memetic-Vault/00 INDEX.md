# Memetic — the brain

Day-trading Solana memecoins: many entries and exits per token per day,
compounding ladders, paper mode. Sibling of **MemeSol**, which copy-trades one
or two hand-picked wallets hunting 20k→2M moves. **Different problems — do not
conflate them.**

> Resuming a session? Start at **[[State of play]]**.

## Strategy

- [[State of play]] — how it runs, the numbers, what is open
- [[Where the money actually is]] — the honest scoreboard and the three findings
- [[What we are going to try next]] — the roadmap, in expected-value order
- [[Mimetic mode]] — trading behind a day trader we found ourselves

## Measurements

- [[What separates a token with potential]] — the entry profile, from 972 entries
- [[The trail leaves money on the table]] — 7 tokens passed +200% after we left
- [[Trade depth read from the chain]] — costs, filter performance, scale
- [[The control group verdict]] — the floor is not separating anything
- [[A one-sided tape is a manufactured move]] — a token that only goes up is being walked up
- [[The entry filter, stacked and validated]] — +23.8pp out of sample, and what it hides
- [[One ticker, seventeen contracts]] — a farm cloning whatever is trending
- [[What the moving averages actually say]] — no entry trigger, two exclusions
- [[There is no treated database]] — how to refer to a run, and re-run any measurement
- [[Archiving a run]] — where the runs went, and what to check after a reset
- [[The public RPC is what blocks mimetic mode]] — 77% of a wallet read is refused

## Decisions

- [[ADR 001 - One feed prices both ends of a trade]]
- [[ADR 002 - The chain measures, the screener suggests]]
- [[ADR 003 - Exit rules are replayed, never A-B tested live]]
- [[ADR 004 - A share of refused tokens is traded on purpose]]
- [[ADR 005 - A run ends when the floor changes]]

## Rules

- [[One ruler per trade]]
- [[Never rank on a number one entry can carry]]
- [[Zero means the rule is off]]
- [[Features must be computable at the moment of entry]]

## Traps — every one of these cost real time or a wrong number on screen

- [[Two price sources invented 559,000 SOL]]
- [[A nine-second quote was 566,639x]]
- [[The liquidity field says which pool]]
- [[Polling faster than the feed only writes copies]]
- [[A compounded product of parallel entries]]
- [[Comparing winners to losers is the wrong direction]]
- [[Ten trades of fifty cents is not ten trades]]
- [[The logger killed the bot]]
- [[The test suite started calling the network]]
- [[The dashboard went blank twice]]
- [[The impressive number was how I counted]]
- [[MemeSol's shortlist is the wrong shortlist]]
- [[A throttled read looked exactly like a quiet wallet]]
- [[Version 1 transactions read as errors]]

## Sessions

- [[2026-09-21 - The day every big number turned out to be false]]
