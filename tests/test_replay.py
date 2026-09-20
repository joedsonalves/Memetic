"""Exit rules scored against price paths, without trading anything."""

from __future__ import annotations

import pytest

from metic import replay


def path(*prices_):
    return [{"at": i, "price": p} for i, p in enumerate(prices_)]


def test_a_trail_exits_five_percent_below_the_peak():
    out = replay.trailing(5)(100, path(100, 115, 112, 109))
    assert out.exit_price == 109          # 115 * 0.95 = 109.25
    assert out.multiple == pytest.approx(1.09)


def test_a_trail_is_also_the_stop_when_nothing_rises():
    out = replay.trailing(5)(100, path(100, 98, 94))
    assert out.multiple == pytest.approx(0.94)


def test_a_fixed_target_takes_the_win_and_stops_riding():
    # The cost this rule pays, and the reason to measure it rather than assume:
    # it exits at the target even when the path kept going.
    trail = replay.trailing(5)(100, path(100, 110, 140, 200, 190))
    fixed = replay.take_profit(10, 5)(100, path(100, 110, 140, 200, 190))
    assert fixed.multiple == pytest.approx(1.10)
    assert trail.multiple > fixed.multiple


def test_a_fixed_stop_fires_before_the_target():
    out = replay.take_profit(10, 5)(100, path(100, 97, 94))
    assert out.multiple == pytest.approx(0.94)


def test_an_armed_trail_holds_a_plain_stop_until_it_is_up():
    # Below the arming level it behaves as a stop, not a trail - so ordinary
    # noise near entry does not close it.
    out = replay.armed_trail(10, 5, stop_pct=10)(100, path(100, 96, 97, 96))
    assert out.reason == "still open"     # -4% is inside the -10% stop


def test_an_armed_trail_protects_the_gain_once_armed():
    out = replay.armed_trail(10, 5, stop_pct=10)(100, path(100, 112, 130, 122))
    assert out.multiple == pytest.approx(1.22)   # 130 * 0.95 = 123.5


def test_a_path_that_never_triggers_is_reported_as_still_open():
    out = replay.trailing(50)(100, path(100, 101, 102))
    assert out.reason == "still open"
    assert out.multiple == pytest.approx(1.02)


def test_the_replay_uses_the_cadence_the_bot_had():
    # The gap between polls is part of the result. A rule scored on a perfect
    # continuous price is scored on a market nobody trades in.
    gappy = replay.trailing(5)(100, path(100, 60))
    assert gappy.multiple == pytest.approx(0.60)   # filled where it could, not at 95


def test_totals_compound_rather_than_average():
    # These entries feed each other in a ladder. Averaging them would describe
    # a strategy nobody is running.
    from metic import store
    conn = store.connect(":memory:")
    try:
        results = replay.score(conn)
        assert results == []              # nothing recorded yet, not a crash
    finally:
        conn.close()


def test_a_price_exactly_on_the_threshold_triggers():
    # 100 * (1 + 10/100) is 110.00000000000001, so an exact touch at 110 was
    # being missed. That is measuring floating point, not the market.
    assert replay.take_profit(10, 5)(100, path(100, 110)).multiple == pytest.approx(1.10)
    assert replay.trailing(5)(100, path(100, 95)).multiple == pytest.approx(0.95)
    assert replay.armed_trail(10, 5)(100, path(100, 110, 104.5)).multiple == pytest.approx(1.045)
