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

## Numbers as of 2026-09-21

| | |
|---|---|
| tests | **148 passing**, ~0.5s (if it takes longer, the suite is calling the network) |
| pull requests | 22 merged |
| observations recorded | ~49,000 |
| ticks recorded | ~226,000 |
| refusals recorded | ~42,000 |
| realised | **−10.56 SOL on 270 staked (−3.91%)** |
| win rate | 26% |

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

## The open question right now

Joedson asked to re-aim the entry filter at the measured profile
([[What separates a token with potential]]) and run it against the control
group. That is [[What we are going to try next]] item 1, agreed in principle,
not yet built.

## Standing warnings

- the open-positions table is a **survivor list**, not performance — see
  [[Where the money actually is]]
- `stale price` badges are real: median tick age is 10s but some positions
  reach 200–680s. Not yet addressed.
- the browser extension times out on this machine; verify the dashboard by
  fetching the HTML and running `node --check`, plus the suite's render tests
