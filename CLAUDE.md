# CLAUDE.md — working notes for Memetic

## What this is

A **day-trading** bot for Solana memecoins: many entries and exits per token
per day, compounding ladders, paper mode. See [`PRD.md`](PRD.md) for the
product and `Memetic-Vault/` for everything that was decided, measured, and
got broken along the way.

**Memetic is not MemeSol.** MemeSol copy-trades one or two hand-picked wallets
hunting 20k→2M moves over ~60-hour holds. Memetic is the fast market: in and
out. Advice that fits one is usually wrong for the other, and conflating them
has already caused one bad recommendation.

## Before touching anything

Open `Memetic-Vault/00 INDEX.md`, and **[[State of play]]** first if you are
resuming. `Memetic-Vault/traps/` in particular: every file in there is a
mistake that already happened and put a false number on the dashboard.

## Conventions in this repository

- **Language: English.** Commits, pull requests, code, comments, vault notes.
  (We talk in Portuguese; the repository does not.)
- **Commits in the first person**, as Joedson speaking — what I did and why,
  not a changelog line.
- **Commits here carry NO trailer.** No `Co-Authored-By`, no generated-with
  link, no session URL. He asked for this explicitly on 2026-09-20, and it is
  the one place the convention differs from MemeSol.
- **One pull request per change.** Branch → commit → pull request → merge,
  even for a one-line change. **Never commit to `main`.**
- **Nothing that governs money is a constant.** Every threshold is a setting,
  editable live in the dashboard, and `0` means the rule is off.
- **Import facts from MemeSol, never verdicts.** Its gates refuse "too fast to
  copy" and "too fast to be hunting big shots", which is a description of
  what this project wants. Its reject pile is closer to our shortlist than
  its shortlist is. See `Memetic-Vault/traps/`.

## Architecture

| file | job |
|---|---|
| `config.py` | paths, env, `RPC_URL`, dashboard port **8700** |
| `store.py` | sqlite3, no ORM. New columns go in `MIGRATIONS`, never by editing `SCHEMA` for a table that already exists in someone's database |
| `settings.py` | live settings; `Field` carries a per-field `step` so a spinner arrow does not move a priority fee by a whole SOL |
| `screen.py` | GMGN trending → `observe()`, `judge()`, `rates()`, `sweep()`. Rates are measured **between** observations because GMGN's fields are daily totals |
| `guard.py` | the floor. `check_open_ladder` is deliberately looser than `check_entry`: a held token needs to be *sellable*, not *attractive* |
| `depth.py` | trade depth from the chain: pool address (cached), signatures, **token-side** sizing |
| `prices.py` | Jupiter price v3, 50 mints/call. **One tick per block** |
| `ladder.py` | the compounding arithmetic, no I/O |
| `trail.py` | `Trail(entry, pct, peak)`; peak starts at entry so the trail is the stop-loss too |
| `paper.py` | the engine: `run_entries`, `run_exits`, `run_guards`, `pick_control` |
| `replay.py` | exit rules scored over recorded paths: `collapse`, `despike`, `switched_pool`, `signature`, `score` |
| `chain.py` | the **wallet** side of the RPC, where `depth.py` is the pool side. Exact sell fractions from `preTokenBalances` |
| `tags.py` | what GMGN's wallet tags mean **here**. `paper_hand` is a compliment and `diamond_hand` is not — the reverse of MemeSol |
| `wallets.py` | the targets and their standing: candidate → profiled → following, or rejected, always with the reason |
| `hunt.py` | finding our own day traders. Harvest is free (out of `depth.py`'s calls); profiling costs RPC and runs on a slow clock |
| `mimic.py` | `MODE=mimetic`: a target's buys become entry candidates. The floor still applies and the exits stay ours |
| `signals.py` | moving averages, volatility, slope — pure functions over ticks |
| `runner.py` | the cycle |
| `web.py` | the dashboard, `http.server`, no framework and no build step |

## Measurement rules that are not negotiable

1. **One ruler per trade.** The feed that prices the exit prices the entry. A
   token the exit feed cannot price is never entered.
2. **Bucket by the predictor, measure the outcome.** Never compare winners to
   losers — it finds differences that do not survive as predictions.
3. **Score entries by the token's potential, not by our result**, when judging
   an entry filter. Every result in the database came from the same trailing
   stop, which flattens everything.
4. **Every aggregate is shown beside the same aggregate without its largest
   contributor.** One entry can carry a compounded figure entirely.
5. **A rule that has not fired is not being compared.** Keep the settled
   average apart from the marked-to-market one.

## Money rules

1. `LIVE_TRADING` is off. Paper mode runs every decision identically and
   records it; only submission is skipped.
2. `MAX_DAILY_LOSS_SOL` is checked locally, before any call goes out.
3. Safety floors (honeypot, wash trading, rug ratio, drained liquidity) are
   never relaxed and are never eligible for the control group.

## Testing

`pytest -q` — 483 tests, about **2.5 seconds**. Every test encodes a real
mistake.

**If the suite takes noticeably longer, it is calling the network.** That has
happened twice. An autouse `offline` fixture stubs the price feed and
`paper.depth_of`; anything new that reaches out needs stubbing there too.

## Running it

Started **by hand**, never on boot:

- runner: `python -m metic.runner --loop`
- dashboard: `python -m metic.web` → http://127.0.0.1:8700
- `start.bat` refuses to launch a duplicate (netstat check)

Claude starts the processes; Joedson only refreshes the browser tab. MemeSol's
dashboard lives on 8600 — do not confuse them.

## Verifying the dashboard

The browser extension times out on this machine. `node --check` on the
extracted `<script>`, plus the test asserting every `render*` runs on load,
plus fetching the served HTML and grepping for the new column names, is a
stronger check than a screenshot anyway.
