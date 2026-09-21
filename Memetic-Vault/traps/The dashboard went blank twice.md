---
tags: [trap, dashboard]
date: 2026-09-20
---

# The dashboard went blank twice

## What happened

The page rendered nothing. No error visible, just white.

## The cause

A quote mismatch in the inline JavaScript. The whole `<script>` failed to
parse, so no renderer ran at all.

## The fix

Two tests, both cheap and both permanent:

1. **`node --check` on the extracted script** — catches a syntax error the
   moment it is introduced
2. **every `render*` function is called on load** — catches a renderer that
   exists but was never wired in, which is the silent version of the same bug

## Note on verification

When the browser extension times out (it did, three times in one session),
these two tests plus fetching the served HTML and grepping for the new column
names is a stronger verification than a screenshot anyway.
