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

    -- What happened BETWEEN this look and the previous one. The running
    -- totals above say how busy a token has been all day; these say how busy
    -- it is right now, which is the thing a day trade actually rides. A
    -- pattern in the volume is only visible as a rate - a 24h total cannot
    -- show a token waking up.
    gap_sec           REAL,               -- since the previous observation
    volume_rate       REAL,               -- USD per minute in that gap
    swaps_rate        REAL,               -- transactions per minute
    buys_rate         REAL,
    sells_rate        REAL,
    buy_share         REAL,               -- buys / (buys + sells) in the gap

    -- who is holding it
    holder_count      INTEGER,
    top10_rate        REAL,
    bluechip_rate     REAL,
    smart_degen_count INTEGER,
    renowned_count    INTEGER,

    -- who is playing games with it
    sniper_count      INTEGER,
    bundler_rate      REAL,
    dev_hold_rate     REAL,                     -- what the launch team holds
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
    max_losses     INTEGER NOT NULL DEFAULT 0,
    trail_pct      REAL NOT NULL DEFAULT 0,
    wins           INTEGER NOT NULL DEFAULT 0,
    losses         INTEGER NOT NULL DEFAULT 0,
    realized       REAL NOT NULL DEFAULT 0,
    fees_paid      REAL NOT NULL DEFAULT 0,
    stopped        TEXT NOT NULL DEFAULT '',
    abandoned      TEXT NOT NULL DEFAULT '',
    closed_at      INTEGER,
    paper          INTEGER NOT NULL DEFAULT 1,
    -- 1 when this ladder was opened *despite* the floor, as a control. The
    -- floor's own question - is it worth anything - cannot be answered from
    -- trades it allowed, because there are none on the tokens it refused.
    control        INTEGER NOT NULL DEFAULT 0,
    control_reason TEXT NOT NULL DEFAULT '',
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
    order_id     TEXT NOT NULL DEFAULT '',
    -- Where the trailing stop SHOULD have fired, against where it actually
    -- filled. The first live cycle closed an entry at -9.15% on a 5% trail,
    -- because the price gapped between two polls. That difference is the
    -- number that decides whether this strategy works, so it is stored rather
    -- than inferred: the trail bounds the loss only as tightly as the feed
    -- refreshes.
    stop_price   REAL NOT NULL DEFAULT 0,
    gap_pct      REAL NOT NULL DEFAULT 0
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

-- Every price this bot ever saw. This table IS the chart: moving averages,
-- volatility, any strategy that comes later is a query over it, and none of
-- that can be added retroactively to ticks that were never written down.
--
-- A hundred tokens priced every five seconds is about 1.7 million rows a day,
-- so `prices.prune` exists and the retention is an explicit setting rather
-- than a surprise six weeks from now.
CREATE TABLE IF NOT EXISTS ticks (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    token     TEXT NOT NULL,
    at        INTEGER NOT NULL,
    price     REAL NOT NULL,
    liquidity REAL,
    block_id  INTEGER,                       -- how a stale feed is detected
    source    TEXT NOT NULL DEFAULT ''
);
-- A mint has no swaps on it; the swaps are on the pool. Looking the pool up
-- costs a call, and a token's main pool does not change, so it is looked up
-- once and kept. Without this the depth check would cost more than it saves.
CREATE TABLE IF NOT EXISTS pairs (
    token   TEXT PRIMARY KEY,
    pair    TEXT NOT NULL,
    seen_at INTEGER NOT NULL
);

-- Ticks are written only when the block advances, so the newest tick says
-- when the token last TRADED - not when the feed last answered. Those are
-- opposite problems with opposite answers, and telling them apart needs the
-- second timestamp kept here: one row per token, overwritten.
CREATE TABLE IF NOT EXISTS feed_seen (
    token    TEXT PRIMARY KEY,
    at       INTEGER NOT NULL,
    block_id INTEGER
);

CREATE INDEX IF NOT EXISTS idx_ticks_token ON ticks(token, at DESC);
CREATE INDEX IF NOT EXISTS idx_ticks_at ON ticks(at DESC);

