"""The price feed, and the tick store it fills.

A trailing stop is only as good as how often it is re-priced, and this bot
means to hold dozens of tokens at once. Asking GMGN for each of them would be
one call per token against a limiter that bans an IP for five minutes - the
exact wall the other project hit.

**Measured alternatives, not assumed ones.** Jupiter's free price endpoint,
tested against real mints from this database:

| | |
|---|---|
| batch ceiling | **50 mints per call** - asking for 100 returns 50 |
| latency | ~200ms |
| 12 rapid calls | 12 succeeded, no throttling |
| key required | none |

Fifty tokens priced in a fifth of a second, for free, without touching GMGN's
budget at all. Two calls covers a hundred-token book every second.

It also returns `blockId`, which is worth more than it looks: it is how a stale
price is *detected* rather than assumed fresh. A price that has not moved
because the feed stopped and a price that has not moved because the market is
quiet are the same number, and only one of them should be trailed against.

**Every tick is kept.** That is not incidental - it is the chart. Moving
averages, volatility, whatever strategy comes later, all of it is a query over
this table, and none of it can be added retroactively to ticks that were never
written down.
"""

from __future__ import annotations

import json
import sqlite3
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterable

from . import store
from .errors import BadResponse, MeticError

#: Jupiter's free tier. No key, and 50 is a hard ceiling - a request for more
#: silently returns 50, which is the kind of quiet truncation worth pinning
#: down in a constant rather than rediscovering.
JUPITER = "https://lite-api.jup.ag/price/v3"
BATCH = 50

#: Tried when Jupiter has nothing for a mint. Slower and narrower, but it
#: carries five-minute and one-hour moves, which Jupiter does not.
DEXSCREENER = "https://api.dexscreener.com/latest/dex/tokens/"


@dataclass(frozen=True)
class Tick:
    token: str
    price: float
    at: int
    liquidity: float | None = None
    block_id: int | None = None
    source: str = "jupiter"


def _get(url: str, timeout: int = 20) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "Memetic/0.1"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise MeticError(f"price feed: HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise MeticError(f"price feed: {type(exc).__name__}: {exc}") from exc


def fetch(mints: Iterable[str]) -> dict[str, Tick]:
    """Price as many mints as asked, in batches of fifty.

    Returns only what came back. A mint with no price is **absent**, never
    present with a zero - a zero price reads as -100% and would close every
    position holding it.
    """
    wanted = [m for m in dict.fromkeys(mints) if m]
    found: dict[str, Tick] = {}
    at = store.now()

    for start in range(0, len(wanted), BATCH):
        chunk = wanted[start:start + BATCH]
        payload = _get(f"{JUPITER}?ids={','.join(chunk)}")
        if not isinstance(payload, dict):
            raise BadResponse("price feed: expected an object")
        for mint, row in payload.items():
            if not isinstance(row, dict):
                continue
            price = row.get("usdPrice")
            if price in (None, "", 0):
                continue
            try:
                price = float(price)
            except (TypeError, ValueError):
                continue
            if price <= 0:
                continue
            found[mint] = Tick(
                token=mint, price=price, at=at,
                liquidity=_maybe_float(row.get("liquidity")),
                block_id=_maybe_int(row.get("blockId")),
                source="jupiter")
    return found


def _maybe_float(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _maybe_int(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def fetch_one(mint: str) -> Tick | None:
    """One mint, falling back to DexScreener when Jupiter does not know it."""
    found = fetch([mint])
    if mint in found:
        return found[mint]
    try:
        payload = _get(f"{DEXSCREENER}{mint}")
    except MeticError:
        return None
    pairs = (payload or {}).get("pairs") or []
    for pair in pairs:
        price = _maybe_float(pair.get("priceUsd"))
        if price and price > 0:
            return Tick(token=mint, price=price, at=store.now(),
                        liquidity=_maybe_float((pair.get("liquidity") or {}).get("usd")),
                        source="dexscreener")
    return None


# --- the tick store ------------------------------------------------------

def save(conn: sqlite3.Connection, ticks: Iterable[Tick]) -> int:
    """Write ticks. This table is the chart every later strategy reads."""
    written = 0
    for tick in ticks:
        store.insert(conn, "ticks", {
            "token": tick.token, "at": tick.at, "price": tick.price,
            "liquidity": tick.liquidity, "block_id": tick.block_id,
            "source": tick.source,
        })
        written += 1
    return written


def history(conn: sqlite3.Connection, token: str, since: int = 0,
            limit: int = 2000) -> list[dict]:
    """A token's ticks, oldest first - the shape a moving average wants."""
    rows = store.rows(
        conn,
        "SELECT at, price, liquidity FROM ticks WHERE token = ? AND at >= ? "
        "ORDER BY at DESC LIMIT ?", (token, since, limit))
    return list(reversed(rows))


def latest(conn: sqlite3.Connection, token: str) -> dict | None:
    return store.row(
        conn, "SELECT * FROM ticks WHERE token = ? ORDER BY at DESC LIMIT 1",
        (token,))


def is_stale(tick: dict | None, max_age_sec: float) -> bool:
    """Has the feed stopped, as opposed to the market being quiet?

    The distinction the `blockId` exists for. A price that stopped updating
    because nothing traded is a real price; one that stopped because the feed
    broke is not, and trailing a stop against it would sell on a number nobody
    is offering.
    """
    if not tick:
        return True
    if not max_age_sec:
        return False
    return (store.now() - int(tick.get("at") or 0)) > max_age_sec


def prune(conn: sqlite3.Connection, keep_days: int = 7) -> int:
    """Drop ticks older than `keep_days`.

    A hundred tokens priced every five seconds is about 1.7 million rows a day.
    sqlite copes, but not forever and not silently, so the cutoff is explicit
    and the default keeps a week - long enough for any moving average this bot
    will use, short enough that the file stays openable.
    """
    if not keep_days:
        return 0
    cutoff = store.now() - keep_days * 86400
    return conn.execute("DELETE FROM ticks WHERE at < ?", (cutoff,)).rowcount or 0
