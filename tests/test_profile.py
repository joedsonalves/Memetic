"""What a day trader looks like on the chain.

The most arguable thing in this project, so every case here is arithmetic
over a list of trades and nothing reaches the network.
"""

from __future__ import annotations

import time

import pytest

from metic import chain, hunt, store, wallets
from metic.settings import FIELDS, Settings

A = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
B = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
T1 = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"
T2 = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"

#: Real wall-clock time, not a fixed stamp. `profile_one` reads the chain
#: and measures against `time.time()`, so a fixture pinned to 2023 falls
#: outside every window and every wallet measures to nothing - which looks
#: exactly like a wallet that does not trade.
NOW = int(time.time())


def make_settings(**overrides):
    values = {f.key: f.default for f in FIELDS}
    values.update({k.upper(): v for k, v in overrides.items()})
    return Settings(values)


@pytest.fixture()
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


def buy(token=T1, sol=1.0, at=NOW, qty=1_000.0, held=0.0, wallet=A):
    return chain.Trade(signature=f"b{at}{token[:4]}", wallet=wallet, side="buy",
                       mint=token, amount=qty, balance_before=held,
                       balance_after=held + qty, fraction=None,
                       sol_delta=-sol, at=at)


def sell(token=T1, sol=1.0, at=NOW, qty=1_000.0, held=1_000.0, left=0.0,
         wallet=A):
    return chain.Trade(signature=f"s{at}{token[:4]}", wallet=wallet, side="sell",
                       mint=token, amount=qty, balance_before=held,
                       balance_after=left, fraction=1.0, sol_delta=sol, at=at)


def cycle(token=T1, at=NOW, cost=1.0, back=1.1, minutes=5):
    """One complete buy -> sell, staking `cost` and getting `back`."""
    return [buy(token=token, sol=cost, at=at),
            sell(token=token, sol=back, at=at + minutes * 60)]


# --- pairing trades into cycles ------------------------------------------

def test_a_buy_and_a_full_sell_is_one_round_trip():
    done, orphans = hunt.round_trips(cycle())
    assert len(done) == 1
    assert orphans == []
    assert done[0].hold_min == pytest.approx(5.0)
    assert done[0].pct == pytest.approx(10.0)


def test_a_loss_is_a_completed_round_trip_too():
    done, _ = hunt.round_trips(cycle(cost=1.0, back=0.8))
    assert done[0].pct == pytest.approx(-20.0)


def test_a_position_still_held_is_not_a_round_trip():
    """Somebody who bought three things and is still holding them has not
    shown a single completed decision."""
    done, orphans = hunt.round_trips([buy()])
    assert done == []
    assert orphans == []


def test_scaling_in_before_selling_is_still_one_cycle():
    """The hold runs from the FIRST buy, and the cost is everything staked."""
    trades = [buy(sol=1.0, at=NOW, qty=1_000, held=0),
              buy(sol=2.0, at=NOW + 120, qty=2_000, held=1_000),
              sell(sol=4.5, at=NOW + 600, qty=3_000, held=3_000, left=0)]
    done, _ = hunt.round_trips(trades)
    assert len(done) == 1
    assert done[0].cost_sol == pytest.approx(3.0)
    assert done[0].pct == pytest.approx(50.0)
    assert done[0].hold_min == pytest.approx(10.0)


def test_selling_in_pieces_closes_on_the_last_one():
    trades = [buy(sol=1.0, qty=1_000, held=0),
              sell(sol=0.6, at=NOW + 60, qty=500, held=1_000, left=500),
              sell(sol=0.7, at=NOW + 300, qty=500, held=500, left=0)]
    done, _ = hunt.round_trips(trades)
    assert len(done) == 1
    assert done[0].proceeds_sol == pytest.approx(1.3)
    assert done[0].hold_min == pytest.approx(5.0)


def test_dust_left_behind_still_counts_as_closed():
    """Routers and rent leave a remainder, so 'sold everything' almost never
    reconstructs as exactly zero."""
    trades = [buy(sol=1.0, qty=1_000, held=0),
              sell(sol=1.2, at=NOW + 60, qty=999, held=1_000, left=1.0)]
    done, _ = hunt.round_trips(trades)
    assert len(done) == 1


