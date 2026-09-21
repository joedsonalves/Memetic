---
tags: [adr, control-group]
date: 2026-09-20
status: accepted
---

# ADR 004 — A share of refused tokens is traded on purpose

## Context

A filter cannot be judged from the trades it allowed, because there are no
trades on the tokens it rejected.

## Decision

`CONTROL_PCT` of refused tokens are traded anyway and tagged `control=1` with
the refusal reason kept.

- selection by **hash of the address**, so a token stays in its group across
  sweeps
- **safety refusals are never eligible** — honeypot, wash trading, rug ratio,
  drained liquidity
- control entries skip every **judgement** floor, including the depth check

## Consequences

- some money is spent on tokens the floor rejected, on purpose, as the price
  of knowing whether the floor is worth anything
- the answer so far is that it is not ([[The control group verdict]])

## Related

[[The control group verdict]]
