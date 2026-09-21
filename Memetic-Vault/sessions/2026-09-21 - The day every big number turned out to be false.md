---
tags: [session]
date: 2026-09-21
---

# 2026-09-21 — The day every big number turned out to be false

A long session, almost entirely spent discovering that measurements I had
shipped were wrong. Joedson caught most of them, and his corrections were
sharper than my analyses.

## The sequence

1. **559,288 SOL** in the bankroll. Two feeds pricing one trade. Trade book
   deleted, research preserved, PR #14.
2. **566,639x** in the exit-rule table. One token, three entries, a nine-second
   quote. PR #15.
3. **Blocks arrive out of order** — `!=` was not enough, `<=` was. PR #16.
4. **The live path had the same hole the replay just lost** — a fake spike up
   inflates the trailing peak and the next ordinary tick sells a healthy
   position. A violent tick now waits for a second. PR #17.
5. Joedson: *"quem me garante que aqueles 500% não eram reais?"* — I had
   asserted it without checking. Built the **path signature** so the dashboard
   answers instead of me. PR #18.
6. Joedson pushed back on my explanation of the SCAM token. He was right: it
   is **pool switching**, visible in the liquidity field, and two more bugs
   fell out — the despike base and the compounded product. PR #19.
7. Joedson: *"não me parece plausível que nenhuma tenha passado de 200%"* — he
   was asking about the distribution and I answered about profit. The real
   answer: **7 did, and we were stopped out of all of them.** PR #20.
8. He asked for a depth filter. Measured his thresholds first: activity yes,
   30-in-10s no, size inverted. PR #21.
9. He asked: *"e se essas 10 negociações forem de menos de 1 dólar?"* —
   correct, and it exposed that my sizing read the wrong side of the
   transaction. PR #22.

## What I got wrong, listed so it is not repeated

- described a nine-second spike from one entry's window without looking at
  the whole token
- asserted the 500% figures were fake without checking (they are not in the
  database at all — unverifiable either way)
- claimed take-profit beat trailing 8.8x to 1.6x; the gap was pool readings
  and the ranking inverts once they are removed
- compared winners to losers instead of bucketing by the predictor
- answered a question about distribution with an answer about profit
- shipped a trade-count gate and called it sufficient

## What held up

Every fix was measured before and after, every one shipped with tests that
encode the specific mistake, and the research data — 49k observations, 226k
ticks, 42k refusals — was never touched by any of the corrections.
