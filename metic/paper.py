"""The engine: ladders, trailing stops and the guards, wired to real prices.

Paper and live differ in exactly one line - whether an order is submitted - so
everything here runs identically either way. A paper mode with its own rules
teaches nothing about what live mode will do, and this project's entire
purpose is to learn something before any money is at risk.

The order of a cycle is decided by what a delay costs:

1. **Price and exit first.** A trailing stop that is late costs the difference
   between the peak and the fall, and this strategy's whole claim is that the
   losses stay small.
2. **Then guard.** A token whose pool has drained should stop receiving
   entries before the next one is sized, not after.
3. **Then enter.** Being late to an entry costs one trade out of many.

**A stale price closes nothing.** A feed that stopped and a market that went
quiet produce the same unchanged number, and only one of them is a price
somebody would pay. Closing a position against the other is selling into a
quote that does not exist.
"""

from __future__ import annotations

import sqlite3
from typing import Any

import hashlib

from . import (depth, guard, hunt, ladder as ladder_mod, prices, screen,
               signals, store, trail)
from .errors import MeticError
from .ladder import Ladder, Rung


# --- turning rows into the objects that hold the rules ------------------

def load_ladder(conn: sqlite3.Connection, row: dict, s: Any) -> Ladder:
    """Rebuild a ladder and its rungs from storage.

    The arithmetic lives in `ladder.py` and nowhere else, so the engine works
    with the real object rather than re-deriving compounding from SQL - which
    is how two subtly different versions of the same rule end up in one
    codebase.
    """
    built = Ladder(
        token=row["token"],
        opening_stake=row["opening_stake"],
        max_rungs=int(row["max_rungs"] or 0),
        max_wins=int(row["max_wins"] or 0),
        max_losses=int(row["max_losses"] or 0),
        floor_pct=float(s.ladder_floor_pct or 0),
        max_stake=float(s.stake_max_sol or 0),
        rug_return_pct=float(s.rug_return_pct or 0),
        stopped=row["stopped"] or "",
        abandoned=row["abandoned"] or "",
    )
    for r in store.rows(conn, "SELECT * FROM rungs WHERE ladder_id = ? ORDER BY idx",
                        (row["id"],)):
        built.rungs.append(Rung(index=r["idx"], stake=r["stake"],
                                result=r["result"], fees=r["fees"],
                                reason=r["reason"]))
    return built


def save_ladder(conn: sqlite3.Connection, ladder_id: int, built: Ladder) -> None:
    store.update(conn, "ladders", {
        "next_stake": built.next_stake,
        "wins": built.wins,
        "losses": built.losses,
        "realized": built.realized,
        "fees_paid": built.fees_paid,
        "stopped": built.stopped,
        "abandoned": built.abandoned,
        "closed_at": store.now() if (built.stopped or built.abandoned) else None,
    }, "id = ?", (ladder_id,))


def event(conn: sqlite3.Connection, ladder_id: int, kind: str,
          detail: str = "", amount: float = 0.0) -> None:
    store.insert(conn, "ladder_events", {
        "ladder_id": ladder_id, "at": store.now(), "kind": kind,
        "detail": detail[:400], "amount": amount})


# --- opening ------------------------------------------------------------