def test_a_partial_sell_leaves_the_position_open():
    trades = [buy(sol=1.0, qty=1_000, held=0),
              sell(sol=0.5, at=NOW + 60, qty=400, held=1_000, left=600)]
    done, _ = hunt.round_trips(trades)
    assert done == []


def test_two_tokens_are_two_independent_cycles():
    done, _ = hunt.round_trips(cycle(token=T1) + cycle(token=T2, at=NOW + 30))
    assert len(done) == 2


def test_trades_arriving_out_of_order_are_sorted_first():
    done, _ = hunt.round_trips(list(reversed(cycle())))
    assert len(done) == 1
    assert done[0].pct == pytest.approx(10.0)


def test_a_round_trip_with_no_cost_is_not_an_infinite_return():
    trip = hunt.RoundTrip(token=T1, opened_at=NOW, closed_at=NOW + 60,
                          cost_sol=0.0, proceeds_sol=5.0)
    assert trip.pct == 0.0


# --- the 5-buys-131-sells trap -------------------------------------------

def test_a_sell_with_no_buy_under_it_is_counted_separately():
    """MemeSol's list is full of wallets showing 5 buys against 131 sells at
    700% ROI. They received tokens and sold them: the profit has no cost
    under it and there was never a buy to copy."""
    done, orphans = hunt.round_trips([sell(at=NOW), sell(token=T2, at=NOW + 60)])
    assert done == []
    assert len(orphans) == 2


def test_a_distributor_is_refused_by_name_not_by_accident():
    """It would also fail the round-trip count, but a refusal that says 'too
    few cycles' teaches nothing. This one names what it actually is."""
    trades = cycle(cost=1.0, back=1.1) + [
        sell(token=T2, at=NOW + 10, sol=4.0),
        sell(token=T2 + "x", at=NOW + 20, sol=5.0),
        sell(token=T2 + "y", at=NOW + 30, sol=6.0)]
    measured = hunt.profile(trades, now=NOW + 3600)
    reason = hunt.judge(measured, make_settings(dt_min_roundtrips=0))
    assert "no buy under them" in reason
    assert "not trading" in reason


def test_a_dust_sweep_is_not_a_distributor():
    """The bug this gate had, found by running it against a wallet whose
    behaviour was already known. A genuine scalper was refused because two of
    its eight transactions were sweeping leftover dust back into SOL - the
    same COUNT of unbought sells a distributor makes, and a hundredth of the
    value. So the share is weighed in SOL."""
    trades = []
    for i in range(6):
        trades += cycle(token=T1 + str(i), at=NOW + i * 600, cost=2.0, back=2.1)
    # Two tiny sweeps of balances whose buys predate the window entirely.
    trades += [sell(token=T2, at=NOW + 10, sol=0.05, held=0.03, left=0.0),
               sell(token=T2 + "x", at=NOW + 20, sol=0.04, held=5.8, left=0.0)]

    measured = hunt.profile(trades, now=NOW + 4 * 3600)
    assert measured["orphan_sells"] == 2          # still counted, and shown
    assert measured["orphan_share"] < 0.01        # and weighed at almost nothing
    assert hunt.judge(measured, make_settings()) == ""


def test_the_share_is_of_sol_moved_not_of_transactions():
    """One large unbought sell beside many small round trips is a distributor
    wearing a scalper's transaction count."""
    trades = []
    for i in range(6):
        trades += cycle(token=T1 + str(i), at=NOW + i * 600, cost=0.1, back=0.11)
    trades += [sell(token=T2, at=NOW + 30, sol=90.0)]
    measured = hunt.profile(trades, now=NOW + 4 * 3600)
    assert measured["orphan_sells"] == 1
    assert measured["orphan_share"] > 0.9
    assert "no buy under them" in hunt.judge(measured, make_settings())


def test_the_transfer_gate_can_be_turned_off():
    trades = [sell(at=NOW)]
    measured = hunt.profile(trades, now=NOW + 3600)
    assert "no buy under them" not in hunt.judge(
        measured, make_settings(dt_max_transfer_share=0, dt_min_roundtrips=0,
                                dt_max_hold_min=0))


# --- the measurement -----------------------------------------------------

def test_the_window_is_what_was_seen_not_what_was_asked_for():
    """A wallet whose whole visible history is twenty minutes long has not
    been trading slowly for a day, and dividing by 24 would say it had."""
    measured = hunt.profile(cycle(minutes=10), window_hours=24, now=NOW + 3600)
    assert measured["profile_window_h"] == pytest.approx(10 / 60, abs=0.01)
    assert measured["trades_per_hour"] == pytest.approx(12.0, abs=0.1)


