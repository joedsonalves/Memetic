---
tags: [trap, measurement, reporting]
date: 2026-09-21
---

# A compounded product of parallel entries

## What happened

The exit-rule table reported **2,637x compounded** beside a **+0.68% median**.
Joedson called it a bug before I did. He was right.

## The cause

`score()` multiplied every entry's multiple together, on the reasoning that a
ladder compounds. Within one token it does. But these entries run **in
parallel** — twenty live at once, each staking about 1 SOL out of a 100 SOL
bankroll.

Multiplying 250 of them describes a strategy that puts the **entire bankroll**
into one trade, waits for it, then puts all of it into the next. Nobody runs
that. It is not a description of anything that happened.

## The fix

Equal stake on every entry, results averaged — which is what the bot actually
does. The figure can be read directly as "per SOL staked" and **cannot be
carried by one row**.

## The related trap, found immediately after

Every trailing rule printed the identical **6.06%** whether it had closed 232
entries or 3. A rule that has not fired is **not being compared** — it is
being marked to the same open book as every other rule.

So `settled_pct` is kept apart, computed over the entries each rule really
closed, and the ranking runs on it.

## And the caveat on the caveat

`settled_pct` needs reading in both directions. **A wide trail only closes the
collapses** — its winners are still open — so its settled average is selected
against it. Neither column answers alone, and the tooltip says so.

## Related

- [[Never rank on a number one entry can carry]]
