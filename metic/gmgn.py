"""The GMGN client, kept deliberately small.

In MemeSol this module did everything - watching wallets, reading holdings,
judging tokens. Here it does almost nothing, on purpose: **GMGN is for sending
orders**, and its rate limiter is the scarcest resource this project has. The
chain is free to watch and the trending list is one call for a hundred tokens,
so those are the only two reads that happen at all.

Every lesson from the other project is carried over rather than relearned:

- `--raw` and explicit UTF-8, because memecoin tickers are full of emoji and
  the console locale decodes them into a crash.
- The executable is resolved with `shutil.which`, because npm installs
  `gmgn-cli.CMD` on Windows and `shell=False` will not find it by the bare name.
- 429 sets a cooldown rather than triggering a retry: every request sent during
  one extends the ban.
- An empty reply is a typed error, never an empty result standing in for one.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from functools import lru_cache
from typing import Any

from . import config, store
from .errors import BadResponse, CliFailed, NotConfigured, RateLimited

SOL_MINT = "So11111111111111111111111111111111111111112"
SOL_DECIMALS = 9

_cooldown_until: float = 0.0

#: Matched narrowly. A successful payload is full of base58 addresses and
#: numbers, and "429" appears in them constantly - scanning one for it reads a
#: perfect response as a ban.
_RATE_LIMITED = re.compile(r"HTTP 429|code=429|RATE_LIMIT_[A-Z]+|\"code\"\s*:\s*429")


@lru_cache(maxsize=4)
def _resolve(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for suffix in (".cmd", ".exe", ".bat"):
        found = shutil.which(name + suffix)
        if found:
            return found
    return name


def cooldown_remaining() -> int:
    """Seconds before it is safe to call - across every process sharing this IP.

    The in-memory value alone is not enough: the ban belongs to the address,
    and the runner, the dashboard and anything run by hand all leave from it.
    """
    local = max(0, int(_cooldown_until - time.time()))
    return max(local, store.shared_cooldown())


def _note_rate_limit(payload: str) -> RateLimited:
    global _cooldown_until
    match = re.search(r'"reset_at"\s*:\s*(\d+)', payload)
    reset_at = int(match.group(1)) if match else None
    _cooldown_until = float(reset_at) if reset_at else time.time() + 60
    store.note_cooldown(_cooldown_until, "gmgn")
    return RateLimited(payload.strip()[:300] or "rate limited", reset_at)


def _extract_json(text: str | None) -> Any:
    text = (text or "").strip()
    if not text:
        raise BadResponse("gmgn-cli exited cleanly and wrote nothing")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = min((i for i in (text.find("{"), text.find("[")) if i != -1), default=-1)
    if start == -1:
        raise BadResponse(f"no JSON in output: {text[:200]}")
    try:
        value, _ = json.JSONDecoder().raw_decode(text[start:])
        return value
    except json.JSONDecodeError as exc:
        raise BadResponse(f"unparseable output: {text[:200]}") from exc


def run(*args: str, timeout: int = 60) -> Any:
    remaining = cooldown_remaining()
    if remaining:
        raise RateLimited(f"in cooldown for another {remaining}s",
                          int(_cooldown_until))

    try:
        done = subprocess.run(
            [_resolve(config.GMGN_CLI), *args, "--raw"],
            capture_output=True, text=True, timeout=timeout, shell=False,
            encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise NotConfigured(
            "gmgn-cli is not on PATH - `npm install -g gmgn-cli`") from exc
    except subprocess.TimeoutExpired as exc:
        raise CliFailed(" ".join(args), -1, f"timed out after {timeout}s") from exc

    blob = f"{done.stdout or ''}\n{done.stderr or ''}"
    if done.returncode != 0:
        if _RATE_LIMITED.search(blob):
            raise _note_rate_limit(blob)
        if "401" in blob or "403" in blob:
            raise NotConfigured(
                "GMGN refused the credentials. Check `gmgn-cli config --check`, "
                "and check traffic is not leaving over IPv6 - that is the usual "
                "cause of a 401 with a valid key.")
        raise CliFailed(" ".join(args), done.returncode, done.stderr or done.stdout)

    payload = _extract_json(done.stdout)
    if isinstance(payload, dict):
        code = payload.get("code")
        if code not in (None, 0, 200):
            message = str(payload.get("message") or payload.get("error") or payload)
            if code == 429 or _RATE_LIMITED.search(message):
                raise _note_rate_limit(json.dumps(payload))
            raise BadResponse(f"gmgn-cli {' '.join(args)}: {message[:300]}")
        if "data" in payload and isinstance(payload["data"], (dict, list)):
            return payload["data"]
    return payload


def is_configured() -> bool:
    try:
        done = subprocess.run(
            [_resolve(config.GMGN_CLI), "config", "--check"],
            capture_output=True, text=True, timeout=20, shell=False,
            encoding="utf-8", errors="replace")
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def trending(interval: str = "1h", limit: int = 100) -> list[dict]:
    """The trending tokens, fully described.

    The whole screening surface in one call: a hundred tokens carrying
    liquidity, market cap, age, holders, concentration, safety fields, sniper
    and bundler and bot counts, and the price move by window. A hundred costs
    what ten costs, so there is no reason to ask for fewer.
    """
    payload = run("market", "trending", "--chain", config.CHAIN,
                  "--interval", interval, "--limit", str(max(1, min(int(limit), 100))))
    if isinstance(payload, dict):
        payload = (payload.get("rank") or payload.get("list")
                   or payload.get("data") or [])
    if not isinstance(payload, list):
        raise BadResponse("market trending: expected a list")
    return payload


def token_info(address: str) -> dict:
    payload = run("token", "info", "--chain", config.CHAIN, "--address", address)
    if isinstance(payload, list):
        payload = payload[0] if payload else {}
    if not isinstance(payload, dict):
        raise BadResponse("token info: expected an object")
    return payload


def price_of(address: str) -> float:
    """Current USD price, or raise. Never 0 standing in for unknown.

    `price` comes back as an *object* carrying the price alongside every volume
    window, not as a number - the obvious `float(info["price"])` raises
    `TypeError`, which is not a `MemeSolError` and so nothing catches it.
    """
    info = token_info(address)
    candidates: list[Any] = []
    for key in ("price", "price_usd", "usd_price"):
        value = info.get(key)
        if isinstance(value, dict):
            candidates += [value.get("price_usd"), value.get("price")]
        else:
            candidates.append(value)
    for value in candidates:
        if value in (None, "", 0, "0") or isinstance(value, (dict, list)):
            continue
        try:
            price = float(value)
        except (TypeError, ValueError):
            continue
        if price > 0:
            return price
    raise BadResponse(f"no usable price for {address}")


_sol_price: tuple[float, float] = (0.0, 0.0)


def sol_price(ttl_sec: int = 300) -> float:
    """SOL in USD, cached. The one price everything else is denominated in."""
    global _sol_price
    price, fetched = _sol_price
    if price and (time.time() - fetched) < ttl_sec:
        return price
    try:
        price = price_of(SOL_MINT)
        _sol_price = (price, time.time())
        return price
    except (BadResponse, CliFailed, NotConfigured, RateLimited):
        if price:
            return price          # a stale price beats no price
        raise


def to_lamports(sol: float) -> int:
    return int(round(sol * 10 ** SOL_DECIMALS))
