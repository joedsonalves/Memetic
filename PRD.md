# Memetic — Product Requirements Document

**Status:** draft v1 · **Owner:** Joedson Alves · **Written:** 2026-09-20
**Chain:** Solana · **Discipline:** day trading — many entries and exits per token, per day

---

## 1. What this is, and how it differs from MemeSol

MemeSol follows one or two proven wallets into a position and holds. Its whole
thesis is *delegate the decision*, and its average target holds for sixty
hours.

**Memetic is the opposite discipline.** Many small entries and exits, in many
tokens, on the same day, each one governed by a trailing stop rather than by a
view. It does not need to be right about where a token is going; it needs the
losses to be small, the winners to run a little, and the arithmetic to compound.

| | MemeSol | Memetic |
|---|---|---|
| Holding period | days | minutes |
| Entries per token | one | **many, in a ladder** |
| Exit | stop-win arms a 30% trail | **a 5% trailing stop, from the first tick** |
| Tokens at once | 6 | **wide — dozens** |
| What it delegates | the decision | nothing, or a day trader's timing |
| GMGN is used for | watching and judging | **sending orders, and almost nothing else** |

The second project exists because the first one's answers do not transfer. A
60-hour holder's edge is patience; a day trader's edge is the distribution of
small outcomes, and the only way to find out which token distributions are
worth trading is to record them.

## 2. The thing this project is actually for

> **Build the database that tells me which tokens are worth day trading.**

Everything else is in service of that. The bot trades on paper, wide and
indiscriminately within a safety floor, and records *everything* about every
token at every moment — liquidity, market cap, age, the shape of its price, and
what the trade did. After enough of that, the filters stop being guesses.

So v1 deliberately does **not** try to be selective. It tries to be
**well-instrumented**.

## 3. The trailing stop, and why one order does two jobs

A trailing stop at 5% tracks the highest price seen since entry and sells when
the price falls 5% below that peak. Because the peak starts at the entry price,
**one order is both the stop-loss and the profit protection**:

| what happens | where the peak is | where it sells | result |
|---|---|---|---|
| price never rises | entry | entry − 5% | **−5%** — it is a stop-loss |
| price runs to +15% | +15% | peak × 0.95 | **+9.25%** — it protects the gain |
| price runs to +40% | +40% | peak × 0.95 | **+33%** |

One correction to how this is usually described: at a +15% peak the exit is
**+9.25%**, not +10%. The 5% is taken off the *peak* (115 × 0.95 = 109.25), not
off the entry. The difference grows with the size of the move and it matters
for the arithmetic below.

GMGN implements this natively as `loss_stop_trace` with `drawdown_rate: "5"`,
attached to the buy. **It is one sub-order, not two**, and it is attached to the
buy request rather than sent separately.

## 4. Compounding, per token

The stake is a percentage of the bankroll, and **each token's ladder compounds
on its own result**.

With 100 SOL and a 1% stake, a token's first entry is 1 SOL. Every entry after
that uses what the previous one returned:

| entry | stake | result at +5% |
|---|---|---|
| 1 | 1.000 | 1.050 |
| 2 | 1.050 | 1.102 |
| 3 | 1.102 | 1.158 |
| … | | |
| 10 | 1.551 | **1.628** |

Ten entries at +5% compounding return **1.628 SOL** from 1.000, before fees.
A loss works the same way in reverse: a −5% first entry leaves 0.95, and the
next entry in that token is 0.95.