def ensure_ladder(conn: sqlite3.Connection, s: Any, observation: dict,
                  control: str = "") -> dict | None:
    """The token's ladder for today, created if this is the first entry.

    One ladder per token per day, enforced by the schema rather than by
    remembering to check - a second ladder in the same token would compound
    two stakes in parallel and quietly double the exposure.
    """
    token = observation["token"]
    if store.is_abandoned(conn, token):
        return None

    existing = store.row(conn, "SELECT * FROM ladders WHERE token = ? AND day = ?",
                         (token, store.today()))
    if existing:
        return existing

    opening = effective_bankroll(conn, s) * float(s.stake_pct) / 100
    if s.stake_max_sol:
        opening = min(opening, float(s.stake_max_sol))
    if opening <= 0:
        return None

    copied_from = observation.get("_mimic") or ""
    ladder_id = store.insert(conn, "ladders", {
        "control": 1 if control else 0, "control_reason": control[:120],
        "source": "mimetic" if copied_from else "floor",
        "copied_from": copied_from,
        "token": token, "symbol": observation.get("symbol") or "",
        "day": store.today(), "opened_at": store.now(),
        "opening_stake": round(opening, 9), "next_stake": round(opening, 9),
        "max_rungs": int(s.max_entries_per_token or 0),
        "max_wins": int(s.max_wins_per_token or 0),
        "max_losses": int(s.max_losses_per_token or 0),
        "trail_pct": float(s.trail_pct or 0),
        "paper": 0 if s.live_trading else 1,
    })
    event(conn, ladder_id, "opened",
          f"{observation.get('symbol') or token[:8]} at "
          f"${observation.get('liquidity') or 0:,.0f} liquidity", opening)
    return store.row(conn, "SELECT * FROM ladders WHERE id = ?", (ladder_id,))


def open_rung(conn: sqlite3.Connection, s: Any, row: dict, price: float) -> int | None:
    """Commit the next entry at `price`. Returns the rung id, or None."""
    built = load_ladder(conn, row, s)
    if built.why_not() or price <= 0:
        return None

    rung = built.open()
    rung_id = store.insert(conn, "rungs", {
        "ladder_id": row["id"], "idx": rung.index, "stake": rung.stake,
        "entry_price": price, "qty": rung.stake / price,
        "opened_at": store.now(),
        # The peak starts at entry. That is what makes one trailing order also
        # the stop-loss, and starting it anywhere else breaks both jobs.
        "peak_price": price, "last_price": price, "priced_at": store.now(),
    })
    save_ladder(conn, row["id"], built)
    event(conn, row["id"], "entry",
          f"#{rung.index} staked {rung.stake:.6g} SOL at {price:.8g}", rung.stake)
    return rung_id


# --- pricing and exiting ------------------------------------------------

def open_rungs(conn: sqlite3.Connection) -> list[dict]:
    return store.rows(
        conn,
        "SELECT r.*, l.token, l.symbol, l.trail_pct, l.id AS lid "
        "FROM rungs r JOIN ladders l ON l.id = r.ladder_id "
        "WHERE r.result IS NULL")


def close_rung(conn: sqlite3.Connection, s: Any, rung_row: dict,
               price: float, reason: str, stop_price: float = 0.0) -> dict:
    """Settle an entry at `price` and compound the result into the ladder.

    `stop_price` is where the trail *should* have fired. Recording both is the
    point: the first live cycle exited at -9.15% on a 5% trail because the
    price gapped between polls, and a trail only bounds a loss as tightly as
    the feed refreshes. Guessing that gap later is impossible; measuring it now
    is one column.
    """
    ladder_row = store.row(conn, "SELECT * FROM ladders WHERE id = ?",
                           (rung_row["lid"],))
    built = load_ladder(conn, ladder_row, s)

    returned = rung_row["qty"] * price
    fees = rung_row["stake"] * float(s.fee_pct or 0) / 100
    built.close(returned=returned, fees=fees, reason=reason)
    settled = built.rungs[-1]

    gap = ((price - stop_price) / stop_price * 100) if stop_price else 0.0
    store.update(conn, "rungs", {
        "result": settled.result, "fees": fees, "exit_price": price,
        "closed_at": store.now(), "reason": reason,
        "last_price": price, "priced_at": store.now(),
        "stop_price": stop_price, "gap_pct": round(gap, 4),
    }, "id = ?", (rung_row["id"],))
    save_ladder(conn, ladder_row["id"], built)

    event(conn, ladder_row["id"], "exit",
          f"#{settled.index} {reason} at {price:.8g} -> {settled.result:.6g} SOL "
          f"({(settled.multiple - 1) * 100:+.2f}%)", settled.pnl)

    if built.abandoned:
        store.abandon_token(conn, ladder_row["token"], built.abandoned)
        event(conn, ladder_row["id"], "abandoned", built.abandoned)

    return {"rung": settled, "ladder": built}