-- The cooldown, shared across processes. GMGN bans an IP, not a process, and
-- the runner, the dashboard and any script run by hand all leave from the same
-- one. A cooldown held only in memory lets two of them keep calling while the
-- third correctly waits - and every call during a ban extends it.
CREATE TABLE IF NOT EXISTS rate_limit (
    id       INTEGER PRIMARY KEY CHECK (id = 1),
    until    INTEGER NOT NULL DEFAULT 0,
    noted_at INTEGER NOT NULL DEFAULT 0,
    route    TEXT NOT NULL DEFAULT ''
);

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


#: Columns added after a table first shipped. `CREATE TABLE IF NOT EXISTS`
#: does nothing to a table that already exists, so a schema change is invisible
#: to any database that predates it - which is every database with real data in
#: it. sqlite has no "ADD COLUMN IF NOT EXISTS", so each one is attempted and
#: its "duplicate column" refusal ignored.
MIGRATIONS = (
    ("ladders", "control", "INTEGER NOT NULL DEFAULT 0"),
    ("ladders", "control_reason", "TEXT NOT NULL DEFAULT ''"),
    ("rungs", "suspect_price", "REAL NOT NULL DEFAULT 0"),
    ("rungs", "stop_price", "REAL NOT NULL DEFAULT 0"),
    ("rungs", "gap_pct", "REAL NOT NULL DEFAULT 0"),
    ("observations", "verdict_code", "TEXT NOT NULL DEFAULT ''"),
    ("observations", "gap_sec", "REAL"),
    ("observations", "volume_rate", "REAL"),
    ("observations", "swaps_rate", "REAL"),
    ("observations", "buys_rate", "REAL"),
    ("observations", "sells_rate", "REAL"),
    ("observations", "buy_share", "REAL"),
    ("observations", "dev_hold_rate", "REAL"),
    ("ladders", "max_losses", "INTEGER NOT NULL DEFAULT 0"),
    # An average beside the same average without its largest contributor.
    # One round trip can carry a wallet's mean entirely, and a wallet whose
    # mean collapses without its best is a swing trader in costume.
    ("targets", "mean_pct", "REAL NOT NULL DEFAULT 0"),
    ("targets", "mean_pct_ex_best", "REAL NOT NULL DEFAULT 0"),
    # Sells with no buy under them: the 5-buys-131-sells shape.
    ("targets", "orphan_sells", "INTEGER NOT NULL DEFAULT 0"),
    # How many times profiling this wallet has been attempted, successful or
    # not. It orders the queue, and it exists because overloading `last_seen`
    # for that got it backwards: touching the clock on a wallet that could
    # not be read moved it to the FRONT of a most-recent-first queue, so an
    # unreadable wallet would have been retried forever, every pass, ahead of
    # every wallet nobody had tried yet.
    ("targets", "profile_attempts", "INTEGER NOT NULL DEFAULT 0"),
    # Which mode opened this ladder, and behind whom. MODE is a switch and a
    # run holds one strategy, so this is not here to keep two apart inside
    # one database - it is here because a wallet cannot be scored on its
    # copies without knowing which entries were its.
    ("ladders", "source", "TEXT NOT NULL DEFAULT 'floor'"),
    ("ladders", "copied_from", "TEXT NOT NULL DEFAULT ''"),
)

