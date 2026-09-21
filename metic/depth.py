"""How busy a token really is, read from the chain instead of inferred.

The screener reports `swaps` and `volume` as running totals, so a rate has to
be reconstructed between two looks - which measures our polling as much as the
market. The chain does not need reconstructing: every swap is a signature on
the pool account with a block time on it, and **one call returns a hundred of
them**. Measured, 0.52s.

What it is for: deciding whether a token is liquid enough *right now* to enter
and leave quickly. A token that trades twice a minute will fill an entry and
then hold it hostage, and no exit rule survives that.

**Measured against 696 entries, by the peak the token reached in the 30
minutes after entry** - the token's potential, not our result, so the exit
rule does not colour the answer:

| filter | entries | median peak | reached +50% |
|---|---|---|---|
| none | 696 | +21.2% | 25% |
| 10 trades / 10s | 302 | +34.4% | 36% |
| that, and $50 average | **147** | **+42.1%** | **41%** |
| 30 trades / 10s | 83 | +30.7% | 25% |
| $100 average | 116 | +11.8% | 13% |
| $300 average | 26 | +4.7% | **0%** |

Two things matter in that table. Trade *frequency* nearly doubles the median
peak, which is the whole reason this module exists. And trade *size* runs the
other way: a high average means few large trades, which is a token being moved
rather than traded, and above $300 nothing reached +50% at all. So the size
rule has a floor and a ceiling, and the ceiling is the useful one.

For scale: the median trade in this database is **$43.84**, and only 0.1% of
observations average $3,000 or more. A threshold has to be set against that
distribution, not against what a trade "ought" to be worth.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from . import config, store
from .errors import MeticError

DEXSCREENER = "https://api.dexscreener.com/latest/dex/tokens/"

#: One call covers this many recent swaps. A busy token fills it in under a
#: minute, which is exactly the window worth asking about.
SIGNATURE_LIMIT = 100

#: Solana RPC accepts a JSON array of calls in one POST. Measured: 30
#: getTransaction in 0.85s against the public node, versus thirty round trips.
BATCH_LIMIT = 30


@dataclass(frozen=True)
class Depth:
    trades: int             # in the window asked for
    window_sec: int
    avg_usd: float          # 0 when no transaction could be read
    buys: int
    sells: int
    covered_sec: int        # how far back the signatures actually reached
    saturated: bool = False  # the window held more swaps than one call returns

    @property
    def per_10s(self) -> float:
        return self.trades / self.window_sec * 10 if self.window_sec else 0.0


def _post(url: str, body: Any, timeout: int = 30) -> Any:
    request = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"User-Agent": "Memetic/0.1", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise MeticError(f"rpc: HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise MeticError(f"rpc: {type(exc).__name__}: {exc}") from exc


def _get(url: str, timeout: int = 20) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "Memetic/0.1"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise MeticError(f"dexscreener: HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise MeticError(f"dexscreener: {type(exc).__name__}: {exc}") from exc


def pair_address(conn: sqlite3.Connection, token: str) -> str:
    """The deepest pool for a token, looked up once and remembered.

    A mint has no swaps on it - the swaps are on the pool - so this lookup is
    what makes the rest possible. It is cached because a token's main pool does
    not change, and paying for it on every screen would put the cost of this
    check above what it saves.
    """
    row = store.row(conn, "SELECT pair FROM pairs WHERE token = ?", (token,))
    if row and row["pair"]:
        return row["pair"]
    payload = _get(f"{DEXSCREENER}{token}")
    best, best_liquidity = "", 0.0
    for pair in (payload or {}).get("pairs") or []:
        liquidity = float((pair.get("liquidity") or {}).get("usd") or 0)
        if liquidity > best_liquidity and pair.get("pairAddress"):
            best, best_liquidity = pair["pairAddress"], liquidity
    if best:
        conn.execute("INSERT OR REPLACE INTO pairs (token, pair, seen_at) "
                     "VALUES (?, ?, ?)", (token, best, store.now()))
        conn.commit()
    return best


def signatures(pair: str, limit: int = SIGNATURE_LIMIT) -> list[dict]:
    body = {"jsonrpc": "2.0", "id": 1, "method": "getSignaturesForAddress",
            "params": [pair, {"limit": limit}]}
    result = _post(config.RPC_URL, body).get("result") or []
    return [s for s in result if s.get("blockTime")]


def trade_sizes(pair_sigs: list[str], sol_price: float) -> tuple[float, int, int]:
    """Average USD per swap, and how many were buys against sells.

    Read from the pool's own SOL balance: it rises when someone buys and falls
    when someone sells, and the size of the change is the size of the trade.
    The public node does not serve every transaction - 9 of 30 came back in
    testing - so this returns what it could read and says nothing about the
    rest, rather than averaging over a sample it pretends is complete.

    **This number is not yet trustworthy, and the size thresholds ship off
    because of it.** Measured live it returned $0.42, $0.01 and $0.00 per
    trade on tokens that plainly trade for more. Two reasons, both real: the
    signatures on a pool account include transactions that are not swaps at
    all - EMBER pays holders every fifteen minutes and every payment lands
    here - and the SOL delta of the signer includes the fee, so a non-swap
    reads as a few cents rather than as nothing. Sizing properly means reading
    the pool's own token balance change, which is the next piece of work. The
    trade *count* above does not depend on any of this and is what the
    measurements said to filter on anyway.
    """
    if not pair_sigs or sol_price <= 0:
        return 0.0, 0, 0
    batch = [{"jsonrpc": "2.0", "id": i, "method": "getTransaction",
              "params": [s, {"encoding": "jsonParsed",
                             "maxSupportedTransactionVersion": 0}]}
             for i, s in enumerate(pair_sigs[:BATCH_LIMIT])]
    try:
        out = _post(config.RPC_URL, batch, timeout=45)
    except MeticError:
        return 0.0, 0, 0
    if not isinstance(out, list):
        return 0.0, 0, 0

    sizes: list[float] = []
    buys = sells = 0
    for item in out:
        meta = ((item or {}).get("result") or {}).get("meta") or {}
        pre, post = meta.get("preBalances") or [], meta.get("postBalances") or []
        if not pre or not post:
            continue
        delta = (post[0] - pre[0]) / 1e9
        usd = abs(delta) * sol_price
        if usd <= 0:
            continue
        sizes.append(usd)
        if delta < 0:
            buys += 1        # the signer spent SOL
        else:
            sells += 1
    return (sum(sizes) / len(sizes) if sizes else 0.0), buys, sells


def measure(conn: sqlite3.Connection, token: str, window_sec: int,
            sol_price: float = 0.0) -> Depth | None:
    """Two calls: the swaps, then a batch of them read for size."""
    pair = pair_address(conn, token)
    if not pair:
        return None
    sigs = signatures(pair)
    if not sigs:
        return None
    times = [s["blockTime"] for s in sigs]
    newest = max(times)
    in_window = [s for s in sigs if newest - s["blockTime"] <= window_sec]
    avg, buys, sells = (trade_sizes([s["signature"] for s in in_window], sol_price)
                        if sol_price else (0.0, 0, 0))
    covered = newest - min(times)
    # One call returns at most SIGNATURE_LIMIT swaps. When they all landed
    # inside the window, the token is busier than this can see and `trades` is
    # a floor rather than a count - which is the right answer for a "at least
    # N" test and the wrong one for anything else, so `saturated` says which.
    return Depth(trades=len(in_window), window_sec=window_sec, avg_usd=avg,
                 buys=buys, sells=sells, covered_sec=covered,
                 saturated=len(sigs) >= SIGNATURE_LIMIT and covered <= window_sec)


def verdict(depth: Depth | None, s: Any) -> tuple[bool, str]:
    """Is this token busy enough to get into and out of quickly?"""
    if depth is None:
        return (not s.depth_required), "depth unreadable"
    need = float(s.min_trades_in_window or 0)
    if need and depth.trades < need:
        return False, f"only {depth.trades} trades in {depth.window_sec}s, needs {need:g}"
    floor = float(s.min_avg_trade_usd or 0)
    if floor and depth.avg_usd and depth.avg_usd < floor:
        return False, f"average trade ${depth.avg_usd:,.0f} below ${floor:,.0f}"
    ceiling = float(s.max_avg_trade_usd or 0)
    if ceiling and depth.avg_usd > ceiling:
        # Few large trades is a token being moved, not traded. Above $300 in
        # this database, nothing reached +50%.
        return False, f"average trade ${depth.avg_usd:,.0f} above ${ceiling:,.0f}"
    return True, f"{depth.trades} trades in {depth.window_sec}s"