| # | Requirement |
|---|---|
| C1 | The stake is `STAKE_PCT` of the bankroll for a token's **first** entry. |
| C2 | Every subsequent entry in the same token, the same day, stakes **what the previous entry returned**. |
| C3 | A ladder is capped by `MAX_ENTRIES_PER_TOKEN` (default 15), by `MAX_WINS_PER_TOKEN`, and by `STAKE_MAX_SOL`. Whichever binds first ends it. |
| C3a | **Entries and wins are different caps and both exist.** Fifteen entries is a budget that losses spend; fifteen wins is a target they do not. Measured on alternating ±5%, a wins cap sits in a token roughly twice as long — 29 entries against 15 — so the choice changes exposure, not just bookkeeping. |
| C4 | **Fees are charged against the ladder, not hidden.** At a 5% target, gas and slippage are a large share of the result, and a compounding model that ignores them is a model that always works. |
| C5 | A ladder that falls below `LADDER_FLOOR_PCT` of its starting stake stops. Compounding downward forever is how a bankroll dies quietly. |

### 4.1 Abandoning a token

Stopping and abandoning are different states and are stored separately: a
ladder that used its entries is finished for **today**; an abandoned token is
one this bot should not touch again. Abandoning opens nothing new — it does
**not** walk away from an entry already in the market, which stays the trailing
stop's problem.

| # | Requirement |
|---|---|
| A1 | **A total loss abandons the token.** With a 5% trailing stop a losing entry returns about 95% of its stake; one that returns almost nothing means *the stop never executed*, and the only thing that stops a stop is a token that cannot be sold. Any entry returning less than `RUG_RETURN_PCT` (default 50%) of its stake abandons the token by that arithmetic alone — no separate scam detector needed. |
| A2 | **Liquidity collapse abandons the token.** Checked before *every* entry, not once at the start: a token that cleared $20k an hour ago is not a token that clears it now. |
| A3 | The entry floor and the abandon floor are **different numbers** (`MIN_LIQUIDITY_USD` and half of it). One number for both abandons and re-enters a token hovering at the boundary, repeatedly. |
| A4 | A ladder already running is judged more loosely than a new entry: it needs the token to be **sellable**, not attractive. A market cap slipping under a line is no reason to throw away a live position. |

## 5. Choosing tokens

### 5.1 The floor (v1, deliberately crude)

| Gate | Default | Why |
|---|---|---|
| `MIN_LIQUIDITY_USD` | 20,000 | Observed: under ~4k is almost always a scam. 20k is a wide margin above that, and thin liquidity means the exit costs more than the edge. |
| `MIN_MARKET_CAP_USD` | 50,000 | Below this the book cannot absorb a ladder. |
| `MIN_AGE_MIN` | 15 | A token under fifteen minutes old has no price history to trail against, and its first minutes are the launch sniper's game, not a day trader's. |
| `MAX_AGE_HOURS` | 0 (off) | Later, if the data says freshness matters. |
| Safety | honeypot / rug ratio | Unknown is not a pass. A honeypot abandons rather than merely refusing. |
| `ABANDON_LIQUIDITY_PCT` | 50 | Half the entry floor. Below it the ladder is abandoned, not paused. |

**These numbers are hypotheses, not knowledge.** They are settings, they are
recorded with every trade, and the point of phase 2 is to replace them with
measured ones.

### 5.2 What gets recorded, always

For every candidate at every observation — traded or not:

liquidity, market cap, age, holder count, price, volume by window, buy/sell
counts by window, launchpad, top-holder concentration, honeypot and rug
fields, and the timestamp. **Rejected candidates are recorded too**, because
"what did my filters cost me" cannot be answered from the winners alone.

## 6. The two modes

### `manual` — trade the floor

Any token that clears §5.1 becomes tradeable. The bot opens a ladder of up to
`MAX_ENTRIES_PER_TOKEN` entries, each with its own 5% trailing stop, spreading
the bankroll across as many tokens as clear the floor at once. **The leaf is
deliberately wide in v1** — a narrow filter produces a small sample, and a
small sample is exactly what this project cannot afford yet.

### `mimetic` — trade behind a day trader

The bot identifies wallets whose on-chain behaviour *is* day trading — many
buys and sells in the same token on the same day, short holds, repeated — and
copies their entries. This is MemeSol's mirror logic pointed at a different
species of wallet, and it reuses the same exact-fraction machinery.

