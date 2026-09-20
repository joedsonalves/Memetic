"""The trailing stop, and what it actually does at 5%.

One order does two jobs, and that is the whole reason this strategy is only one
order per entry rather than two.

A trailing stop tracks the highest price seen since entry and sells when the
price falls `pct` below that peak. The peak **starts at the entry price**, so:

- if the price never rises, the peak is the entry and it sells at −5%. It is a
  stop-loss.
- if the price runs to +15%, the peak is +15% and it sells at 115 × 0.95 =
  **+9.25%**. It is profit protection.

That second number is the correction worth carrying: from a +15% peak the exit
is **+9.25%, not +10%**. The 5% comes off the peak, not off the entry, and the
gap widens as the move gets bigger - from a +100% peak the exit is +90%, not
+95%.

GMGN implements exactly this as `loss_stop_trace` with `drawdown_rate`, and it
attaches to the buy request. No second call.
"""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass
class Trail:
    """A trailing stop being tracked locally, in price terms."""
    entry: float
    pct: float
    peak: float = 0.0

    def __post_init__(self) -> None:
        # The peak starts at entry, which is what makes one order also a
        # stop-loss. Starting it at zero would mean nothing ever triggers.
        self.peak = max(self.peak, self.entry)

    @property
    def stop(self) -> float:
        """The price it would sell at, right now."""
        return self.peak * (1 - self.pct / 100)

    def update(self, price: float) -> bool:
        """Feed a price. True when this one should close the position."""
        if price <= 0:
            return False        # a missing price is not a fall
        if price > self.peak:
            self.peak = price
            return False
        return price <= self.stop

    def outcome(self) -> float:
        """The multiple the position would return if it stopped out now."""
        return (self.stop / self.entry) if self.entry else 0.0


def exit_multiple(peak_gain_pct: float, trail_pct: float) -> float:
    """What a trail returns after a peak of `peak_gain_pct`.

    The function that settles the +9.25%-not-+10% argument without anybody
    having to do it in their head.
    """
    peak = 1 + peak_gain_pct / 100
    return peak * (1 - trail_pct / 100)


def condition_orders(trail_pct: float, sell_ratio: int = 100) -> str:
    """The JSON GMGN wants, attached to the buy.

    One sub-order, not two: `loss_stop_trace` with only a `drawdown_rate` is a
    pure trail from the running peak, which covers the downside and the upside
    with the same rule. `price_scale` is deliberately omitted - supplying it
    would make the trail wait for a drop of that size before it arms, and an
    unarmed trail on a position that only ever falls is no stop at all.
    """
    return json.dumps([{
        "order_type": "loss_stop_trace",
        "side": "sell",
        "sell_ratio": str(int(sell_ratio)),
        "drawdown_rate": str(_clean(trail_pct)),
    }])


def _clean(value: float) -> str:
    text = f"{float(value):g}"
    return text
