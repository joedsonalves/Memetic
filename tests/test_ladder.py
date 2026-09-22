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


def test_the_entry_cap_is_respected():
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=3)
    for _ in range(3):
        ladder.open(); ladder.close_at(1.05)
    assert "3 entries used" in ladder.why_not()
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


# --- counting wins instead of entries -----------------------------------

def test_a_ladder_can_be_capped_by_wins_rather_than_entries():
    # Fifteen entries includes the losses; fifteen wins is a target. They are
    # different instructions and this one says which.
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=0, max_wins=3)
    for multiple in (1.05, 0.95, 1.05, 0.95, 1.05):
        ladder.open()
        ladder.close_at(multiple)
    assert ladder.wins == 3
    assert ladder.losses == 2
    assert "3 wins reached" in ladder.why_not()


def test_losses_do_not_count_against_a_wins_cap():
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=0, max_wins=2)
    for _ in range(6):
        ladder.open()
        ladder.close_at(0.95)
    assert ladder.wins == 0
    assert ladder.why_not() == ""          # still allowed to try


def test_both_caps_can_run_together_and_the_first_one_wins():
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=4, max_wins=10)
    for _ in range(4):
        ladder.open(); ladder.close_at(1.05)
    assert "4 entries used" in ladder.why_not()


# --- abandoning a token --------------------------------------------------

def test_a_total_loss_abandons_the_token_rather_than_staking_again():
    # With a 5% trail a losing rung comes back at about 95%. Coming back with
    # almost nothing means the stop never executed - the token could not be
    # sold - and staking the remainder into the same trap pays twice for the
    # same lesson.
    ladder = Ladder(token="X", opening_stake=1.0)
    ladder.open()
    ladder.close_at(0.02, reason="stop did not execute")
    assert ladder.abandoned
    assert "could not be sold" in ladder.abandoned
    with pytest.raises(ValueError):
        ladder.open()


def test_an_ordinary_stopped_out_loss_does_not_abandon():
    ladder = Ladder(token="X", opening_stake=1.0)
    ladder.open()
    ladder.close_at(0.95, reason="trailing stop")
    assert ladder.abandoned == ""
    assert ladder.why_not() == ""


def test_the_rug_threshold_is_configurable_and_can_be_switched_off():
    ladder = Ladder(token="X", opening_stake=1.0, rug_return_pct=0)
    ladder.open()
    ladder.close_at(0.0)
    assert ladder.abandoned == ""


def test_abandoning_is_not_the_same_as_stopping():
    # A stopped ladder is finished for the day; an abandoned token is one to
    # stay away from. Tomorrow should treat them differently.
    ladder = Ladder(token="X", opening_stake=1.0)
    ladder.abandon("liquidity drained")
    assert ladder.abandoned == "liquidity drained"
    assert ladder.stopped == ""
    assert "liquidity drained" in ladder.why_not()


def test_abandoning_leaves_an_open_rung_alone():
    # Abandoning means opening nothing new, not walking away from money already
    # in the market. The trailing stop still governs it.
    ladder = Ladder(token="X", opening_stake=1.0)
    rung = ladder.open()
    ladder.abandon("liquidity drained")
    assert ladder.open_rung is rung
    ladder.close_at(1.05)
    assert ladder.realized > 0


# --- the fee is taken once ------------------------------------------------
#
# The dashboard showed "Realised today" of +4.68 SOL beside "Realised all" of
# +3.42 on a book where every trade was from today, with the missing 1.26
# sitting in the fees card. `result` is stored net; `realized_all` subtracted
# the fee a second time. Nothing here had pinned which one it was.

def test_close_stores_a_result_that_is_already_net():
    ladder = Ladder(token="X", opening_stake=1.0)
    ladder.open()
    rung = ladder.close(returned=1.10, fees=0.04)
    assert rung.result == pytest.approx(1.06)
    assert rung.fees == pytest.approx(0.04)


def test_pnl_does_not_take_the_fee_again():
    """Subtracting `fees` here looks exactly like the right thing to do and
    costs the fee twice."""
    ladder = Ladder(token="X", opening_stake=1.0)
    ladder.open()
    rung = ladder.close(returned=1.10, fees=0.04)
    assert rung.pnl == pytest.approx(0.06)


def test_an_entry_that_did_not_cover_its_fee_is_not_a_win():
    """It sold for more than the stake and still lost money."""
    ladder = Ladder(token="X", opening_stake=1.0)
    ladder.open()
    rung = ladder.close(returned=1.02, fees=0.04)
    assert rung.pnl < 0
    assert not rung.won


def test_the_ladder_total_is_the_sum_of_the_net_results():
    ladder = Ladder(token="X", opening_stake=1.0)
    ladder.open(); ladder.close(returned=1.10, fees=0.04)
    assert ladder.realized == pytest.approx(0.06)
    assert ladder.fees_paid == pytest.approx(0.04)


# --- giving up on a token after a loss -----------------------------------
#
# A budget a ladder spends (max_rungs, max_wins) against a rule that ends it
# on evidence. Joedson asked for the second kind: a window of 15 entries that
# stops at the first red.

def test_one_red_ends_the_ladder():
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=15, max_losses=1)
    ladder.open()
    ladder.close(returned=0.90)
    assert ladder.losses == 1
    assert "giving up on this token" in ladder.why_not()
    assert ladder.stopped


def test_a_win_does_not_count_toward_it():
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=15, max_losses=1)
    for _ in range(3):
        ladder.open()
        ladder.close(returned=1.20)
    assert ladder.losses == 0
    assert ladder.why_not() == ""


def test_the_window_still_runs_to_its_budget_when_it_is_off():
    """0 = off. A loss then costs a rung and nothing more, which is how the
    ladder has always worked."""
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=15, max_losses=0)
    ladder.open()
    ladder.close(returned=0.90)
    assert ladder.losses == 1
    assert ladder.why_not() == ""


def test_a_budget_of_more_than_one_loss_is_allowed():
    # the stake compounds down after the first loss, so the second entry has
    # to come back with less than 0.90 to be a loss of its own
    ladder = Ladder(token="X", opening_stake=1.0, max_rungs=15, max_losses=2,
                    floor_pct=0)
    ladder.open(); ladder.close(returned=0.90)
    assert ladder.losses == 1
    assert ladder.why_not() == ""
    ladder.open(); ladder.close(returned=0.50)
    assert ladder.losses == 2
    assert "2 losing entries" in ladder.why_not()


def test_an_entry_that_only_covered_its_fee_is_not_a_loss():
    """`won` is `result > stake` and `result` is already net, so an entry that
    came back level is neither. It must not end the ladder."""
    ladder = Ladder(token="X", opening_stake=1.0, max_losses=1)
    ladder.open()
    ladder.close(returned=1.0, fees=0.0)
    assert ladder.losses == 0
    assert ladder.why_not() == ""


def test_it_ships_off():
    from metic.settings import BY_KEY
    assert BY_KEY["MAX_LOSSES_PER_TOKEN"].default == 0
