"""Moving averages and the rest, computed over the tick store.

The premise: memecoins are violently noisy, but noise is not the same as
structure being absent, and a moving average is the cheapest instrument for
telling one from the other.

This module is deliberately **pure and read-only**. It takes a list of ticks
and returns numbers. It does not decide anything, does not touch the database
and does not know what a position is. That is what lets several strategies be
scored against the same ticks at the same time, on paper, without any of them
being able to affect another - which is the whole point of collecting ticks in
the first place.

Two things it refuses to do:

- **It does not invent data.** An average over fewer ticks than it was asked
  for returns `None`, not an average of what happened to be there. A 20-period
  mean computed from 3 points is not a 20-period mean, and a strategy scored on
  one is being scored on noise.
- **It does not resample silently.** Ticks arrive irregularly, so every window
  here is counted in *seconds of wall clock*, not in rows. Ten ticks is ten
  ticks whether they span a minute or an hour, and treating those as the same
  window is how a backtest ends up measuring the poller rather than the market.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

Tick = dict          # {"at": int, "price": float, ...}


def window(ticks: Sequence[Tick], seconds: float, now: int | None = None) -> list[Tick]:
    """The ticks inside the last `seconds`, oldest first."""
    if not ticks:
        return []
    end = now if now is not None else int(ticks[-1]["at"])
    start = end - seconds
    return [t for t in ticks if start <= t["at"] <= end]


def mean(ticks: Sequence[Tick], seconds: float, min_ticks: int = 3,
         now: int | None = None) -> float | None:
    """A simple moving average over a *time* window.

    `None` when the window holds fewer than `min_ticks`, because an average of
    two points dressed up as a twenty-period mean is the most confident way to
    be wrong here.
    """
    inside = window(ticks, seconds, now)
    if len(inside) < max(1, min_ticks):
        return None
    return sum(t["price"] for t in inside) / len(inside)


def ema(ticks: Sequence[Tick], span: int) -> float | None:
    """Exponential moving average over the last `span` ticks.

    Counted in ticks rather than seconds, and that difference is the reason it
    is documented: an EMA is defined on a sequence, so it is only comparable
    between tokens whose ticks arrive at the same rate. Fine inside one token,
    misleading across a book polled at different cadences.
    """
    if len(ticks) < span or span < 2:
        return None
    prices = [t["price"] for t in ticks[-span:]]
    k = 2 / (span + 1)
    value = prices[0]
    for price in prices[1:]:
        value = price * k + value * (1 - k)
    return value


def change_pct(ticks: Sequence[Tick], seconds: float,
               now: int | None = None) -> float | None:
    """Percentage move across a time window, first tick to last."""
    inside = window(ticks, seconds, now)
    if len(inside) < 2:
        return None
    first, last = inside[0]["price"], inside[-1]["price"]
    if not first:
        return None
    return (last - first) / first * 100


def volatility_pct(ticks: Sequence[Tick], seconds: float,
                   now: int | None = None) -> float | None:
    """How far the price ranged in the window, as a share of its average.

    The number that decides whether a 5% trailing stop is a stop or a coin
    toss. If a token routinely ranges 8% in a minute, a 5% trail is not
    protecting a position - it is closing it on noise, and the paper record
    will show that as a string of small losses with no bad decision behind any
    of them.
    """
    inside = window(ticks, seconds, now)
    if len(inside) < 3:
        return None
    prices = [t["price"] for t in inside]
    average = sum(prices) / len(prices)
    if not average:
        return None
    return (max(prices) - min(prices)) / average * 100


def slope_pct_per_min(ticks: Sequence[Tick], seconds: float,
                      now: int | None = None) -> float | None:
    """Least-squares trend through the window, as percent per minute.

    A direction that a single first-to-last comparison cannot give: two tokens
    can move the same distance over a window while one climbed steadily and the
    other spiked and fell back.
    """
    inside = window(ticks, seconds, now)
    if len(inside) < 3:
        return None
    t0 = inside[0]["at"]
    xs = [(t["at"] - t0) / 60 for t in inside]
    ys = [t["price"] for t in inside]
    n = len(xs)
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom == 0 or not mean_y:
        return None
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denom
    return slope / mean_y * 100


@dataclass(frozen=True)
class Snapshot:
    """Everything this module can say about one token, at one moment.

    Assembled once per evaluation so every strategy scoring the same token sees
    identical numbers. Two strategies disagreeing is interesting; two
    strategies disagreeing because they read the ticks a second apart is noise
    that looks like a finding.
    """
    token: str
    price: float | None = None
    fast: float | None = None          # short moving average
    slow: float | None = None          # long moving average
    change_1m: float | None = None
    change_5m: float | None = None
    volatility_1m: float | None = None
    slope_5m: float | None = None
    ticks: int = 0

    @property
    def crossed_up(self) -> bool | None:
        """Fast above slow - the plainest trend reading there is."""
        if self.fast is None or self.slow is None:
            return None
        return self.fast > self.slow

    @property
    def trail_is_noise(self) -> bool | None:
        """Is a stop tighter than this token's ordinary minute-to-minute range?

        Answered by the caller passing its trail percentage to
        `noise_swamps_trail`; kept here as the question worth asking.
        """
        return None

    def noise_swamps_trail(self, trail_pct: float) -> bool | None:
        if self.volatility_1m is None or not trail_pct:
            return None
        return self.volatility_1m > trail_pct


def snapshot(token: str, ticks: Sequence[Tick], fast_sec: float = 60,
             slow_sec: float = 300, now: int | None = None) -> Snapshot:
    if not ticks:
        return Snapshot(token=token)
    return Snapshot(
        token=token,
        price=ticks[-1]["price"],
        fast=mean(ticks, fast_sec, now=now),
        slow=mean(ticks, slow_sec, now=now),
        change_1m=change_pct(ticks, 60, now=now),
        change_5m=change_pct(ticks, 300, now=now),
        volatility_1m=volatility_pct(ticks, 60, now=now),
        slope_5m=slope_pct_per_min(ticks, 300, now=now),
        ticks=len(ticks),
    )