#: A single tick that moves a position this far is not acted on until the next
#: tick agrees with it. The 15.8x SCAM quote lasted nine seconds and nobody
#: could have traded it; a trailing stop that believed it would have raised its
#: peak to a fantasy and then sold the position at a "loss" against it.
CONFIRM_RATIO = 3.0

#: How close the confirming tick must come to the suspect one to confirm it.
CONFIRM_TOLERANCE = 2.0


def confirmed(last: float, price: float, suspect: float) -> bool:
    """Should this price be acted on, or held for one pass?

    A violent move is real far more often than not, so this is not a filter on
    size - it is a filter on *evidence*. One tick is one reading; two readings
    that agree are a price. The cost is a single polling interval of delay on a
    genuine move, and a genuine move of this size is past every stop level
    anyway: the fill lands where the bid is, not where the stop was.

    The benefit is that a quote nobody could trade at never sets a peak and
    never closes a position. Both directions matter. A fake spike up inflates
    the peak, so the next normal tick reads as a collapse from it and sells a
    healthy position. A fake collapse books the loss directly.
    """
    if last <= 0 or price <= 0:
        return True
    if max(price / last, last / price) < CONFIRM_RATIO:
        return True            # ordinary movement, nothing to confirm
    if suspect <= 0:
        return False           # first sighting: hold, and wait for a second
    return max(price / suspect, suspect / price) <= CONFIRM_TOLERANCE


