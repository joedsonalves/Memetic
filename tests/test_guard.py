"""Reasons to stop trading a token that have nothing to do with its price."""

from __future__ import annotations

from metic.guard import Floor, check_entry, check_open_ladder

#: Pinned on purpose. These tests are about what the rules DO, not about what
#: the defaults happen to be this month - a test that breaks when a threshold
#: is retuned is testing the threshold, and the whole project exists to retune
#: thresholds.
FLOOR = Floor(min_liquidity_usd=20_000, max_liquidity_usd=0,
              min_market_cap_usd=50_000, min_age_min=15)
GOOD = {"liquidity": 50_000, "market_cap": 200_000, "age_min": 60,
        "is_honeypot": False}


def test_a_healthy_token_passes():
    assert check_entry(GOOD, FLOOR)


def test_thin_liquidity_is_refused():
    verdict = check_entry({**GOOD, "liquidity": 12_000}, FLOOR)
    assert not verdict.ok
    assert not verdict.abandon          # thin, not drained


def test_drained_liquidity_abandons_rather_than_refusing():
    verdict = check_entry({**GOOD, "liquidity": 3_000}, FLOOR)
    assert not verdict.ok
    assert verdict.abandon
    assert "drained" in verdict.reason


def test_unknown_liquidity_never_passes():
    # A token that cannot be measured is a token whose exit cannot be priced.
    assert not check_entry({**GOOD, "liquidity": None}, FLOOR)


def test_a_young_token_waits():
    assert not check_entry({**GOOD, "age_min": 4}, FLOOR)


def test_a_small_market_cap_is_refused():
    assert not check_entry({**GOOD, "market_cap": 20_000}, FLOOR)


def test_a_honeypot_is_abandoned_not_merely_refused():
    assert check_entry({**GOOD, "is_honeypot": True}, FLOOR).abandon


# --- a ladder already running is judged more loosely --------------------

def test_a_running_ladder_is_not_abandoned_over_market_cap():
    # It does not need the token to still be attractive, only sellable.
    verdict = check_open_ladder({**GOOD, "market_cap": 1_000}, FLOOR)
    assert verdict.ok


def test_a_running_ladder_pauses_when_liquidity_slips():
    verdict = check_open_ladder({**GOOD, "liquidity": 12_000}, FLOOR)
    assert not verdict.ok
    assert not verdict.abandon


def test_a_running_ladder_is_abandoned_when_the_pool_drains():
    verdict = check_open_ladder({**GOOD, "liquidity": 2_000}, FLOOR)
    assert not verdict.ok
    assert verdict.abandon


def test_the_two_floors_are_deliberately_different():
    # One number for both would abandon and re-enter a token hovering at the
    # boundary, over and over.
    assert FLOOR.abandon_liquidity_usd < FLOOR.min_liquidity_usd


def test_liquidity_above_the_ceiling_is_refused():
    """The useful half of the range is the low half. Above $60k a token
    reached +50% only 2% of the time - the move has already happened."""
    floor = Floor(min_liquidity_usd=8_000, max_liquidity_usd=60_000,
                  min_market_cap_usd=0, min_age_min=0)
    verdict = check_entry({**GOOD, "liquidity": 90_000}, floor)
    assert not verdict.ok
    assert verdict.code == "liquidity_deep"
    assert not verdict.abandon          # deep, not broken - it may thin out


def test_a_zero_ceiling_means_no_ceiling():
    floor = Floor(min_liquidity_usd=8_000, max_liquidity_usd=0,
                  min_market_cap_usd=0, min_age_min=0)
    assert check_entry({**GOOD, "liquidity": 5_000_000}, floor)


def test_the_ceiling_does_not_touch_a_running_ladder():
    """check_open_ladder asks whether a held token is still SELLABLE. Deep
    liquidity is the one thing that never makes it less so."""
    floor = Floor(min_liquidity_usd=8_000, max_liquidity_usd=60_000)
    assert check_open_ladder({**GOOD, "liquidity": 900_000}, floor)
