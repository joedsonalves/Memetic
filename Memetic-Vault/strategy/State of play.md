---
tags: [strategy, state, resume-here]
date: 2026-09-22
---

# State of play — read this first when resuming

## What Memetic is

A **day-trading** bot for Solana memecoins: many entries and exits per token
per day, compounding ladders, paper mode. Sibling of MemeSol (copy-trading,
1–2 hand-picked wallets, 20k→2M hunting) — **they are different problems and
must not be conflated.** Memetic is the fast market.

Since 2026-09-22 it copy-trades too, and that is **not** the same thing
MemeSol does: it finds its own wallets, and the ones it wants are the ones
MemeSol's gates throw away. See [[Mimetic mode]] and
[[MemeSol's shortlist is the wrong shortlist]].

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

## Run 5 started 2026-09-22 16:24, in mimetic mode

The floor changed materially — the bot no longer picks its own tokens — so
the run ended rather than carrying on inside one database. See
[[Archiving a run]] and [[Mimetic mode]].

```
data/archive/memetic-before-mimetic-mode-20260922-162448.db
  22,684 observations   38,053 ticks   21,269 refusals
     306 ladders           715 rungs   integrity: ok
```

**The run numbering in this note was three runs out of date** until today. The
archive directory is the source of truth and it holds four files, one per run
that has ended:

| archive | ended |
|---|---|
| `before-the-first-strategy-20260921-112518` | run 1 |
| `run2-clean-collection-20260921-174213` | run 2 |
| `run3-first-measured-strategy-20260922-045445` | run 3 |
| `before-mimetic-mode-20260922-162448` | run 4 |

Nothing was deleted. Each opens on its own and `train.py` and `replay.py`
take a path, so every measurement in this vault stays reproducible.

The live database kept `pairs`, and `targets` was **stripped back to the
addresses**: the wallets survive a reset because finding one costs days of
watching, and every judgement about them does not, because it was made under
the previous rule. Stored settings overrides were cleared as always — run 4's
`STAKE_PCT=5.0` and `MAX_LOSSES_PER_TOKEN=1` are gone, and run 5 runs on
whatever `settings.py` ships.

## Numbers as of 2026-09-22

| | |
|---|---|
| tests | **499 passing**, ~2.5s (if it takes longer, the suite is calling the network) |
| pull requests | 38 merged |
| mode | **mimetic** |
| candidate wallets | 1,490 — 1,420 waiting, 70 refused on their tags alone |
| profiled wallets | **0** — see the blocker below |
| realised, run 4 | archived |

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
| `chain.py` | the **wallet** side of the RPC, where `depth.py` is the pool side. Exact sell fractions off `preTokenBalances`, batched |
| `tags.py` | what GMGN's wallet tags mean *here*. `paper_hand` good, `diamond_hand` bad — the reverse of MemeSol |
| `wallets.py` | the targets and their standing, the trade ledger, `lag_sec` |
| `hunt.py` | finding our own day traders: free harvest out of `depth.py`, profiling on a slow clock, `round_trips`, `profile`, `judge` |
| `mimic.py` | `MODE=mimetic`: `follow_the_best`, `drop_the_quiet`, `poll`, `candidates` |

## The strategy running now

**Mimetic.** The bot does not pick its own tokens any more: it copies the
entries of day traders it finds on the chain, the floor still refuses what it
would refuse, and the exits are still ours. [[Mimetic mode]] has the whole
shape; the short version:

| | |
|---|---|
| who is copied | wallets with ≥ 6 complete buy→sell cycles, median hold ≤ 60 min |
| roster | up to 5, promoted automatically, dropped after 90 min of silence |
| ranked by | `edge` — the median round trip times round trips per hour |
| what is copied | the **entry only** |
| the floor | unchanged, and still applies to every copied buy |
| the exit | unchanged: +20% target, −10% hard stop, 5% trail behind them |
| control group | 20% — and here it asks whether the floor adds anything *on top of a wallet that already wins* |

The floors that could not be measured before shipping ship **off**:
`DT_MIN_MEDIAN_PCT` and `DT_MIN_WIN_RATE`. Same discipline as the entry
filter. The win-rate one should stay off until measured — a high win rate is
what taking tiny profits and holding losers looks like.

## What is blocking it right now

**[[The public RPC is what blocks mimetic mode]].** `getTransaction` refuses
77% of a wallet read at 60 signatures and 100% at 100, all of it per-item
429s inside an HTTP 200. Profiling a wallet needs *both* ends of a round
trip, so losing 77% of transactions loses almost every round trip rather than
77% of them.

The code now declines to decide rather than deciding wrongly — see
[[A throttled read looked exactly like a quiet wallet]], which is the same
bug before it was caught. That is the right failure and it is still a
failure: **0 wallets profiled, and the roster will stay empty until
`METIC_RPC` points at a paid endpoint.**

Collecting candidates and polling a followed wallet are both fine. It is
profiling specifically that is starved.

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
- **a vendor's HTTP 200 is not a success.** The RPC puts per-item 429s inside
  a well-formed array, and reading one as an empty answer is what made a busy
  wallet look idle. Anything new that batches calls has to count what it
  could not read and return that count, not swallow it
- **mimetic entries are judged against the screener's last look at the token**,
  not against a fresh one. Watch `no_recent_look` in the refusals: if it
  dominates, the screener is too narrow and that count is the evidence for
  widening it. The reasoning is in `mimic.py`'s docstring
- **a wallet is followed because it looked good**, so its own scoreboard is
  the place rule 4 matters most. Realised is always shown beside realised
  without its best entry, and they should be read together or not at all
