---
tags: [trap, depth, measurement]
date: 2026-09-21
---

# Ten trades of fifty cents is not ten trades

## What happened

I shipped a depth filter that required **10 trades in 10 seconds** and
reported it as working. Joedson asked: *would you trust that if every one of
those ten trades was under a dollar?*

No. And that is exactly what some of these tokens are.

## Why the first sizing attempt read cents

Two separate mistakes, both giving plausible-looking wrong numbers:

**The signer's SOL delta.** A pool account carries transactions that are not
swaps at all — EMBER pays holders every fifteen minutes and every payment
lands there — and on those the delta is mostly the transaction fee. It read
$0.42, $0.01 and $0.00 on tokens plainly trading for more.

**The WSOL side.** Pump pools settle in **native SOL**, so the WSOL token
balance that does move belongs to a fee account. It read a $1,102 trade as
**$1.18**.

## What actually works

**The token side.** However a swap is routed, the pool's balance of the traded
token changes by exactly what was traded. Multiply by the price already in
hand. A transaction that does not move the token is not a swap and is skipped
rather than counted as zero.

Measured on BMW this way: **$1,102, $261, $128, $45, $0.58** — a real
distribution in the same token the SOL reading had priced at five cents.
Verified live afterwards: LEVERCAT, one swap, **$562.88**.

## The $0.58 next to the $1,102

That is the whole point. Ten of each give the same count. So the check asks
three questions now:

| gate | default | why |
|---|---|---|
| trades in window | ≥10 / 10s | the measured filter |
| **median** trade | ≥$20 | one whale must not vouch for a dead book |
| share under $5 | ≤60% | 100 trades in 10s can all be dust |

**The median, not the average.** Nine trades of $1 and one of $10,000 average
to $1,000.

## The throttle

The public node returns **429 on batched `getTransaction`** — 5 of 20 came
back. The batch is 12, and a window that could not be sized **passes** the
size rules rather than failing them: an unread window is not evidence about a
token. `DEPTH_REQUIRED` decides that explicitly for anyone who disagrees.
