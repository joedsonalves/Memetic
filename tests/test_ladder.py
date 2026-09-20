"""The compounding, proved against the numbers I worked out by hand."""

from __future__ import annotations

import pytest

from metic.ladder import Ladder, project


def test_ten_entries_at_five_percent_turn_one_into_1_628():
    # The arithmetic the whole strategy rests on: 100 SOL, a 1% stake, ten
    # rungs each returning +5%, compounding on each other.
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=10)
    for _ in range(10):
        ladder.open()
        ladder.close_at(1.05)
    assert ladder.next_stake == pytest.approx(1.628, abs=0.001)
    assert ladder.realized == pytest.approx(0.628, abs=0.001)


def test_a_loss_compounds_downward_the_same_way():
    ladder = Ladder(token="X", opening_stake=1.0)
    ladder.open()
    ladder.close_at(0.95)
    assert ladder.next_stake == pytest.approx(0.95)
    ladder.open()
    assert ladder.rungs[-1].stake == pytest.approx(0.95)


def test_fees_come_out_of_the_ladder_not_out_of_nowhere():
    # At a 5% target, friction is a large share of the result. A compounding
    # model that ignores it is a model that always works.
    clean = Ladder(token="X", opening_stake=1.0)
    charged = Ladder(token="X", opening_stake=1.0)
    for _ in range(10):
        clean.open(); clean.close_at(1.05)
        charged.open(); charged.close_at(1.05, fee_pct=1.0)
    assert clean.next_stake > charged.next_stake
    assert charged.fees_paid > 0
    # 1% a side against a 5% edge is most of it.
    assert charged.next_stake < clean.next_stake * 0.95


def test_the_ladder_stops_at_its_floor():
    # Compounding downward forever is how a bankroll dies without any single
    # trade looking like the problem.
    ladder = Ladder(token="X", opening_stake=1.0, floor_pct=50.0)
    for _ in range(20):
        if ladder.why_not():
            break
        ladder.open()
        ladder.close_at(0.8)
    assert not ladder.running
    assert "floor" in ladder.stopped
    assert ladder.next_stake < 0.5


def test_the_rung_cap_is_respected():
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=3)
    for _ in range(3):
        ladder.open(); ladder.close_at(1.05)
    assert "3 rungs used" in ladder.why_not()
    with pytest.raises(ValueError):
        ladder.open()


def test_only_one_rung_is_open_at_a_time():
    # An open rung has not returned anything yet, so there is nothing to
    # compound onto. Guessing would be inventing capital.
    ladder = Ladder(token="X", opening_stake=1.0)
    ladder.open()
    assert ladder.why_not() == "a rung is still open"
    with pytest.raises(ValueError):
        ladder.open()


def test_a_stake_ceiling_caps_a_running_ladder():
    ladder = Ladder(token="X", opening_stake=1.0, max_stake=1.2, max_rungs=20)
    for _ in range(10):
        ladder.open(); ladder.close_at(1.10)
    assert ladder.next_stake == pytest.approx(1.2)


def test_projection_matches_a_run_of_the_real_thing():
    projected = project(1.0, 10, 1.05)
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=10)
    for _ in range(10):
        ladder.open(); ladder.close_at(1.05)
    assert projected[-1] == pytest.approx(ladder.next_stake, abs=1e-6)
