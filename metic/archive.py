"""Putting a run away intact, and starting the next one clean.

A strategy changed halfway through a database is a database that cannot answer
anything. Every measurement over it silently averages two different bots, and
the averaging is invisible - the rows look identical, because the columns that
changed are the settings, and the settings are not on the rows.

So when the floor changes materially, the run ends: the whole database is
copied somewhere safe, and the live one starts empty.

**Nothing is deleted.** The archive is a complete, independently openable
database containing every observation, tick, refusal and trade of the run that
just ended. `train.py` and `replay.py` point at a path, so every measurement in
the vault can still be reproduced against it afterwards.

Three things this gets right that a file copy does not:

**It uses sqlite's own backup API.** The database runs in WAL mode with a live
writer attached; `copy2` on the `.db` file alone captures a file whose most
recent writes are sitting in a `-wal` that was not copied with it. The backup
API produces one consistent file and needs no cooperation from the writer.

**It verifies before it clears.** The copy is reopened, integrity-checked and
counted against the source. A reset that runs after a failed archive is the
one outcome here that cannot be undone.

**It keeps the caches and drops the overrides.** `pairs` is a pool-address
cache that costs an API call to rebuild and biases nothing, so it survives.
The `settings` rows are the opposite: they are the *previous* strategy's
overrides, and leaving them in place would silently veto every new default the
code just shipped. Clearing them is how the new floor actually takes effect.

There is a third pile, and `targets` is the only thing in it. A wallet costs
days of watching to find and nothing at all to keep, so the addresses survive
a reset - but every *judgement* about them was made by the rule the run just
ended, so the profile, the state, the refusal and the cursor do not. Each
wallet goes back on the candidate pile to be measured by whatever rule is
actually running. See `REMEASURED`.

    python -m metic.archive --label before-the-first-strategy
    python -m metic.archive --label whatever --keep-settings
    python -m metic.archive --list
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from pathlib import Path

from . import config, store

#: Where runs go to be kept. Beside the live database, because a research
#: archive that lives somewhere clever is a research archive nobody finds.
ARCHIVE_DIR = Path(config.DB_PATH).parent / "archive"

#: Emptied on a reset: everything the previous strategy produced.
RUN_TABLES = (
    "rungs", "ladder_events", "ladders",
    "observations", "ticks", "refusals",
    "tokens", "feed_seen", "watchlist", "heartbeat",
    "wallet_trades",
)

#: Kept: a pool address does not change, and rebuilding the cache costs a
#: DexScreener call per token to learn something already known.
KEPT_TABLES = ("pairs",)

#: Kept, but stripped back to the address. `targets` does not fit either of
#: the two piles above and putting it in the wrong one is expensive both ways.
#:
#: Emptying it throws away days of harvesting: finding a wallet costs a
#: sighting in a pool we happened to be watching, and that is not something a
#: call can buy back the way a pool address can.
#:
#: Keeping it whole is worse. A run ends because the rule changed, and every
#: profile in this table was measured under the *old* day-trade rule - so the
#: new run would start out already following wallets its own rule never
#: examined, while the dashboard said they were profiled. That is the stored-
#: settings trap from [[Archiving a run]] wearing a different hat.
#:
#: So the addresses and the sighting counts survive, and everything that was
#: a judgement goes: the profile, the state, the refusal, the cursor. Every
#: wallet lands back on the candidate pile and is measured again by the rule
#: that is actually running.
REMEASURED = {
    "targets": (
        "state = 'candidate', reject_reason = '', profiled_at = NULL, "
        "roundtrips = 0, median_hold_min = 0, trades_per_hour = 0, "
        "win_rate = 0, median_pct = 0, median_sol = 0, profile_window_h = 0, "
        "mean_pct = 0, mean_pct_ex_best = 0, orphan_sells = 0, "
        "profile_attempts = 0, "
        "screened_at = NULL, realized_usd = 0, roi = 0, buys = 0, sells = 0, "
        "period = '', following_since = NULL, last_signature = '', "
        "copied = 0, dropped_at = NULL"
    ),
}


def archive_path(label: str = "", at: float | None = None) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(at or time.time()))
    slug = "".join(c if c.isalnum() or c in "-_" else "-"
                   for c in label).strip("-")
    name = f"memetic-{slug}-{stamp}.db" if slug else f"memetic-{stamp}.db"
    return ARCHIVE_DIR / name


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    """How many rows in each table that matters. The proof the copy is whole."""
    out: dict[str, int] = {}
    for table in RUN_TABLES + KEPT_TABLES + tuple(REMEASURED):
        try:
            row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        except sqlite3.OperationalError:
            continue            # a table this database never had
        out[table] = row[0]
    return out


def copy_to(conn: sqlite3.Connection, target: Path) -> dict[str, int]:
    """Back the live database up to `target` and verify what landed.

    Raises rather than returning a partial result. The caller is about to
    delete the original, so "probably fine" is not an answer this can give.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"{target} already exists - refusing to overwrite")

    before = counts(conn)
    with sqlite3.connect(target) as backup:
        conn.backup(backup)

    check = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
    try:
        ok = check.execute("PRAGMA integrity_check").fetchone()[0]
        if ok != "ok":
            raise RuntimeError(f"archive failed its integrity check: {ok}")
        after = counts(check)
    finally:
        check.close()

    for table, n in before.items():
        # The live writer may have added rows between the count and the
        # backup, so the archive is allowed to hold MORE. Fewer means the
        # copy is short, and a short copy is a lost run.
        if after.get(table, -1) < n:
            raise RuntimeError(
                f"archive is short on {table}: {after.get(table)} < {n}")
    return after