def run_exits(conn: sqlite3.Connection, s: Any) -> list[str]:
    """Price every open entry in one batch and close whatever triggered."""
    rungs = open_rungs(conn)
    if not rungs:
        return []

    ticks = prices.fetch({r["token"] for r in rungs})
    prices.save(conn, ticks.values())
    # Whatever it said, it answered. Recorded separately from the ticks so a
    # token nobody is trading is never mistaken for a feed that stopped.
    prices.note_seen(conn, ticks.values())
    done: list[str] = []

    for rung_row in rungs:
        tick = ticks.get(rung_row["token"])
        if tick is None:
            # No price this pass. Holding is the only honest answer - a
            # missing price is not a fall.
            continue

        # One tick is one reading. A move this violent waits for a second.
        if not confirmed(rung_row["last_price"] or 0, tick.price,
                         rung_row["suspect_price"] or 0):
            store.update(conn, "rungs", {"suspect_price": tick.price},
                         "id = ?", (rung_row["id"],))
            continue
        if rung_row["suspect_price"]:
            store.update(conn, "rungs", {"suspect_price": 0},
                         "id = ?", (rung_row["id"],))

        peak = max(rung_row["peak_price"] or 0, tick.price)
        store.update(conn, "rungs",
                     {"peak_price": peak, "last_price": tick.price,
                      "priced_at": tick.at}, "id = ?", (rung_row["id"],))

        # The target and the hard stop are measured from the ENTRY, and they
        # are checked before the trail because they are the tighter promise.
        # The trail's promise is not kept - it delivers -6.28% at the median
        # on a 5% rule and fills more than 5% below its own stop on 21% of
        # exits, because the price gaps between readings. A level measured
        # from a price that cannot move is the one thing here that does not
        # drift.
        entry_price = rung_row["entry_price"] or 0
        if entry_price > 0:
            move = (tick.price / entry_price - 1) * 100
            if s.take_profit_pct and move >= float(s.take_profit_pct):
                result = close_rung(conn, s, rung_row, tick.price,
                                    f"target +{float(s.take_profit_pct):g}%")
                done.append(f"{rung_row['symbol'] or rung_row['token'][:8]} "
                            f"#{rung_row['idx']} took profit at {tick.price:.8g} "
                            f"({(result['rung'].multiple - 1) * 100:+.2f}%)")
                continue
            if s.stop_pct and move <= -float(s.stop_pct):
                result = close_rung(conn, s, rung_row, tick.price,
                                    f"hard stop -{float(s.stop_pct):g}%",
                                    stop_price=entry_price * (1 - float(s.stop_pct) / 100))
                done.append(f"{rung_row['symbol'] or rung_row['token'][:8]} "
                            f"#{rung_row['idx']} hard stopped at {tick.price:.8g} "
                            f"({(result['rung'].multiple - 1) * 100:+.2f}%)")
                continue

        watcher = trail.Trail(entry=rung_row["entry_price"],
                              pct=float(rung_row["trail_pct"] or 0),
                              peak=peak)
        if watcher.pct and watcher.update(tick.price):
            result = close_rung(conn, s, rung_row, tick.price, "trailing stop",
                                stop_price=watcher.stop)
            done.append(f"{rung_row['symbol'] or rung_row['token'][:8]} "
                        f"#{rung_row['idx']} stopped at {tick.price:.8g} "
                        f"({(result['rung'].multiple - 1) * 100:+.2f}%)")
            continue

        # A token that has stopped trading is a position with no exit. The
        # trailing stop cannot fire, because firing needs a new price and no
        # new price is coming. CASH sat 2h53m on one block while the feed
        # answered instantly every time - the feed was fine, the token was
        # over. Holding it costs nothing but it also cannot end, so it ends
        # here, at the last price anyone actually paid.
        if s.max_quiet_min:
            quiet = prices.quiet_for(conn, rung_row["token"])
            if quiet >= 0 and quiet / 60 >= float(s.max_quiet_min):
                how_long = (f"{quiet}s" if quiet < 120 else f"{quiet // 60}min")
                why = f"stopped trading for {how_long}"
                result = close_rung(conn, s, rung_row, tick.price, why)
                name = rung_row["symbol"] or rung_row["token"][:8]
                line = (f"{name} #{rung_row['idx']} closed - no trade in "
                        f"{how_long} "
                        f"({(result['rung'].multiple - 1) * 100:+.2f}%)")
                # A token that stopped trading once is a token whose exit was
                # not available. Closing the entry alone is not enough: the
                # ladder re-enters the moment the token clears the floor
                # again, and it does clear it, because the floor reads the
                # screener's DAILY totals and a daily total does not go quiet.
                # So the token is blacklisted for the rest of the run.
                if s.abandon_when_quiet:
                    store.update(conn, "ladders",
                                 {"abandoned": why[:300], "closed_at": store.now()},
                                 "id = ?", (rung_row["ladder_id"],))
                    store.abandon_token(conn, rung_row["token"], why)
                    event(conn, rung_row["ladder_id"], "abandoned", why)
                    line += " - abandoned"
                done.append(line)
                continue

        if s.max_hold_min:
            age_min = (store.now() - rung_row["opened_at"]) / 60
            if age_min >= float(s.max_hold_min):
                result = close_rung(conn, s, rung_row, tick.price, "time stop")
                done.append(f"{rung_row['symbol'] or rung_row['token'][:8]} "
                            f"#{rung_row['idx']} timed out at {age_min:.0f}min "
                            f"({(result['rung'].multiple - 1) * 100:+.2f}%)")
    return done


# --- guarding running ladders -------------------------------------------

