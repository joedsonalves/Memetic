"""Named sets of settings.

A preset writes a lot of fields at once, so most of these are about what it
must NOT be able to write.
"""

from __future__ import annotations

import pytest

from metic import presets, settings, store


@pytest.fixture()
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


def test_every_preset_writes_only_real_settings():
    """A preset written against a setting that was later renamed should cost
    the rename, not the dashboard."""
    for name in presets.PRESETS:
        for key in presets.applicable(name):
            assert key in settings.BY_KEY, f"{name} writes unknown {key}"


def test_no_preset_touches_money(conn):
    """Switching strategy must not resize a bet."""
    settings.save(conn, {"BANKROLL_SOL": 42.0, "STAKE_PCT": 3.0})
    for name in presets.PRESETS:
        presets.apply(conn, name)
    s = settings.load(conn)
    assert s.bankroll_sol == 42.0
    assert s.stake_pct == 3.0


def test_no_preset_can_turn_live_trading_on(conn):
    settings.save(conn, {"LIVE_TRADING": 0})
    for name in presets.PRESETS:
        presets.apply(conn, name)
    assert not settings.load(conn).live_trading


def test_no_preset_touches_a_safety_floor(conn):
    """A floor that exists to stop us buying a known honeypot moves on
    purpose or not at all."""
    settings.save(conn, {"MAX_RUG_RATIO": 0.3, "SKIP_WASH_TRADING": 1})
    for name in presets.PRESETS:
        presets.apply(conn, name)
    s = settings.load(conn)
    assert s.max_rug_ratio == 0.3
    assert s.skip_wash_trading


def test_no_preset_touches_the_control_group(conn):
    """It is the only thing that can tell us a preset was wrong."""
    settings.save(conn, {"CONTROL_PCT": 20.0})
    for name in presets.PRESETS:
        presets.apply(conn, name)
    assert settings.load(conn).control_pct == 20.0


def test_a_preset_does_change_the_floor(conn):
    settings.save(conn, {"MIN_LIQUIDITY_USD": 99_999.0})
    changed = presets.apply(conn, "measured")
    assert "MIN_LIQUIDITY_USD" in changed
    assert settings.load(conn).min_liquidity_usd == 8_000.0


def test_applying_the_same_preset_twice_changes_nothing_the_second_time(conn):
    presets.apply(conn, "measured")
    assert presets.apply(conn, "measured") == []


def test_an_unknown_preset_writes_nothing(conn):
    settings.save(conn, {"MIN_LIQUIDITY_USD": 99_999.0})
    assert presets.apply(conn, "invented") == []
    assert settings.load(conn).min_liquidity_usd == 99_999.0


def test_every_preset_says_why(conn):
    """A preset is a claim. One nobody can justify does not get added."""
    for row in presets.describe():
        assert len(row["why"]) > 60, row["key"]
        assert row["fields"] > 0


def test_collect_opens_the_judgement_floors_and_not_the_safety_ones(conn):
    presets.apply(conn, "collect")
    s = settings.load(conn)
    assert s.max_liquidity_usd == 0      # ceiling off
    assert s.min_swaps_rate == 0         # activity gate off
    assert s.max_rug_ratio > 0           # safety untouched
    assert s.min_looks == 2              # still not bought on a first look