| # | Requirement |
|---|---|
| M1 | A day trader is identified from the chain: ≥ `DT_MIN_ROUNDTRIPS` complete buy→sell cycles in ≤ `DT_WINDOW_HOURS`, median hold under `DT_MAX_HOLD_MIN`. |
| M2 | Its tokens must still clear the §5.1 floor. Copying someone into a scam is still buying a scam. |
| M3 | The exits stay mine. Even here, the 5% trail runs — a day trader's exit is a signal, not an instruction. |

## 7. Where the data comes from, and why

**The chain is for watching. GMGN is for trading.** MemeSol learned this the
expensive way: polling GMGN per wallet is 180 calls an hour each, and its
limiter bans an IP for five minutes at a time.

| Need | Source | Cost |
|---|---|---|
| Did a wallet just trade? | Solana RPC `getSignaturesForAddress` | free, ~570ms |
| What exactly did it trade, and what fraction? | RPC `getTransaction` | free, **exact balances** |
| Token liquidity / market cap / age / safety | GMGN `token info` | rate-limited, cached hard |
| **Sending a buy with its trailing stop** | GMGN `swap --condition-orders` | **one request per token** |
| Deeper safety when it will not slow a trade | MemeOmega's sources and gate | separate budget |

### The request question, answered

- **One `swap` request buys one token and carries its trailing stop with it.**
  `--condition-orders` attaches up to 10 sub-orders to the buy, so the TSL
  costs no extra request.
- **`multi-swap` is one request for one token across up to 100 wallets** — it
  batches wallets, not tokens.
- **There is no way to buy 15 different tokens in one request.** Fifteen tokens
  is fifteen requests. The TSL does not double that.

So GMGN's rate limit is spent almost entirely on orders, which is the one thing
it cannot be replaced for.

### Second-by-second

Polling `getSignaturesForAddress` costs one call per wallet per pass at roughly
570ms on the public endpoint — fine for a handful of wallets at a few seconds
apart, **not** fine for second-by-second across dozens. Truly instant needs the
RPC **WebSocket** (`logsSubscribe`), which is push rather than poll and costs
one connection regardless of how many wallets are watched.

That is the right answer for this project and it carries a cost worth stating
plainly: the standard library has no WebSocket client, so it is either a
dependency or about 150 lines of framing code. **Decided in phase 2, measured
rather than assumed** — v1 polls, and records its own lag so the decision is
made against a number.

## 8. Safety

| # | Requirement |
|---|---|
| S1 | `LIVE_TRADING` off by default, and a second environment lock, as in MemeSol. |
| S2 | Paper mode runs every decision identically and records it; only submission is skipped. |
| S3 | A daily loss limit that stops the bot, not just a per-trade stop. Many small losses is the failure mode of this strategy, and no single stop can see it. |
| S4 | Nothing is a position until the order is `confirmed`. |
| S5 | The dashboard binds to localhost. |

## 9. Phases

| Phase | Contents |
|---|---|
| **0 — Foundations** | Config, storage, settings, RPC reader, GMGN order builder with the TSL |
| **1 — The recorder** | Token screening, full observation recording, paper ladders, the dashboard |
| **2 — The study** | What the recorded data says about liquidity, market cap, age and time of day. Replace the guessed floors. Decide poll vs WebSocket on the measured lag. |
| **3 — Mimetic** | Day-trader detection from the chain, copying entries |
| **4 — Live** | Real orders, one request per token, TSL attached |

## 10. Open questions

1. Does a 5% trail even survive memecoin noise? It may stop out constantly on
   ordinary spread. **Phase 1 answers this with the paper record**, and the
   trail percentage is a setting from day one for exactly that reason.
2. How much of a 5% target does friction eat? Gas plus slippage on a small
   ticket could be most of it. Recorded per trade from the start.
3. Is fifteen entries in one token a ladder or a slow way to lose fifteen
   times? Measured per token, per day.
4. Does the token's *age* matter more than its liquidity? The floors are
   guesses and the data will say.
