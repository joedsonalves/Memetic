"""One wallet, read off the chain. The other half of `depth.py`.

`depth.py` reads a **pool**: how many swaps landed on it, how big they were,
which side they took. This reads a **wallet**: what it bought, what it sold,
and what fraction of its holding each sell was. Same RPC, opposite subject,
and both are needed - the pool says whether a token can be traded, the wallet
says whether somebody is trading it well.

Three things make the chain the right eye for this, and GMGN the wrong one:

1. **The fraction is exact.** A transaction carries the wallet's token balance
   before and after, so "it sold 40% of what it held" is arithmetic on two
   numbers in the same response, not a reconstruction. Every mimetic decision
   stands on that number.
2. **Airdrops never arrive.** `getSignaturesForAddress(wallet)` returns the
   transactions the wallet was an account in. Tokens appearing in its
   associated accounts do not show up, so the fee-share drip that makes a
   wallet look busy is not in the count.
3. **It is not GMGN's rate limit.** A separate budget entirely, on the endpoint
   `depth.py` already calls.

What the chain does not give is USD. A swap is SOL in, tokens out; the price
belongs to whoever needs the dollars, and this module deals in SOL.

**A trade must move SOL.** Below `MIN_TRADE_SOL` whatever happened was not
something to copy - a claim, a receipt, a token the wallet signed for without
paying. MemeSol's first live sweep read four of those as buys.

**A transaction that moves more than one token is skipped.** Guessing which
leg was the position is how a copy sells the wrong thing.

**SOL and the stablecoins are currencies, not positions.** A wallet moving
between them is changing money, not taking a view, and `CURRENCIES` says so.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from . import config
from .depth import MAX_TX_VERSION, _post
from .errors import MeticError

WSOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
LAMPORTS = 1_000_000_000

#: Not positions. These are how a trade is PAID FOR, and a wallet moving
#: between them is changing currency, not taking a view on anything.
#:
#: WSOL was excluded from the start for an obvious reason - counted as a
#: token it makes every swap look like two, and every swap gets skipped. The
#: stablecoins were not, and that cost a correct wallet its place: a scalper
#: sweeping $9 of leftover USDC back into SOL was read as selling a token it
#: had never been seen buying, which is the signature of a distributor.
#: Reading the transaction by hand is what found it - the mint on the row was
#: EPjFWdd5, which is USDC.
CURRENCIES = frozenset({WSOL, USDC, USDT})

#: Below this a token balance change is dust or a rounding artefact.
DUST = 1e-9

#: A swap moves SOL. This is the floor under "that was a trade", in SOL, and
#: it is deliberately low: Memetic hunts wallets that trade small and often,
#: so a threshold set to exclude noise must not also exclude the style.
MIN_TRADE_SOL = 0.005

#: How many `getTransaction` go in one POST on the WALLET side. `depth.py`
#: batches 12 against a pool; measured against a wallet's signatures on the
#: public node, a batch of 5 came back whole and a batch of 12 came back with
#: 3 results and 9 per-item 429s. Different endpoint, different pressure,
#: different number - so it is its own constant rather than a shared one.
WALLET_BATCH = 5

#: Base58, 32 bytes. Not a checksum - it only catches a pasted ticker or a
#: truncated address before one costs a call.
_ADDRESS = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def valid_address(address: str) -> bool:
    return bool(_ADDRESS.match((address or "").strip()))


@dataclass(frozen=True)
class Trade:
    """One thing a wallet did, as the chain recorded it."""
    signature: str
    wallet: str
    side: str                 # buy / sell
    mint: str
    amount: float             # tokens moved
    balance_before: float
    balance_after: float
    fraction: float | None    # of what it held, when that is knowable
    sol_delta: float          # negative on a buy, positive on a sell
    at: int                   # block time

    @property
    def sol_size(self) -> float:
        return abs(self.sol_delta)


def signatures(wallet: str, limit: int = 40, until: str = "") -> list[dict]:
    """The wallet's recent transactions, newest first.

    `until` is the newest signature already seen, so a quiet wallet costs one
    call that answers with an empty list rather than a page to re-read. That
    is the whole reason polling dozens of wallets is affordable.
    """
    options: dict[str, Any] = {"limit": max(1, min(int(limit), 100))}
    if until:
        options["until"] = until
    body = {"jsonrpc": "2.0", "id": 1, "method": "getSignaturesForAddress",
            "params": [wallet, options]}
    return _post(config.RPC_URL, body).get("result") or []


def transactions(sigs: list[str]) -> tuple[list[dict], int]:
    """Fetch several transactions in one POST. Returns `(read, unread)`.

    Solana's RPC takes a JSON array of calls, and `depth.py` measured what
    that buys: 30 `getTransaction` in 0.85s against thirty round trips. A
    wallet that traded ten times since the last look is one request here, not
    ten - which is the difference between polling twenty wallets and polling
    two.

    **`unread` is the whole point of the return type.** The public node
    answers a throttled batch with **HTTP 200** and a per-item error inside
    it:

        {"jsonrpc": "2.0", "error": {"code": 429,
         "message": "Too many requests for a specific RPC call"}, "id": 5}

    An item like that has no `result`. Reading it as an empty transaction
    made a throttled read indistinguishable from a transaction that was not a
    trade, which made a busy wallet indistinguishable from a quiet one - and
    the day-trade profile then refused it, permanently, for not trading. That
    is the one thing `errors.py` exists to prevent, arriving through a door
    nobody was watching because the HTTP status said everything was fine.

    Measured against the public node on a wallet's signatures: a batch of 5
    came back whole, a batch of 12 came back with 3 results and 9 of those
    429s. So the wallet-side batch is smaller than the pool-side one, which
    was measured on a different endpoint under different pressure.

    A throttled batch **stops the loop** rather than continuing into the next
    one. Every call sent during a cooldown extends it - the same lesson
    `gmgn.py` learned about GMGN's limiter, on a different vendor.

    **A version 1 transaction was an error item too.** Asked for version 0,
    the node answers every v1 transaction with `-32015 ... not supported by
    the requesting client`, so a wallet that signs v1 read as a wallet whose
    every transaction was throttled - and `trades_since` moves its cursor on a
    partial read, so those trades were gone for good. MemeSol lost two of its
    three copied wallets this way for two days. It asks for `MAX_TX_VERSION`
    now; the parsed v1 shape is the one `parse_trade` already reads.
    """
    if not sigs:
        return [], 0
    out: list[dict] = []
    done = 0
    for start in range(0, len(sigs), WALLET_BATCH):
        chunk = sigs[start:start + WALLET_BATCH]
        batch = [{"jsonrpc": "2.0", "id": i, "method": "getTransaction",
                  "params": [s, {"encoding": "jsonParsed",
                                 "maxSupportedTransactionVersion": MAX_TX_VERSION}]}
                 for i, s in enumerate(chunk)]
        try:
            answer = _post(config.RPC_URL, batch, timeout=45)
        except MeticError:
            break               # the whole batch is unread; say so by stopping
        if not isinstance(answer, list):
            break

        refused = False
        for item in answer:
            if not isinstance(item, dict):
                continue
            if item.get("error"):
                refused = True
                continue        # counted as unread, not as "not a trade"
            result = item.get("result")
            if result is None:
                # A signature the node has genuinely dropped - too old for its
                # history. That is a real answer, and an empty one.
                done += 1
                continue
            out.append(result)
            done += 1
        if refused:
            break
    return out, len(sigs) - done


def parse_trade(tx: dict, wallet: str,
                min_sol: float = MIN_TRADE_SOL) -> Trade | None:
    """Turn one transaction into a trade, or None if it was not one."""
    meta = (tx or {}).get("meta") or {}
    if meta.get("err"):
        return None            # a failed transaction changed nothing

    message = (tx.get("transaction") or {}).get("message") or {}
    keys = [k.get("pubkey") if isinstance(k, dict) else k
            for k in message.get("accountKeys") or []]
    if wallet not in keys:
        return None
    index = keys.index(wallet)

    pre = meta.get("preBalances") or []
    post = meta.get("postBalances") or []
    if index >= len(pre) or index >= len(post):
        return None
    sol_delta = (post[index] - pre[index]) / LAMPORTS

    def held(source: list) -> dict[str, float]:
        out: dict[str, float] = {}
        for entry in source or []:
            if entry.get("owner") != wallet:
                continue
            mint = entry.get("mint")
            amount = (entry.get("uiTokenAmount") or {}).get("uiAmount")
            if mint and mint not in CURRENCIES:
                out[mint] = float(amount or 0)
        return out

    before = held(meta.get("preTokenBalances"))
    after = held(meta.get("postTokenBalances"))

    moved = [(mint, after.get(mint, 0.0) - before.get(mint, 0.0))
             for mint in set(before) | set(after)
             if abs(after.get(mint, 0.0) - before.get(mint, 0.0)) > DUST]
    if len(moved) != 1:
        return None            # nothing moved, or too much did

    mint, delta = moved[0]
    if abs(sol_delta) < min_sol:
        return None            # a claim or a receipt, not a position

    # A sell's fraction is *of what it held*, so it cannot exceed 1 and a
    # rounding difference that says 1.0000001 is clamped. A buy's is not the
    # same measure - it is how much the position grew, and a wallet that
    # tripled its holding really did add 200%. Capping that would read three
    # different scale-ins as the same one.
    held_before = before.get(mint, 0.0)
    if held_before <= 0:
        fraction = None
    elif delta < 0:
        fraction = min(1.0, abs(delta) / held_before)
    else:
        fraction = delta / held_before

    signature = ((tx.get("transaction") or {}).get("signatures") or [""])[0]
    return Trade(
        signature=signature or str(tx.get("signature") or ""),
        wallet=wallet,
        side="buy" if delta > 0 else "sell",
        mint=mint,
        amount=abs(delta),
        balance_before=held_before,
        balance_after=after.get(mint, 0.0),
        fraction=round(fraction, 8) if fraction is not None else None,
        sol_delta=round(sol_delta, 9),
        at=int(tx.get("blockTime") or 0),
    )


def trades_since(wallet: str, since: str = "", limit: int = 40,
                 min_sol: float = MIN_TRADE_SOL) -> tuple[list[Trade], str, int]:
    """Everything the wallet has done since `since`, oldest first, the newest
    signature to poll from next time, and **how many transactions could not
    be read**.

    That third number is not bookkeeping. A throttled read and a quiet wallet
    produce the same empty list, and telling them apart is the difference
    between "this wallet has stopped trading" and "the node would not answer
    me". One of those is a fact about the wallet.

    **The cursor moves even when nothing parsed.** A wallet whose last ten
    transactions were all token transfers would otherwise be re-read forever,
    and that cost is paid every cycle on every wallet. It moves on a partial
    read too - what the caller does about the gap is the caller's decision,
    and for a copied signal the answer is to let it go, because a trade old
    enough to have been missed is old enough to be worthless.
    """
    rows = signatures(wallet, limit=limit, until=since)
    if not rows:
        return [], since, 0
    newest = rows[0].get("signature") or since

    wanted = [r["signature"] for r in rows
              if r.get("signature") and not r.get("err")]
    fetched, unread = transactions(wanted)
    found = [parse_trade(tx, wallet, min_sol=min_sol) for tx in fetched]
    trades = sorted((t for t in found if t), key=lambda t: t.at)
    return trades, newest, unread
