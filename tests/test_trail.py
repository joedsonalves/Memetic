"""What a 5% trailing stop actually does, in both directions."""

from __future__ import annotations

import json

import pytest

from metic.trail import Trail, condition_orders, exit_multiple


def test_a_trail_is_also_the_stop_loss():
    # The peak starts at entry, so a position that only falls stops at -5%.
    trail = Trail(entry=100.0, pct=5.0)
    assert trail.update(98.0) is False
    assert trail.update(95.0) is True
    assert trail.outcome() == pytest.approx(0.95)


def test_from_a_fifteen_percent_peak_it_exits_at_9_25_not_10():
    # The correction worth carrying: the 5% comes off the peak, not the entry.
    trail = Trail(entry=100.0, pct=5.0)
    trail.update(115.0)
    assert trail.stop == pytest.approx(109.25)
    assert trail.update(109.24) is True
    assert exit_multiple(15, 5) == pytest.approx(1.0925)


def test_the_gap_widens_with_the_size_of_the_move():
    assert exit_multiple(100, 5) == pytest.approx(1.90)   # +90%, not +95%


def test_a_new_high_moves_the_stop_up_and_never_down():
    trail = Trail(entry=100.0, pct=5.0)
    trail.update(120.0)
    high = trail.stop
    trail.update(110.0)
    assert trail.stop == high


def test_a_missing_price_is_not_a_fall():
    # One bad tick must not close every position.
    assert Trail(entry=100.0, pct=5.0).update(0.0) is False


def test_the_order_is_one_suborder_with_only_a_drawdown():
    # price_scale is deliberately absent: supplying it makes the trail wait
    # for a drop before arming, and an unarmed trail is no stop at all.
    orders = json.loads(condition_orders(5))
    assert len(orders) == 1
    assert orders[0]["order_type"] == "loss_stop_trace"
    assert orders[0]["drawdown_rate"] == "5"
    assert "price_scale" not in orders[0]