def test_trades_outside_the_window_are_not_measured():
    old = cycle(at=NOW - 80 * 3600)
    new = cycle(token=T2, at=NOW - 600)
    measured = hunt.profile(old + new, window_hours=24, now=NOW)
    assert measured["roundtrips"] == 1


def test_the_mean_is_always_shown_beside_the_mean_without_its_best():
    """One round trip can carry an average entirely. A wallet whose mean
    collapses without its best is a swing trader in costume."""
    trades = (cycle(token=T1, at=NOW, cost=1, back=11.0)        # +1000%
              + cycle(token=T2, at=NOW + 60, cost=1, back=0.9)  # -10%
              + cycle(token=T2 + "z", at=NOW + 120, cost=1, back=0.9))
    measured = hunt.profile(trades, now=NOW + 3600)
    assert measured["mean_pct"] == pytest.approx(326.667, abs=0.1)
    assert measured["mean_pct_ex_best"] == pytest.approx(-10.0)
    # And the median, which is the ranking, is not fooled at all.
    assert measured["median_pct"] == pytest.approx(-10.0)


def test_the_median_hold_is_a_median_not_an_average():
    trades = (cycle(token=T1, at=NOW, minutes=2)
              + cycle(token=T2, at=NOW, minutes=4)
              + cycle(token=T2 + "z", at=NOW, minutes=600))
    assert hunt.profile(trades, now=NOW + 11 * 3600)["median_hold_min"] == 4.0


def test_the_win_rate_counts_completed_cycles_only():
    trades = (cycle(token=T1, back=1.1) + cycle(token=T2, at=NOW + 1, back=0.9)
              + [buy(token=T2 + "z", at=NOW + 2)])
    measured = hunt.profile(trades, now=NOW + 3600)
    assert measured["win_rate"] == pytest.approx(0.5)
    assert measured["roundtrips"] == 2


def test_the_typical_entry_size_is_the_median_stake():
    trades = (cycle(token=T1, cost=0.5) + cycle(token=T2, at=NOW + 1, cost=2.0)
              + cycle(token=T2 + "z", at=NOW + 2, cost=40.0))
    assert hunt.profile(trades, now=NOW + 3600)["median_sol"] == pytest.approx(2.0)


def test_an_empty_history_measures_to_nothing_rather_than_to_zeros():
    measured = hunt.profile([], now=NOW)
    assert measured["trades"] == 0
    assert measured["profile_window_h"] == 0.0
    assert hunt.judge(measured, make_settings()) != ""


# --- the verdict ---------------------------------------------------------

def busy(n=8, minutes=5):
    out = []
    for i in range(n):
        out += cycle(token=T1 + str(i), at=NOW - (n - i) * 1800,
                     cost=1.0, back=1.05, minutes=minutes)
    return out


def test_a_wallet_that_trades_fast_and_often_passes():
    measured = hunt.profile(busy(), now=NOW)
    assert hunt.judge(measured, make_settings()) == ""


def test_too_few_completed_cycles_is_refused_with_the_count():
    measured = hunt.profile(busy(n=2), now=NOW)
    reason = hunt.judge(measured, make_settings(dt_min_roundtrips=6))
    assert "2 complete buy-to-sell cycles" in reason
    assert "floor 6" in reason


def test_a_swing_trader_is_refused_on_the_hold():
    """This is the gate that separates Memetic from MemeSol, whose targets
    hold for about sixty HOURS."""
    measured = hunt.profile(busy(minutes=240), now=NOW + 4 * 3600)
    reason = hunt.judge(measured, make_settings(dt_max_hold_min=60))
    assert "holds 240 min at the median" in reason
    assert "not this market" in reason


def test_a_losing_wallet_is_refused_when_the_floor_is_on():
    trades = [t for i in range(8)
              for t in cycle(token=T1 + str(i), at=NOW - (8 - i) * 600,
                             cost=1.0, back=0.9)]
    measured = hunt.profile(trades, now=NOW)
    assert hunt.judge(measured, make_settings(dt_min_median_pct=1.0)) != ""
    # And it passes when the floor is off, which is how it ships.
    assert hunt.judge(measured, make_settings()) == ""


