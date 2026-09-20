"""Reasons to stop trading a token that have nothing to do with its price."""

from __future__ import annotations

from metic.guard import Floor, check_entry, check_open_ladder

FLOOR = Floor()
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