#: Tables added after the first release. `MIGRATIONS` adds columns; a whole
#: new table needs its own CREATE, and putting it in `SCHEMA` would not run
#: against a database that already exists.
LATER_TABLES = (
    """CREATE TABLE IF NOT EXISTS watchlist (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        token      TEXT NOT NULL,
        symbol     TEXT NOT NULL DEFAULT '',
        started_at INTEGER NOT NULL,
        until      INTEGER NOT NULL,
        ended_at   INTEGER,
        done       INTEGER NOT NULL DEFAULT 0,
        reason     TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX IF NOT EXISTS watchlist_open ON watchlist (done, until)",
    # A ticker is looked up by name on every candidate now, to find out how
    # many contracts have worn it. Without this that is a full scan of the
    # largest table in the database, once per token, every sweep.
    "CREATE INDEX IF NOT EXISTS observations_symbol ON observations (symbol, token)",

    # --- mimetic mode ----------------------------------------------------
    #
    # One row per wallet this bot has ever looked at, and its standing. The
    # same shape as `tokens`: what it is now, not what it did. What it did is
    # `wallet_trades`, which is append-only.
    #
    # A rejected wallet keeps its row and its reason. "What did my filters
    # cost me" cannot be answered from the wallets that passed, and the
    # day-trade profile here is as much a guess as the token floor was.
    """CREATE TABLE IF NOT EXISTS targets (
        address         TEXT PRIMARY KEY,
        label           TEXT NOT NULL DEFAULT '',
        source          TEXT NOT NULL DEFAULT '',   -- pool / memesol / manual
        state           TEXT NOT NULL DEFAULT 'candidate',
        reject_reason   TEXT NOT NULL DEFAULT '',
        tags            TEXT NOT NULL DEFAULT '',   -- GMGN's, comma separated
        first_seen      INTEGER NOT NULL,
        last_seen       INTEGER NOT NULL,
        -- How many times this wallet turned up in a pool we were already
        -- watching. A wallet that keeps appearing in our own tokens is
        -- trading our market, which is the thing being looked for.
        sightings       INTEGER NOT NULL DEFAULT 1,

        -- the chain profile, from `hunt.py`
        profiled_at     INTEGER,
        roundtrips      INTEGER NOT NULL DEFAULT 0,
        median_hold_min REAL NOT NULL DEFAULT 0,
        trades_per_hour REAL NOT NULL DEFAULT 0,
        win_rate        REAL NOT NULL DEFAULT 0,
        median_pct      REAL NOT NULL DEFAULT 0,   -- the typical round trip
        median_sol      REAL NOT NULL DEFAULT 0,   -- the typical entry size
        profile_window_h REAL NOT NULL DEFAULT 0,

        -- what GMGN says, for the wallets it knows
        screened_at     INTEGER,
        realized_usd    REAL NOT NULL DEFAULT 0,
        roi             REAL NOT NULL DEFAULT 0,
        buys            INTEGER NOT NULL DEFAULT 0,
        sells           INTEGER NOT NULL DEFAULT 0,
        period          TEXT NOT NULL DEFAULT '',

        -- following
        following_since INTEGER,
        last_signature  TEXT NOT NULL DEFAULT '',
        copied          INTEGER NOT NULL DEFAULT 0,
        dropped_at      INTEGER
    )""",
    "CREATE INDEX IF NOT EXISTS targets_state ON targets (state, last_seen DESC)",

    # Append-only, and the wallet-side twin of `observations`: every trade
    # read off a watched wallet, copied or not. A record that keeps only the
    # trades we acted on cannot answer whether the ones we skipped were the
    # good ones.
    #
    # `lag_sec` is how old the trade already was when we saw it. The PRD says
    # poll-versus-WebSocket gets decided on a measured number rather than an
    # argument, and this column is that number.
    """CREATE TABLE IF NOT EXISTS wallet_trades (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        signature      TEXT NOT NULL UNIQUE,
        address        TEXT NOT NULL,
        side           TEXT NOT NULL,
        token          TEXT NOT NULL,
        symbol         TEXT NOT NULL DEFAULT '',
        amount         REAL NOT NULL DEFAULT 0,
        balance_before REAL NOT NULL DEFAULT 0,
        balance_after  REAL NOT NULL DEFAULT 0,
        fraction       REAL,
        sol_delta      REAL NOT NULL DEFAULT 0,
        at             INTEGER NOT NULL,
        seen_at        INTEGER NOT NULL,
        lag_sec        INTEGER NOT NULL DEFAULT 0,
        handled        INTEGER NOT NULL DEFAULT 0,
        outcome        TEXT NOT NULL DEFAULT ''   -- copied, or why not
    )""",
    "CREATE INDEX IF NOT EXISTS wallet_trades_open ON wallet_trades (handled, at)",
    "CREATE INDEX IF NOT EXISTS wallet_trades_who ON wallet_trades (address, at DESC)",
    "CREATE INDEX IF NOT EXISTS wallet_trades_token ON wallet_trades (token, at DESC)",
)


def contracts_named(conn: sqlite3.Connection, symbol: str, token: str,
                    within_sec: int = 0, at: int = 0) -> int:
    """How many OTHER contracts have been seen wearing this ticker.

    MCAT appeared on seventeen of them in one afternoon, sixteen inside twenty
    minutes, each from a different creator wallet. That is not one scammer
    relaunching - it is a farm cloning whatever ticker is trending, with a
    fresh wallet per launch so nothing links them.

    `within_sec` limits the count to contracts first seen recently, because a
    ticker reused six hours apart is a coincidence and ten in twenty minutes
    is a swarm.
    """
    if not symbol:
        return 0
    if within_sec:
        found = row(
            conn, "SELECT COUNT(*) n FROM (SELECT token, MIN(seen_at) fs "
                  "FROM observations WHERE symbol = ? AND token <> ? "
                  "GROUP BY token) WHERE fs >= ?",
            (symbol, token, (at or now()) - within_sec))
    else:
        found = row(conn, "SELECT COUNT(DISTINCT token) n FROM observations "
                          "WHERE symbol = ? AND token <> ?", (symbol, token))
    return (found or {}).get("n", 0) or 0


def migrate(conn: sqlite3.Connection) -> None:
    for statement in LATER_TABLES:
        conn.execute(statement)
    for table, column, decl in MIGRATIONS:
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
        except sqlite3.OperationalError:
            continue        # already there, or the table does not exist here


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
    migrate(conn)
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


def note_cooldown(until: float, route: str = "") -> None:
    """Tell every other process this IP is in the penalty box.

    Takes the MAX: a ban must never be shortened by a later, smaller claim,
    because believing a ban is over early is the one mistake that guarantees
    the next one.
    """
    try:
        conn = connect()
        try:
            conn.execute(
                "INSERT INTO rate_limit (id, until, noted_at, route) "
                "VALUES (1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "until = MAX(rate_limit.until, excluded.until), "
                "noted_at = excluded.noted_at, route = excluded.route",
                (int(until), now(), route[:60]))
        finally:
            conn.close()
    except Exception:
        pass


def clear_cooldown() -> None:
    """Drop it outright - a different intention from noting one, with its own
    name so it cannot happen by accident."""
    try:
        conn = connect()
        try:
            conn.execute("UPDATE rate_limit SET until = 0 WHERE id = 1")
        finally:
            conn.close()
    except Exception:
        pass


def shared_cooldown() -> int:
    try:
        conn = connect()
        try:
            found = row(conn, "SELECT until FROM rate_limit WHERE id = 1")
        finally:
            conn.close()
    except Exception:
        return 0
    return max(0, int((found or {}).get("until", 0) - now()))


def refuse(conn: sqlite3.Connection, reason: str, **fields: Any) -> None:
    """Record a token that was not traded. Never raises - a failed log must not
    be the reason a cycle dies."""
    try:
        insert(conn, "refusals", {"at": now(), "reason": reason, **fields})
    except sqlite3.Error:
        pass


def abandon_token(conn: sqlite3.Connection, token: str, reason: str) -> None:
    """Take a token off the list for good.

    An upsert rather than an update, and that is not a detail. The first
    version updated a row the screener was assumed to have created - so a
    token abandoned by the *engine*, after a rug, when the screener happened
    never to have recorded it, updated nothing at all. The abandonment
    silently did not happen and the token could be bought again.

    Anything that refuses a token has to be able to refuse one it is meeting
    for the first time.
    """
    at = now()
    conn.execute(
        "INSERT INTO tokens (token, first_seen, last_seen, abandoned, abandoned_at) "
        "VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(token) DO UPDATE SET abandoned = excluded.abandoned, "
        "abandoned_at = excluded.abandoned_at, last_seen = excluded.last_seen",
        (token, at, at, reason[:300], at))


def is_abandoned(conn: sqlite3.Connection, token: str) -> str:
    found = row(conn, "SELECT abandoned FROM tokens WHERE token = ?", (token,))
    return (found or {}).get("abandoned") or ""
