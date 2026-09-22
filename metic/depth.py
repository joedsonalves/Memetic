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
BATCH_LIMIT = 12

#: The newest transaction format `getTransaction` is asked to return.
#:
#: It was 0. Solana has a version 1 format now, and asked for 0 the node
#: answers a v1 transaction with an error in place of it: `-32015 Transaction
#: version (1) is not supported by the requesting client`. Inside a batch that
#: error is one item with no `result`, which the sizing below reads as a
#: transaction that moved no token - so every v1 swap on a pool was dropped
#: from the depth reading as if it had not happened. MemeSol found the same
#: bug on its wallet reader, where it had hidden two of three copied wallets
#: for two days. The parsed v1 shape is the one this code already reads.
MAX_TX_VERSION = 1

#: A trade smaller than this is not someone taking a position. Measured on a
#: token up 250% with $100k of liquidity, real swaps ran $45 to $1,102 - and
#: alongside them sat trades of $0.58. Ten trades of fifty cents and ten
#: trades of a thousand dollars give the same count and are not the same
#: token, which is the whole reason a count is not enough.
TINY_USD = 5.0


@dataclass(frozen=True)
class Depth:
    trades: int             # in the window asked for
    window_sec: int
    avg_usd: float           # 0 when no transaction could be read
    covered_sec: int         # how far back the signatures actually reached
    median_usd: float = 0.0  # the typical trade, which an average hides
    tiny_share: float = 0.0  # fraction under TINY_USD - bot noise, not trading
    read: int = 0            # how many swaps could actually be sized
    buys: int = 0
    sells: int = 0
    saturated: bool = False  # the window held more swaps than one call returns
    #: Who made the swaps that could be read. A byproduct of a call already
    #: being paid for, and the free half of finding day traders: whoever is
    #: trading a token that cleared our floor is trading our market. Nothing
    #: here judges them - `hunt.py` does that, later and off the hot path.
    traders: tuple[str, ...] = ()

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


def trade_sizes(pair_sigs: list[str], token: str,
                token_price: float) -> tuple[list[float], int, int, list[str]]:
    """The USD size of each swap, read from the pool's own token balance.

    The first attempt read the signer's SOL delta and returned $0.42, $0.01
    and $0.00 on tokens that plainly trade for more. Two things were wrong
    with it. A pool account carries transactions that are not swaps at all -
    EMBER pays holders every fifteen minutes and every payment lands there -
    and the signer's delta is mostly the fee on those. The WSOL side is no
    better: pump pools settle in native SOL, so the WSOL balance that does
    move belongs to a fee account and reads a $1,102 trade as $1.18.

    The token side is the one that cannot lie. However a swap is routed, the
    pool's balance of the token changes by exactly what was traded, and
    multiplying by the price we already hold gives the size in dollars. A
    transaction that does not move the token is not a swap and is skipped
    rather than counted as zero.

    Measured on BMW this way: $1,102, $261, $128, $45 and $0.58 - a real
    distribution, in a token where the SOL-side reading had said five cents.

    Returns every size it could read, because the average alone hides the
    thing worth seeing: ten trades of fifty cents and ten trades of a
    thousand dollars are not the same token, and they have the same count.

    It also returns **who** made each swap it could read. That costs nothing
    - the transaction is already in hand and the fee payer is the first
    account key - and it is where mimetic mode's candidate wallets come from.
    Anyone trading a token that cleared our own floor is, by definition,
    trading our market.
    """
    if not pair_sigs or token_price <= 0:
        return [], 0, 0, []
    batch = [{"jsonrpc": "2.0", "id": i, "method": "getTransaction",
              "params": [s, {"encoding": "jsonParsed",
                             "maxSupportedTransactionVersion": MAX_TX_VERSION}]}
             for i, s in enumerate(pair_sigs[:BATCH_LIMIT])]
    try:
        out = _post(config.RPC_URL, batch, timeout=45)
    except MeticError:
        return [], 0, 0, []
    if not isinstance(out, list):
        return [], 0, 0, []

    sizes: list[float] = []
    traders: list[str] = []
    buys = sells = 0
    for item in out:
        result = (item or {}).get("result") or {}
        meta = result.get("meta") or {}
        pre = {b["accountIndex"]: b for b in meta.get("preTokenBalances") or []}
        post = {b["accountIndex"]: b for b in meta.get("postTokenBalances") or []}
        delta = 0.0
        for index, balance in post.items():
            if balance.get("mint") != token:
                continue
            before = float(((pre.get(index) or {}).get("uiTokenAmount") or {})
                           .get("uiAmount") or 0)
            after = float((balance.get("uiTokenAmount") or {}).get("uiAmount") or 0)
            if abs(after - before) > abs(delta):
                delta = after - before
        if delta == 0:
            continue        # not a swap in this token
        sizes.append(abs(delta) * token_price)
        # The fee payer is the first account key, and on a swap that is the
        # trader - whoever routed it still paid for it.
        keys = ((result.get("transaction") or {}).get("message") or {}
                ).get("accountKeys") or []
        if keys:
            first = keys[0]
            payer = first.get("pubkey") if isinstance(first, dict) else first
            if payer:
                traders.append(str(payer))
        # The pool GAINS tokens when someone sells into it.
        if delta > 0:
            sells += 1
        else:
            buys += 1
    return sizes, buys, sells, traders


