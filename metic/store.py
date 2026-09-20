"""Storage: sqlite3, no ORM.

This module is the point of the project. Memetic exists to answer *which
tokens are worth day trading*, and that question is not answered by a strategy
- it is answered by a table with enough rows in it.

So the shape here is deliberate:

**`observations` is append-only and records everything, traded or not.** One row
per token per look, with every field GMGN hands over: liquidity, market cap,
age, holders, concentration, the safety fields, the bot and sniper counts, the
price moves by window. A token seen twenty times produces twenty rows. Nothing
is overwritten, because the question "what did this token look like *before* it
did that" cannot be asked of a table that keeps only the latest value.

**Rejections are recorded with the same detail as entries.** A screening log
that only keeps what passed cannot answer whether the filters were right, and
the filters here are explicitly guesses.

**Ladders and rungs are the money.** Those are updated in place - a ladder has
a current state the engine reads every cycle - and everything that happens to
one is appended to `ladder_events`, so the row can change without the story
being lost.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable

from . import config

SCHEMA = """
-- Append-only. One row per token per look. This is the research record and it
-- is never updated, only added to.
CREATE TABLE IF NOT EXISTS observations (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    token             TEXT NOT NULL,
    symbol            TEXT NOT NULL DEFAULT '',
    name              TEXT NOT NULL DEFAULT '',
    seen_at           INTEGER NOT NULL,
    source            TEXT NOT NULL DEFAULT '',   -- trending / trenches / held

    -- the floor's own fields
    price             REAL,
    liquidity         REAL,
    market_cap        REAL,
    age_min           REAL,                       -- at the moment of the look

    -- what the market was doing
    volume            REAL,
    swaps             INTEGER,
    buys              INTEGER,
    sells             INTEGER,
    price_change_1m   REAL,
    price_change_5m   REAL,
    price_change_1h   REAL,

    -- who is holding it
    holder_count      INTEGER,
    top10_rate        REAL,
    bluechip_rate     REAL,
    smart_degen_count INTEGER,
    renowned_count    INTEGER,

    -- who is playing games with it
    sniper_count      INTEGER,
    bundler_rate      REAL,
    bot_degen_rate    REAL,
    rat_trader_rate   REAL,
    is_wash_trading   INTEGER,

    -- whether it can be sold at all. NULL is unknown, never 0.
    is_honeypot       INTEGER,
    rug_ratio         REAL,
    renounced_mint    INTEGER,
    renounced_freeze  INTEGER,
    burn_ratio        REAL,

    -- where it came from
    launchpad         TEXT NOT NULL DEFAULT '',
    creator           TEXT NOT NULL DEFAULT '',
    initial_liquidity REAL,
    peak_market_cap   REAL,

    -- the verdict at this moment, so the filters can be judged later
    passed            INTEGER NOT NULL DEFAULT 0,
    verdict           TEXT NOT NULL DEFAULT '',   -- the prose, with the numbers
    verdict_code      TEXT NOT NULL DEFAULT '',   -- stable, so it can be grouped
    raw               TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_obs_token ON observations(token, seen_at DESC);
CREATE INDEX IF NOT EXISTS idx_obs_seen ON observations(seen_at DESC);
CREATE INDEX IF NOT EXISTS idx_obs_passed ON observations(passed, seen_at DESC);
CREATE INDEX IF NOT EXISTS idx_obs_code ON observations(verdict_code, seen_at DESC);

-- One row per token the bot has ever considered. Its standing, not its history.
CREATE TABLE IF NOT EXISTS tokens (
    token        TEXT PRIMARY KEY,
    symbol       TEXT NOT NULL DEFAULT '',
    first_seen   INTEGER NOT NULL,
    last_seen    INTEGER NOT NULL,
    looks        INTEGER NOT NULL DEFAULT 0,
    passes       INTEGER NOT NULL DEFAULT 0,
    abandoned    TEXT NOT NULL DEFAULT '',   -- '' while it is still tradeable
    abandoned_at INTEGER
);

-- A token's entries for one day. Updated in place; the story is in events.
CREATE TABLE IF NOT EXISTS ladders (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    token          TEXT NOT NULL,
    symbol         TEXT NOT NULL DEFAULT '',
    day            TEXT NOT NULL,             -- YYYY-MM-DD, local
    opened_at      INTEGER NOT NULL,
    opening_stake  REAL NOT NULL,
    next_stake     REAL NOT NULL,
    max_rungs      INTEGER NOT NULL DEFAULT 0,
    max_wins       INTEGER NOT NULL DEFAULT 0,
    trail_pct      REAL NOT NULL DEFAULT 0,
    wins           INTEGER NOT NULL DEFAULT 0,
    losses         INTEGER NOT NULL DEFAULT 0,
    realized       REAL NOT NULL DEFAULT 0,
    fees_paid      REAL NOT NULL DEFAULT 0,
    stopped        TEXT NOT NULL DEFAULT '',
    abandoned      TEXT NOT NULL DEFAULT '',
    closed_at      INTEGER,
    paper          INTEGER NOT NULL DEFAULT 1,
    UNIQUE (token, day)
);
CREATE INDEX IF NOT EXISTS idx_ladders_open
    ON ladders(closed_at, opened_at DESC);

-- One entry. The trailing stop's state lives here while it is open.
CREATE TABLE IF NOT EXISTS rungs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ladder_id    INTEGER NOT NULL,
    idx          INTEGER NOT NULL,
    stake        REAL NOT NULL,
    entry_price  REAL NOT NULL DEFAULT 0,
    qty          REAL NOT NULL DEFAULT 0,
    opened_at    INTEGER NOT NULL,
    peak_price   REAL NOT NULL DEFAULT 0,
    last_price   REAL NOT NULL DEFAULT 0,
    priced_at    INTEGER,
    result       REAL,                        -- NULL while open
    fees         REAL NOT NULL DEFAULT 0,
    exit_price   REAL NOT NULL DEFAULT 0,
    closed_at    INTEGER,
    reason       TEXT NOT NULL DEFAULT '',
    order_id     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_rungs_open ON rungs(result, ladder_id);

CREATE TABLE IF NOT EXISTS ladder_events (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ladder_id INTEGER NOT NULL,
    at        INTEGER NOT NULL,
    kind      TEXT NOT NULL,
    detail    TEXT NOT NULL DEFAULT '',
    amount    REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ladder_events ON ladder_events(ladder_id, at);

-- Every token the screener refused, and why. As detailed as what it took.
CREATE TABLE IF NOT EXISTS refusals (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        INTEGER NOT NULL,
    token     TEXT NOT NULL DEFAULT '',
    symbol    TEXT NOT NULL DEFAULT '',
    reason    TEXT NOT NULL,                  -- the stable code
    detail    TEXT NOT NULL DEFAULT '',       -- the prose, with the numbers
    liquidity REAL,
    market_cap REAL,
    age_min   REAL
);
CREATE INDEX IF NOT EXISTS idx_refusals_at ON refusals(at DESC);
CREATE INDEX IF NOT EXISTS idx_refusals_reason ON refusals(reason, at DESC);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS heartbeat (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    last_cycle INTEGER,
    last_error TEXT NOT NULL DEFAULT '',
    error_at   INTEGER,
    cycles     INTEGER NOT NULL DEFAULT 0
);
"""


def now() -> int:
    return int(time.time())


def today() -> str:
    return time.strftime("%Y-%m-%d")


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    """Open the database, creating it if needed.

    WAL because the dashboard reads while the runner writes;
    `check_same_thread=False` because the dashboard serves on a thread pool and
    guards its own access with a lock.
    """
    target = Path(path) if path else config.DB_PATH
    if str(target) != ":memory:":
        target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, timeout=30, isolation_level=None,
                           check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def rows(conn: sqlite3.Connection, sql: str, args: Iterable[Any] = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, tuple(args)).fetchall()]


def row(conn: sqlite3.Connection, sql: str, args: Iterable[Any] = ()) -> dict | None:
    found = conn.execute(sql, tuple(args)).fetchone()
    return dict(found) if found else None


def insert(conn: sqlite3.Connection, table: str, data: dict) -> int:
    keys = list(data)
    sql = (f"INSERT INTO {table} ({', '.join(keys)}) "
           f"VALUES ({', '.join('?' for _ in keys)})")
    return conn.execute(sql, [data[k] for k in keys]).lastrowid or 0


def update(conn: sqlite3.Connection, table: str, data: dict,
           where: str, args: Iterable[Any]) -> None:
    sets = ", ".join(f"{k} = ?" for k in data)
    conn.execute(f"UPDATE {table} SET {sets} WHERE {where}",
                 [*data.values(), *args])


def beat(conn: sqlite3.Connection, error: str = "") -> None:
    conn.execute(
        "INSERT INTO heartbeat (id, last_cycle, cycles) VALUES (1, ?, 1) "
        "ON CONFLICT(id) DO UPDATE SET last_cycle = excluded.last_cycle, "
        "cycles = heartbeat.cycles + 1", (now(),))
    # Clearing matters as much as recording: a stale error on screen reads as
    # "still broken" long after it recovered.
    conn.execute("UPDATE heartbeat SET last_error = ?, error_at = ? WHERE id = 1",
                 (error[:1000], now() if error else None))


def refuse(conn: sqlite3.Connection, reason: str, **fields: Any) -> None:
    """Record a token that was not traded. Never raises - a failed log must not
    be the reason a cycle dies."""
    try:
        insert(conn, "refusals", {"at": now(), "reason": reason, **fields})
    except sqlite3.Error:
        pass


def abandon_token(conn: sqlite3.Connection, token: str, reason: str) -> None:
    conn.execute(
        "UPDATE tokens SET abandoned = ?, abandoned_at = ? WHERE token = ?",
        (reason[:300], now(), token))


def is_abandoned(conn: sqlite3.Connection, token: str) -> str:
    found = row(conn, "SELECT abandoned FROM tokens WHERE token = ?", (token,))
    return (found or {}).get("abandoned") or ""
