"""The cycle, ordered by what a delay costs.

    price + exit  ->  guard  ->  screen  ->  enter

An exit that is late costs the difference between a peak and a fall, and this
strategy's entire claim is that the losses stay small - so pricing runs first,
every pass, and nothing is allowed to delay it. An entry that is late costs one
trade out of hundreds.

Screening is on its own slower clock because it is a GMGN call and the only one
in the loop; pricing is Jupiter, which is free and fast enough to run every
pass. That split is the reason dozens of positions are affordable at all.

    python -m metic.runner --once
    python -m metic.runner --loop
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from typing import Any

from . import (config, gmgn, hunt, mimic, paper, prices, screen, settings,
               store, wallets, watch)
from .errors import MeticError, RateLimited

#: In-process scheduling, not history - the database has no business knowing
#: when a timer last fired.
_last: dict[str, float] = {}


#: This console encodes in cp1252 and memecoin symbols do not fit in it.
#: Reconfiguring is the real fix; `log` stays defensive regardless.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def log(message: str) -> None:
    """Write a line, and never be the reason anything stops.

    Memecoin symbols are full of emoji and CJK; this console encodes in
    cp1252. Printing one raised `UnicodeEncodeError`, the cycle's
    `except Exception` caught it, and the handler then called *this function*
    to report it - raising the same error again, outside any guard, killing
    the process. The safety net was the failure.

    So stdout is reconfigured to UTF-8 where that is possible, every write is
    guarded, and an unprintable line is degraded rather than dropped. A logger
    that can take down a trading bot is worse than no logger.
    """
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {message}"
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        print(line.encode("ascii", "replace").decode("ascii"), flush=True)
    except Exception:
        pass
    try:
        with config.LOG_PATH.open("a", encoding="utf-8", errors="replace") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def due(kind: str, every: float, now: float, force: bool = False) -> bool:
    if force or now - _last.get(kind, 0.0) >= every:
        _last[kind] = now
        return True
    return False


def run_mimic(conn: sqlite3.Connection, s: Any) -> list[str]:
    """One mimetic pass: keep the roster, read it, copy what it allows.

    In this order because each step feeds the next, and because dropping a
    dead wallet before promoting a live one is what stops the roster filling
    up with last week's day traders.
    """
    lines: list[str] = []

    for address in mimic.drop_the_quiet(conn, s):
        lines.append(f"mimic  dropped {address[:8]} - it went quiet")
    started = mimic.follow_the_best(conn, s)
    if started:
        lines.append(f"mimic  following {len(started)} new wallet(s): "
                     + ", ".join(a[:8] for a in started))

    read = mimic.poll(conn, s)
    if read["new"]:
        lines.append(f"mimic  {read['new']} new trade(s) from "
                     f"{len(wallets.following(conn))} wallet(s)")
    if read["unreadable"]:
        lines.append(f"mimic  {read['unreadable']} wallet(s) could not be read")

    passed, refused = mimic.candidates(conn, s)
    # The control group asks what manual mode cannot: does our floor add
    # anything on top of a wallet that already wins?
    control = paper.pick_control(refused, s)
    for line in paper.run_entries(conn, s, passed + control):
        lines.append(f"copy   {line}")
    if control:
        lines.append(f"control {len(control)} refused copy(ies) traded "
                     f"as a control")
    return lines


def cycle(conn: sqlite3.Connection, force: bool = False) -> None:
    s = settings.load(conn)
    error = ""
    now = time.monotonic()

    try:
        # 1. Exits. Free, fast, and the only thing here that is urgent.
        if due("price", float(s.price_sec or 10), now, force):
            for line in paper.run_exits(conn, s):
                log(f"  exit   {line}")

        # 2. Screening, on its slower clock. One GMGN call describes a hundred
        #    tokens, which also re-checks every token already being traded -
        #    so the guards cost nothing extra.
        candidates: list[dict] = []
        observed: dict[str, dict] = {}
        if due("screen", float(s.screen_sec or 60), now, force):
            sweep = screen.sweep(conn, s)
            candidates = sweep["tokens"]
            observed = {o["token"]: o for o in candidates}
            log(f"  screen {sweep['seen']} seen, {sweep['passed']} passed, "
                f"{sweep['refused']} refused")

            for line in paper.run_guards(conn, s, observed):
                log(f"  guard  {line}")

            # In mimetic mode the screener still runs - it is what records
            # the observations, re-checks every open ladder's liquidity and
            # feeds the watchlist - but its candidates are not entered. The
            # wallets decide what to buy; the sweep only decides whether they
            # were allowed to.
            if str(s.mode) != "mimetic":
                # The control group: a share of what the floor refused,
                # traded anyway and tagged, because a filter cannot be judged
                # from the trades it allowed.
                control = paper.pick_control(sweep.get("refused_tokens", []), s)
                for line in paper.run_entries(conn, s, candidates + control):
                    log(f"  entry  {line}")
                if control:
                    log(f"  control {len(control)} refused token(s) traded "
                        f"as a control")

            # Everything else the floor refused is watched rather than bought:
            # the price is recorded for half an hour so the refusal can be
            # scored later. This is the only way the training set stops being
            # censored to the region we already agreed to trade.
            enrolled = watch.enrol(conn, sweep.get("refused_tokens", []), s)
            if enrolled:
                log(f"  watch  {len(enrolled)} refused token(s) enrolled")

        # 3. Mimetic mode, on the fast clock. A copied entry is the one thing
        #    here as perishable as an exit: the wallet's buy has already
        #    happened, and every second between it and ours is a second of
        #    the move we are paying for rather than riding.
        if str(s.mode) == "mimetic" and due(
                "mimic", float(s.mimic_poll_sec or 5), now, force):
            for line in run_mimic(conn, s):
                log(f"  {line}")

        # 4. The hunt, on its own slow clock and wrapped for the same reason
        #    as the watchlist: finding somebody new to copy is never urgent,
        #    and it must never be why an exit is late. The collecting half is
        #    free and happens inside the entry check; this is the half that
        #    spends RPC calls reading a candidate's history.
        try:
            hunted = hunt.tick(conn, s)
            if any(hunted.values()):
                log(f"  hunt   {hunted['profiled']} profiled, "
                    f"{hunted['rejected']} rejected, "
                    f"{hunted['unreadable']} unreadable")
        except MeticError as exc:
            log(f"  hunt   skipped: {exc}")

        # 5. The watchlist, on its own slow clock. Wrapped, because a research
        #    feature must never be the reason an exit is late.
        if due("watch", float(s.watch_sec or 10), now, force):
            try:
                written = watch.run(conn, s)
                if written:
                    log(f"  watch  {written} tick(s) on refused tokens")
            except MeticError as exc:
                log(f"  watch  skipped: {exc}")

        # 6. Housekeeping, rarely. The tick table grows by millions a day.
        if due("prune", 3600, now, force) and s.tick_keep_days:
            dropped = prices.prune(conn, int(s.tick_keep_days))
            if dropped:
                log(f"  prune  {dropped:,} ticks older than "
                    f"{int(s.tick_keep_days)} days")

    except RateLimited as exc:
        error = str(exc)
        log(f"  ~ rate limited, waiting {gmgn.cooldown_remaining()}s")
    except MeticError as exc:
        error = str(exc)
        log(f"  ! {exc}")

    store.beat(conn, error)


def summary(conn: sqlite3.Connection, s: Any) -> str:
    open_rungs = store.row(
        conn, "SELECT COUNT(*) n, COALESCE(SUM(stake), 0) staked "
              "FROM rungs WHERE result IS NULL") or {}
    closed = store.row(
        conn, "SELECT COUNT(*) n, COALESCE(SUM(result - stake), 0) pnl "
              "FROM rungs WHERE result IS NOT NULL") or {}
    return (f"{open_rungs.get('n', 0)} open ({open_rungs.get('staked', 0):.4g} SOL), "
            f"{closed.get('n', 0)} closed, {closed.get('pnl', 0):+.4g} SOL realised")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Memetic - the cycle")
    parser.add_argument("--once", action="store_true", help="one cycle and exit")
    parser.add_argument("--loop", action="store_true", help="keep cycling")
    args = parser.parse_args(argv)

    conn = store.connect()
    s = settings.load(conn)

    if not gmgn.is_configured():
        log("gmgn-cli has no API key - screening needs it. Run `gmgn-cli config`, "
            "create the key at gmgn.ai, then `gmgn-cli config --apply <KEY>`")
        return 2

    live = bool(s.live_trading) and config.ALLOW_LIVE
    log(f"starting - {'LIVE' if live else 'paper'}, bankroll {s.bankroll_sol:g} SOL, "
        f"stake {s.stake_pct:g}%, trail {s.trail_pct:g}%, mode {s.mode}")
    log(f"          {summary(conn, s)}")

    if args.once or not args.loop:
        cycle(conn, force=True)
        log(f"  {summary(conn, settings.load(conn))}")
        return 0

    while True:
        try:
            cycle(conn)
        except KeyboardInterrupt:
            log(f"stopped - {summary(conn, settings.load(conn))}")
            return 0
        except Exception as exc:
            # Reporting a failure must not be able to cause one. This handler
            # is the last thing standing between an odd exception and a dead
            # bot, and it killed the process once by raising while describing
            # what went wrong.
            try:
                log(f"! unexpected: {exc!r}")
            except Exception:
                pass
            try:
                store.beat(conn, repr(exc))
            except Exception:
                pass
        # The loop ticks fast; each piece of work decides for itself whether
        # its own clock has come round.
        time.sleep(max(1, int(settings.load(conn).price_sec or 10) // 2))


if __name__ == "__main__":
    sys.exit(main())
