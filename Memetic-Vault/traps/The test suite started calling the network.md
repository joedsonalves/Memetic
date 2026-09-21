---
tags: [trap, testing]
date: 2026-09-21
---

# The test suite started calling the network

## What happened

The suite ran in **3.41s** instead of the usual 0.41s. Nothing had been added
that should be slow.

## The cause

Entries had just been changed to price themselves from the live feed
([[Two price sources invented 559,000 SOL]]). Every test that opened a
position now made a real HTTP call to Jupiter.

## Why it matters more than the seconds

A suite that quietly measures a third party is **measuring the wrong thing**.
It passes or fails on Jupiter's mood, it is flaky in exactly the situations
where you most need it to be trustworthy, and a rule it "verifies" was never
verified at all.

## The fix

An autouse `offline` fixture that stubs the price feed for every test. Tests
that want a specific price call `feed(monkeypatch, price)`.

## It happened again

Adding the chain depth check opened a **second** way out to the network that
the price stub did not cover — the suite went back to 20.8s. The fixture now
stubs `paper.depth_of` as well.

## The rule

**When the suite's runtime changes, find out why before looking at anything
else.** The clock is the cheapest integration test there is.
