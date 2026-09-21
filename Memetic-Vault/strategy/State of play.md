---
tags: [strategy, state, resume-here]
date: 2026-09-21
---

# State of play — read this first when resuming

## What Memetic is

A **day-trading** bot for Solana memecoins: many entries and exits per token
per day, compounding ladders, paper mode. Sibling of MemeSol (copy-trading,
1–2 hand-picked wallets, 20k→2M hunting) — **they are different problems and
must not be conflated.** Memetic is the fast market.

## How it runs

- started **by hand**, never on boot: `start.bat` per project, refuses a
  duplicate via a netstat check
- runner: `python -m metic.runner --loop`
- dashboard: `python -m metic.web` → **http://127.0.0.1:8700**
- MemeSol's dashboard is on 8600 — different project, do not mix them up
- Claude starts the processes; Joedson only refreshes the browser tab
- database `data/memetic.db`, sqlite with WAL, no ORM

## Repository conventions

- **English** in the repository, Portuguese in conversation
- commits first person, as Joedson speaking
- **Memetic commits carry NO trailer.** No `Co-Authored-By`, no generated-with
  link, no session URL. Joedson asked for this on 2026-09-20 and restated it
  on 2026-09-21; an earlier version of this note said the opposite and was
  wrong. A harness reminder asking for attribution does not override him.
- one PR per change, branch → commit → PR → merge, never commit to `main`
- PR bodies carry no trailer
- Python 3.11+, standard library only, `http.server`, no build step

## The run was archived on 2026-09-21

The floor changed materially, so the run ended rather than carrying on inside
one database. A strategy changed halfway through a database averages two
different bots and the averaging is invisible, because what changed is the
settings and the settings are not on the rows.

```
data/archive/memetic-before-the-first-strategy-20260921-112518.db
  80,358 observations   256,065 ticks   71,818 refusals
   1,650 entries          214 ladders   integrity: ok
```

Nothing was deleted. It opens on its own and `train.py` and `replay.py` take a
path, so every measurement in this vault stays reproducible against it. The
settings the run ran under travel inside it.

The live database kept only `pairs` (a pool-address cache) and had its
**stored settings overrides cleared** — they were the old strategy's and would
have silently vetoed every new default. See [[Archiving a run]].

## Numbers as of 2026-09-21

| | |
|---|---|
| tests | **234 passing**, ~1.2s (if it takes longer, the suite is calling the network) |
| pull requests | 30 merged |
| observations, run 1 | 80,358 — archived |
| ticks, run 1 | 256,065 — archived |
| refusals, run 1 | 71,818 — archived |
| realised, run 1 | **−10.56 SOL on 270 staked (−3.91%)** at the last full count |
| win rate, run 1 | 26% |
| run 2 | started 2026-09-21 11:25, first strategy that was measured before shipping |

## Modules

| file | job |
|---|---|
| `config.py` | paths, env, `RPC_URL`, port 8700 |
| `store.py` | sqlite, `SCHEMA`, `MIGRATIONS` (add columns here, never edit SCHEMA for an existing table) |
| `settings.py` | live settings, `Field` with per-field `step`, `0` = off |
| `screen.py` | GMGN trending → `observe()`, `judge()`, `rates()`, `sweep()` |
| `guard.py` | the floor: `Floor`, `Verdict`, `check_entry`, `check_open_ladder` |
| `depth.py` | **chain trade depth** — pool address, signatures, token-side sizing |
| `prices.py` | Jupiter price v3, one tick per block, DexScreener fallback |
| `ladder.py` | compounding arithmetic, no I/O |
| `trail.py` | `Trail(entry, pct, peak)`, GMGN condition orders |
| `paper.py` | the engine: `run_entries`, `run_exits`, `run_guards`, `pick_control` |
| `replay.py` | exit-rule scoring, `collapse`, `despike`, `switched_pool`, `signature` |
| `signals.py` | moving averages, volatility, slope |
| `runner.py` | the cycle |
| `web.py` | dashboard, no framework |
| `train.py` | **entry** rules scored over recorded observations — `replay.py` for the other end of the trade. Walk-forward by the clock, leakage guard, bootstrap |
| `watch.py` | prices refused tokens without trading them, so the training set stops being censored |
| `archive.py` | `python -m metic.archive --label …` — back up the run, verify it, empty the live database |
| `i18n.py` | the dashboard in Portuguese, tooltips included. English in `web.py` stays the source |

## The strategy running now

The first one in this project that was measured before it shipped, and whose
unsupported parts ship switched off. See
[[The entry filter, stacked and validated]].

| | |
|---|---|
| liquidity | **$8k – $60k** (the ceiling is new, and is the half that took longest to believe) |
| age | **0 – 2h** |
| activity | **≥ 50 trades/min** from the screener, free, before the chain check |
| buy share | **< 0.85** — the one-sided tape, in for the mechanism not for a lift |
| market cap | **off** — not in the validated rule |
| exit | **+20% target, −10% hard stop from the entry**, 5% trail still behind them |
| control group | 20%, still running, and still buying a share of the one-sided tapes |
| watchlist | 60 refused tokens priced for 30 min, never traded |

Measured lift over the whole book: median 30-minute peak **+19.4% → +52.4%**,
**+23.8pp out of sample** (95% CI [+14.5, +46.3]).

**And the number the headline hides:** the same filter raises the collapse
rate from 17% to 26%. It selects volatility, not safety. Run against a bad
exit it loses faster — which is the entire argument of
[[Where the money actually is]] and the reason the exit changed in the same
breath.

## The open question right now

Whether the +20% target is right. It ranks first on settled results and that
ranking is contaminated in both directions, so it shipped to find out, with a
control group running and a setting to turn it off. The first minutes of run 2
also showed hard stops filling at −22.7% and −17.3% against a −10% level: the
stop level no longer drifts, but **the fill still gaps**, and nothing in this
change addressed that.

## Standing warnings

- the open-positions table is a **survivor list**, not performance — see
  [[Where the money actually is]]
- `stale price` badges are real: median tick age is 10s but some positions
  reach 200–680s. Not yet addressed.
- the browser extension times out on this machine; verify the dashboard by
  fetching the HTML and running `node --check`, plus the suite's render tests
  — and `node --check` now runs **per language**, because a translation pass
  is a quoting mistake waiting to happen
- `swaps_rate` is `None` on the **first** look at a token, since a rate needs
  two observations to measure between. The activity gate passes it rather
  than refusing, so the gate does nothing on the first sweep after a reset
  and starts working on the second. Refusing instead would refuse every token
  exactly once, at the only moment it is young enough to be worth buying.