def test_every_floor_is_a_setting_and_zero_turns_it_off():
    """Nothing that governs money is a constant, and a wallet is money."""
    measured = hunt.profile(busy(n=1, minutes=600), now=NOW + 9 * 3600)
    wide_open = make_settings(dt_min_roundtrips=0, dt_max_hold_min=0,
                              dt_min_median_pct=0, dt_min_win_rate=0,
                              dt_min_median_sol=0, dt_max_transfer_share=0)
    assert hunt.judge(measured, wide_open) == ""


def test_the_win_rate_floor_is_off_by_default():
    """A high win rate is what taking tiny profits and holding losers looks
    like, which is the most common way to look good and lose money."""
    assert make_settings().dt_min_win_rate == 0


# --- profiling one, against a stubbed chain ------------------------------

def stub_chain(monkeypatch, trades, newest="sig-newest", unread=0):
    monkeypatch.setattr(hunt.chain, "trades_since",
                        lambda address, **k: (trades, newest, unread))


def test_profiling_promotes_a_day_trader_and_starts_its_cursor(conn, monkeypatch):
    """A wallet followed without a cursor would replay its whole recent
    history as though it were happening now."""
    hunt.consider(conn, A, "pool")
    stub_chain(monkeypatch, busy())
    result = hunt.profile_one(conn, make_settings())
    assert result["profiled"] is True
    row = wallets.get(conn, A)
    assert row["state"] == "profiled"
    assert row["roundtrips"] == 8
    assert row["last_signature"] == "sig-newest"


def test_profiling_records_the_average_without_its_best(conn, monkeypatch):
    hunt.consider(conn, A, "pool")
    stub_chain(monkeypatch, busy())
    hunt.profile_one(conn, make_settings())
    row = wallets.get(conn, A)
    assert row["mean_pct"] != 0
    assert "mean_pct_ex_best" in row


def test_profiling_refuses_with_the_measured_reason(conn, monkeypatch):
    hunt.consider(conn, A, "pool")
    stub_chain(monkeypatch, busy(n=1))
    hunt.profile_one(conn, make_settings(dt_min_roundtrips=6))
    row = wallets.get(conn, A)
    assert row["state"] == "rejected"
    assert "floor 6" in row["reject_reason"]


def test_the_most_sighted_candidate_is_profiled_first(conn, monkeypatch):
    """Profiling costs calls. A wallet seen nine times in our own pools is a
    better use of one than a wallet seen once."""
    hunt.consider(conn, B, "pool")
    for _ in range(9):
        hunt.consider(conn, A, "pool")
    stub_chain(monkeypatch, busy())
    assert hunt.profile_one(conn, make_settings())["address"] == A


def test_an_unreadable_wallet_stays_a_candidate(conn, monkeypatch):
    """A wallet that could not be read is not a wallet that did nothing, so
    it is not refused - being refused would need a measurement."""
    from metic.errors import MeticError
    hunt.consider(conn, A, "pool")
    monkeypatch.setattr(
        hunt.chain, "trades_since",
        lambda address, **k: (_ for _ in ()).throw(MeticError("rpc: HTTP 429")))
    result = hunt.profile_one(conn, make_settings())
    assert "unreadable" in result
    assert wallets.get(conn, A)["state"] == "candidate"


def test_a_wallet_the_node_cannot_read_goes_behind_everyone_untried(conn, monkeypatch):
    """Ordering this queue by the clock got it backwards: touching the clock
    on a failure moves the wallet that just failed to the FRONT of a
    most-recent-first queue, and it is retried every pass forever."""
    from metic.errors import MeticError
    for _ in range(9):
        hunt.consider(conn, A, "pool")     # A is the most-sighted by far
    hunt.consider(conn, B, "pool")
    monkeypatch.setattr(
        hunt.chain, "trades_since",
        lambda address, **k: (_ for _ in ()).throw(MeticError("rpc: HTTP 429")))

    assert hunt.profile_one(conn, make_settings())["address"] == A
    # Its sighting count has not changed and it is still the most-seen wallet
    # here, and it still must not be the one tried again.
    assert hunt.profile_one(conn, make_settings())["address"] == B