def run_guards(conn: sqlite3.Connection, s: Any, observed: dict[str, dict]) -> list[str]:
    """Stop or abandon ladders whose token has gone wrong.

    Runs on the screener's fresh observations, so it costs no extra call: the
    same hundred-token read that finds new candidates also re-checks every
    token already being traded.
    """
    floor = screen.floor_from(s)
    stopped: list[str] = []
    for row in store.rows(conn, "SELECT * FROM ladders WHERE closed_at IS NULL"):
        observation = observed.get(row["token"])
        if not observation:
            continue
        verdict = guard.check_open_ladder(observation, floor)
        if verdict.ok:
            continue
        if verdict.abandon:
            store.update(conn, "ladders", {"abandoned": verdict.detail[:300],
                                           "closed_at": store.now()},
                         "id = ?", (row["id"],))
            store.abandon_token(conn, row["token"], verdict.detail)
            event(conn, row["id"], "abandoned", verdict.detail)
            stopped.append(f"{row['symbol'] or row['token'][:8]}: {verdict.detail}")
    return stopped


# --- entering -----------------------------------------------------------

#: Profit on one settled entry, in SQL. **`result` is already net of fees** -
#: `Ladder.close` stores `returned - fees` - so nothing subtracts them again.
#:
#: It is a constant because it was written out by hand in four places across
#: two files, and two of them had `- fees` on the end. The dashboard then read
#: +8.09 SOL from one of them beside +4.90 from another, on the same rows, with
#: the 3.19 of fees sitting in the card between them. An expression that
#: decides money belongs in one place.
PNL_SQL = "(result - stake)"

#: The same thing where the rungs table is aliased `r`.
PNL_SQL_R = "(r.result - r.stake)"


def realized_all(conn: sqlite3.Connection) -> float:
    """Realised profit over everything, after fees.

    `result` is stored net - `Ladder.close` writes `returned - fees` - so the
    fee is already gone. This used to subtract it a second time, which put
    "Realised all" of +3.42 SOL on the dashboard beside "Realised today" of
    +4.68 on a book where every trade was from today, with the missing 1.26
    sitting in the fees card between them.

    It was not only a display error. `effective_bankroll` reads this, so every
    new ladder was being sized against a bankroll short by the entire fee
    bill, and the gap grows with every trade.
    """
    row = store.row(conn, f"SELECT COALESCE(SUM{PNL_SQL}, 0) AS total "
                          f"FROM rungs WHERE result IS NOT NULL")
    return (row or {}).get("total") or 0.0


def effective_bankroll(conn: sqlite3.Connection, s: Any) -> float:
    """The bankroll a new ladder is sized against.

    A ladder compounds *within* a token - each entry stakes what the last one
    returned. But the account has to compound too, or the two halves disagree:
    a token's third entry would grow while the first entry of the *next* token
    stayed pinned to the day-one figure forever.

    So the opening stake is measured against the starting bankroll plus
    everything realised since. Losses lower it exactly as wins raise it; a
    percentage that only ever grows is a ratchet, and a ratchet sizes up
    hardest right after the drawdown that should be sizing it down.
    """
    base = float(s.bankroll_sol or 0)
    if not s.compound_bankroll:
        return base
    return max(0.0, base + realized_all(conn))


def deployed(conn: sqlite3.Connection) -> float:
    row = store.row(conn, "SELECT COALESCE(SUM(stake), 0) AS total FROM rungs "
                          "WHERE result IS NULL")
    return (row or {}).get("total") or 0.0


def realized_today(conn: sqlite3.Connection) -> float:
    """Today's realised profit, after fees - the same arithmetic as
    `realized_all`, over a day rather than over everything.

    It used to read `ladders.realized`, a stored column. That column was
    right, but it is a total written at save time, and the figure beside it
    was computed from the rungs - so the two could drift apart and did. Both
    are computed the same way now, from the same rows, and neither subtracts
    the fee a second time.
    """
    row = store.row(conn,
                    f"SELECT COALESCE(SUM{PNL_SQL_R}, 0) AS total "
                    f"FROM rungs r JOIN ladders l ON l.id = r.ladder_id "
                    f"WHERE r.result IS NOT NULL AND l.day = ?", (store.today(),))
    return (row or {}).get("total") or 0.0