def measure(conn: sqlite3.Connection, token: str, window_sec: int,
            token_price: float = 0.0) -> Depth | None:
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
    sizes, buys, sells, traders = (
        trade_sizes([s["signature"] for s in in_window], token, token_price)
        if token_price else ([], 0, 0, []))
    sizes.sort()
    avg = sum(sizes) / len(sizes) if sizes else 0.0
    median = sizes[len(sizes) // 2] if sizes else 0.0
    tiny = (sum(1 for x in sizes if x < TINY_USD) / len(sizes)) if sizes else 0.0
    covered = newest - min(times)
    # One call returns at most SIGNATURE_LIMIT swaps. When they all landed
    # inside the window, the token is busier than this can see and `trades` is
    # a floor rather than a count - which is the right answer for a "at least
    # N" test and the wrong one for anything else, so `saturated` says which.
    return Depth(trades=len(in_window), window_sec=window_sec, avg_usd=avg,
                 median_usd=median, tiny_share=tiny, read=len(sizes),
                 buys=buys, sells=sells, covered_sec=covered,
                 traders=tuple(dict.fromkeys(traders)),
                 saturated=len(sigs) >= SIGNATURE_LIMIT and covered <= window_sec)


def verdict(depth: Depth | None, s: Any) -> tuple[bool, str]:
    """Is this token busy enough, with real money, to get into and out of?

    Joedson's question, and the one a trade count cannot answer: *would you
    trust ten trades if each was under a dollar?* No - and that is exactly
    what some of these tokens are. On a token up 250% with $100k of
    liquidity, real swaps ran $45 to $1,102 with $0.58 trades sitting beside
    them. Ten of the first and ten of the second give the same count.

    So there are three questions here, and the count is only the first.
    """
    if depth is None:
        return (not s.depth_required), "depth unreadable"

    need = float(s.min_trades_in_window or 0)
    if need and depth.trades < need:
        return False, f"only {depth.trades} trades in {depth.window_sec}s, needs {need:g}"

    # Sizes come from a batch the public node throttles, so some windows
    # cannot be sized at all. That is not evidence of a bad token.
    if depth.read:
        floor = float(s.min_median_trade_usd or 0)
        if floor and depth.median_usd < floor:
            return False, (f"typical trade ${depth.median_usd:,.2f} below "
                           f"${floor:,.2f} - busy with nothing")
        most = float(s.max_tiny_share_pct or 0)
        if most and depth.tiny_share * 100 > most:
            return False, (f"{depth.tiny_share * 100:.0f}% of trades under "
                           f"${TINY_USD:g} - bot noise, not trading")
        ceiling = float(s.max_avg_trade_usd or 0)
        if ceiling and depth.avg_usd > ceiling:
            # Few large trades is a token being moved, not traded.
            return False, f"average trade ${depth.avg_usd:,.0f} above ${ceiling:,.0f}"
    elif s.depth_required:
        return False, "could not size any trade"

    if depth.read:
        return True, (f"{depth.trades} trades in {depth.window_sec}s, "
                      f"typical ${depth.median_usd:,.2f}")
    return True, f"{depth.trades} trades in {depth.window_sec}s, sizes unread"