def reset(conn: sqlite3.Connection, keep_settings: bool = False) -> dict[str, int]:
    """Empty the live database for a new run. Never call before a verified copy.

    `settings` is cleared unless asked otherwise, and that is the important
    half. Those rows are the *previous* strategy's overrides; a stored
    MIN_LIQUIDITY_USD of 6,000 silently vetoes a new default of 8,000, and the
    new floor never runs at all while every log line says it did.
    """
    cleared: dict[str, int] = {}
    for table in RUN_TABLES:
        try:
            before = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            conn.execute(f"DELETE FROM {table}")
        except sqlite3.OperationalError:
            continue
        cleared[table] = before
    # Kept, but stripped back to the address: the wallets stay, every
    # judgement made about them under the old rule goes.
    for table, blanks in REMEASURED.items():
        try:
            touched = conn.execute(
                f"UPDATE {table} SET {blanks}").rowcount
        except sqlite3.OperationalError:
            continue
        cleared[f"{table} (remeasured)"] = touched or 0

    if not keep_settings:
        before = conn.execute("SELECT COUNT(*) FROM settings").fetchone()[0]
        conn.execute("DELETE FROM settings")
        cleared["settings"] = before
    # AUTOINCREMENT keeps counting from the high-water mark otherwise, so a
    # fresh run would start at id 1,594 and every "entry #1" in the vault
    # would be ambiguous between two runs.
    try:
        conn.execute("DELETE FROM sqlite_sequence")
    except sqlite3.OperationalError:
        pass
    conn.execute("VACUUM")
    return cleared


def run(conn: sqlite3.Connection, label: str = "", keep_settings: bool = False,
        at: float | None = None) -> dict:
    """Archive, verify, then reset. In that order, and only in that order."""
    target = archive_path(label, at)
    kept = copy_to(conn, target)
    cleared = reset(conn, keep_settings=keep_settings)
    return {"archive": target, "archived": kept, "cleared": cleared}


def existing() -> list[Path]:
    if not ARCHIVE_DIR.exists():
        return []
    return sorted(ARCHIVE_DIR.glob("memetic-*.db"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Archive this run and start the next one clean")
    parser.add_argument("--label", default="",
                        help="what to call the run being put away")
    parser.add_argument("--keep-settings", action="store_true",
                        help="leave the stored overrides in place - they will "
                             "veto any new default the code ships")
    parser.add_argument("--list", action="store_true",
                        help="show the archives and stop")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    if args.list:
        found = existing()
        if not found:
            print(f"no archives in {ARCHIVE_DIR}")
        for path in found:
            print(f"{path.name}  {path.stat().st_size / 1e6:,.0f} MB")
        return 0

    conn = store.connect()
    try:
        result = run(conn, label=args.label, keep_settings=args.keep_settings)
    finally:
        conn.close()

    print(f"archived to {result['archive']}")
    for table, n in sorted(result["archived"].items()):
        print(f"  kept    {table:<14}{n:>10,}")
    print("live database reset:")
    for table, n in sorted(result["cleared"].items()):
        print(f"  cleared {table:<14}{n:>10,}")
    if not args.keep_settings:
        print("\nstored overrides cleared - the floor is now whatever "
              "settings.py ships as its default")
    return 0


if __name__ == "__main__":
    sys.exit(main())