def pick_control(refused: list[dict], s: Any) -> list[dict]:
    """Which refused tokens to trade anyway, as a control.

    Chosen by a hash of the address rather than at random, so the same token
    lands in the same group every time it is seen. A token that drifts between
    groups from one sweep to the next would make the comparison meaningless
    while looking perfectly reasonable.

    Safety refusals are never eligible. A control group exists to test the
    *judgement* floors - liquidity, market cap, age - and buying a known
    honeypot for science is not science.
    """
    share = float(s.control_pct or 0)
    if share <= 0:
        return []
    out = []
    for observation in refused:
        code = observation.get("_code", "")
        if s.control_safety and screen.is_safety(code):
            continue
        # Stable across sweeps: the address decides, not the clock.
        bucket = int(hashlib.sha1(observation["token"].encode()).hexdigest()[:8], 16) % 100
        if bucket < share:
            out.append({**observation, "_control": code or "refused"})
    return out


def depth_of(conn: sqlite3.Connection, s: Any, token: str,
             price: float = 0.0) -> tuple[bool, str]:
    """The chain check, wrapped so it can never stop a cycle.

    An unreachable node is not evidence about a token. What happens then is
    `DEPTH_REQUIRED`'s decision, made explicitly, rather than an exception
    deciding it by accident.
    """
    try:
        measured = depth.measure(conn, token, int(s.depth_window_sec or 10),
                                 token_price=price)
    except (MeticError, OSError):
        measured = None

    # The transactions are already in hand and they say who made each swap.
    # Anyone trading a token that got this far is trading our market, so the
    # candidate wallets for mimetic mode cost nothing here - no extra call
    # and no extra wait. Wrapped, because collecting research must never be
    # the reason an entry check fails.
    if measured and s.hunt_from_pools:
        try:
            hunt.from_pool(conn, measured.traders)
        except sqlite3.Error:
            pass

    return depth.verdict(measured, s)


def shape_of(conn: sqlite3.Connection, s: Any, token: str) -> tuple[bool, str]:
    """What the token's own price history says about entering right now.

    The moving averages did not find a way in. Bucketed by every feature they
    offer - the ratio between a fast and a slow mean, the slope, the distance
    from the mean, the volatility - the picture is the same U shape around
    "nothing is happening", and both tails raise the peak and the collapse
    rate together. Weighted so that each token counts once rather than once
    per overlapping decision point, the best combination lifted the median
    peak by -0.3pp and failed its out-of-sample split.

    What they do say, clearly, is what to avoid. A fast mean far above a slow
    one *with* a steep slope under it is a blow-off top: those moments reach
    +50% as often as any other and then end at -46.7%, with half of them
    collapsing below -50%. Same upside, ruinous downside.

    Absent history is not evidence. A token nobody has priced yet passes,
    which is the same rule the depth check and the activity gate follow - and
    it matters more here, because a token's first entry never has history and
    refusing it would refuse every ladder's opening rung.
    """
    if not (s.blowoff_ratio and s.blowoff_slope_pct) and not s.dead_zone_vol_pct:
        return True, ""
    history = prices.history(conn, token, limit=400)
    if len(history) < 12:
        return True, "no history yet"
    fast = signals.mean(history, 60)
    slow = signals.mean(history, 300)
    if not fast or not slow or slow <= 0:
        return True, "not enough history"
    ratio = fast / slow
    slope = signals.slope_pct_per_min(history, 300) or 0.0

    if s.blowoff_ratio and s.blowoff_slope_pct:
        if ratio >= float(s.blowoff_ratio) and slope >= float(s.blowoff_slope_pct):
            return False, (f"blow-off: 60s mean {ratio:.2f}x the 300s mean, "
                           f"rising {slope:.1f}%/min")

    if s.dead_zone_vol_pct:
        vol = signals.volatility_pct(history, 60)
        if vol is not None and 0.97 <= ratio < 1.03 and vol < float(s.dead_zone_vol_pct):
            return False, (f"dead: the two means are {ratio:.3f} apart and the "
                           f"last minute ranged {vol:.1f}%")
    return True, ""