def test_the_attempt_is_counted_before_the_call_not_after(conn, monkeypatch):
    """A read that times out, or takes the process down with it, must still
    have cost the wallet its place in the queue."""
    hunt.consider(conn, A, "pool")
    monkeypatch.setattr(
        hunt.chain, "trades_since",
        lambda address, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        hunt.profile_one(conn, make_settings())
    assert wallets.get(conn, A)["profile_attempts"] == 1


def test_nothing_to_profile_returns_none_rather_than_spinning(conn):
    assert hunt.profile_one(conn, make_settings()) is None


# --- the clock -----------------------------------------------------------

def test_the_hunt_runs_on_its_own_clock_not_the_cycles(conn, monkeypatch):
    """A cycle is a few seconds long. Running this on that clock would spend
    the whole RPC budget on research."""
    hunt._last_tick = 0.0
    for address in (A, B):
        hunt.consider(conn, address, "pool")
    stub_chain(monkeypatch, busy())
    s = make_settings(hunt_profile_per_cycle=1, hunt_interval_sec=120)
    assert hunt.tick(conn, s)["profiled"] == 1
    assert hunt.tick(conn, s) == {"profiled": 0, "rejected": 0, "unreadable": 0}


def test_profiling_can_be_stopped_without_stopping_collection(conn, monkeypatch):
    hunt._last_tick = 0.0
    hunt.consider(conn, A, "pool")
    stub_chain(monkeypatch, busy())
    assert hunt.tick(conn, make_settings(hunt_profile_per_cycle=0)) == {
        "profiled": 0, "rejected": 0, "unreadable": 0}
    assert wallets.get(conn, A)["state"] == "candidate"


def test_a_pass_stops_when_the_candidate_pile_is_empty(conn, monkeypatch):
    hunt._last_tick = 0.0
    hunt.consider(conn, A, "pool")
    stub_chain(monkeypatch, busy())
    assert hunt.tick(conn, make_settings(hunt_profile_per_cycle=9,
                                         hunt_interval_sec=0))["profiled"] == 1


# --- a partial read decides nothing --------------------------------------

def test_a_throttled_read_does_not_get_a_wallet_refused(conn, monkeypatch):
    """The public node answers a throttled batch with HTTP 200 and a per-item
    429 inside it, so a busy wallet comes back looking quiet. Judging that
    read marks it 'not trading' permanently, on the strength of somebody
    else's rate limit."""
    hunt.consider(conn, A, "pool")
    stub_chain(monkeypatch, busy(n=1), unread=40)
    result = hunt.profile_one(conn, make_settings(dt_max_unread_share=20))
    assert result["partial"] == 40
    assert wallets.get(conn, A)["state"] == "candidate"
    assert wallets.get(conn, A)["reject_reason"] == ""


def test_a_wallet_left_unjudged_still_goes_to_the_back_of_the_queue(conn, monkeypatch):
    """Otherwise a wallet the node keeps throttling is retried every pass."""
    for _ in range(9):
        hunt.consider(conn, A, "pool")
    hunt.consider(conn, B, "pool")
    stub_chain(monkeypatch, busy(n=1), unread=40)
    assert hunt.profile_one(conn, make_settings())["address"] == A
    assert hunt.profile_one(conn, make_settings())["address"] == B


def test_a_small_gap_is_tolerated_and_the_wallet_is_judged(conn, monkeypatch):
    """A node that dropped one transaction out of forty has not stopped the
    measurement being a measurement."""
    hunt.consider(conn, A, "pool")
    stub_chain(monkeypatch, busy(), unread=1)
    assert hunt.profile_one(conn, make_settings(dt_max_unread_share=20))["profiled"]


def test_the_gap_is_recorded_on_the_profile_that_was_judged(conn, monkeypatch):
    """What the tolerance cost has to be visible, like every other floor."""
    hunt.consider(conn, A, "pool")
    stub_chain(monkeypatch, busy(), unread=1)
    assert hunt.profile_one(conn, make_settings())["unread"] == 1


def test_the_tolerance_can_be_turned_off_which_is_how_this_got_it_wrong(conn, monkeypatch):
    hunt.consider(conn, A, "pool")
    stub_chain(monkeypatch, busy(n=1), unread=999)
    result = hunt.profile_one(conn, make_settings(dt_max_unread_share=0,
                                                  dt_min_roundtrips=6))
    assert result.get("rejected")
    assert wallets.get(conn, A)["state"] == "rejected"