def run_entries(conn: sqlite3.Connection, s: Any,
                candidates: list[dict]) -> list[str]:
    """Open what the floor allows, inside the day's limits."""
    opened: list[str] = []

    loss = realized_today(conn)
    if s.max_daily_loss_sol and loss <= -abs(float(s.max_daily_loss_sol)):
        return [f"daily loss limit reached ({loss:+.4g} SOL) - no more entries"]

    live_ladders = store.rows(
        conn, "SELECT token FROM ladders WHERE closed_at IS NULL AND day = ?",
        (store.today(),))
    open_tokens = {r["token"] for r in live_ladders}

    # One batched call for every candidate, from the exit feed. Fifty mints
    # per request, so a hundred candidates is two calls and no token is ever
    # entered at a price the stop will not recognise.
    priced: dict = {}
    if candidates:
        try:
            priced = prices.fetch(c["token"] for c in candidates)
            prices.save(conn, priced.values())
            prices.note_seen(conn, priced.values())
        except MeticError:
            return ["the price feed is unreachable - no entries this pass"]

    for observation in candidates:
        if (s.max_open_tokens and len(open_tokens) >= int(s.max_open_tokens)
                and observation["token"] not in open_tokens):
            break

        # How busy is it *right now*? Read from the chain, after the cheap
        # floors have already thinned the list, because this costs two calls
        # per token and the screener's rates cost none. A control entry skips
        # it along with every other judgement floor.
        # What the token's own chart says. Only an exclusion - the moving
        # averages found nothing worth entering ON, and plenty worth staying
        # away from. Skipped for control entries like every judgement floor.
        if not observation.get("_control"):
            ok, why = shape_of(conn, s, observation["token"])
            if not ok:
                store.refuse(conn, "bad_shape", token=observation["token"],
                             symbol=observation.get("symbol", ""), detail=why)
                continue

        if s.depth_check and not observation.get("_control"):
            tick = priced.get(observation["token"])
            ok, why = depth_of(conn, s, observation["token"],
                               price=tick.price if tick else 0.0)
            if not ok:
                store.refuse(conn, "thin_trading", token=observation["token"],
                             symbol=observation.get("symbol") or "", detail=why)
                continue

        row = ensure_ladder(conn, s, observation,
                            control=observation.get("_control", ""))
        if not row:
            continue
        built = load_ladder(conn, row, s)
        if built.why_not():
            continue

        # The entry price MUST come from the same feed that will price the
        # exit. It did not, and that single mismatch invented a fortune: the
        # screener's price comes from GMGN, the trailing stop reads Jupiter,
        # and on 14 of 40 tokens those two disagree by more than 1.5x - FCAT
        # by 31x. Every one of those gaps was booked as profit and then
        # compounded into the next stake.
        #
        # Two rulers cannot measure one trade.
        tick = priced.get(observation["token"]) if priced else None
        price = tick.price if tick else 0
        if not price:
            store.refuse(conn, "no_price", token=observation["token"],
                         detail="the price feed had nothing for it")
            continue

        rung_id = open_rung(conn, s, row, float(price))
        if rung_id:
            open_tokens.add(observation["token"])
            opened.append(f"{observation.get('symbol') or observation['token'][:8]} "
                          f"#{built.rungs_closed + 1} at {float(price):.8g} "
                          f"staking {built.next_stake:.6g} SOL")
    return opened


def cycle(conn: sqlite3.Connection, s: Any, candidates: list[dict] | None = None,
          observed: dict[str, dict] | None = None) -> dict:
    """One pass, in the order a delay costs the most."""
    exits = run_exits(conn, s)
    guards = run_guards(conn, s, observed or {})
    entries = run_entries(conn, s, candidates or [])
    return {"exits": exits, "guards": guards, "entries": entries}
