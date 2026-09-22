"""The wallet ledger: sightings, states, the cursor, and the lag."""

from __future__ import annotations

import pytest

from metic import chain, store, wallets

A = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
B = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
MINT = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"


@pytest.fixture()
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


def trade(**overrides):
    base = dict(signature="sig-1", wallet=A, side="buy", mint=MINT,
                amount=1_000.0, balance_before=0.0, balance_after=1_000.0,
                fraction=None, sol_delta=-1.0, at=1_700_000_000)
    base.update(overrides)
    return chain.Trade(**base)


# --- sightings -----------------------------------------------------------

def test_the_first_sighting_is_new_and_the_second_is_not(conn):
    assert wallets.see(conn, A, "pool") is True
    assert wallets.see(conn, A, "pool") is False
    assert wallets.get(conn, A)["sightings"] == 2


def test_sightings_are_the_cheapest_signal_there_is(conn):
    """A wallet that keeps turning up in the pools we already watch is
    trading our market, and counting that costs nothing."""
    for _ in range(9):
        wallets.see(conn, A, "pool")
    wallets.see(conn, B, "pool")
    assert [r["address"] for r in wallets.pending(conn)] == [A, B]


def test_a_pasted_ticker_never_becomes_a_wallet(conn):
    assert wallets.see(conn, "BONK", "manual") is False
    assert wallets.see(conn, "", "manual") is False
    assert wallets.counts(conn)["total"] == 0


def test_a_label_once_given_is_not_overwritten_by_a_blank_one(conn):
    wallets.see(conn, A, "memesol", label="Scalper 41vR")
    wallets.see(conn, A, "pool")
    assert wallets.get(conn, A)["label"] == "Scalper 41vR"


def test_tags_arriving_later_are_kept(conn):
    wallets.see(conn, A, "pool")
    wallets.see(conn, A, "memesol", tags="smart_degen,photon")
    assert wallets.get(conn, A)["tags"] == "smart_degen,photon"


# --- states --------------------------------------------------------------

def test_a_rejected_wallet_keeps_its_row_and_its_reason(conn):
    """'What did my filter cost me' cannot be answered from the wallets that
    passed it."""
    wallets.see(conn, A, "pool")
    wallets.reject(conn, A, "3 round trips in 24h, floor 8 - it is not trading")
    assert wallets.counts(conn)["rejected"] == 1
    assert "floor 8" in wallets.rejected(conn)[0]["reject_reason"]


def test_a_rejected_wallet_cannot_be_followed_by_accident(conn):
    wallets.see(conn, A, "pool")
    wallets.reject(conn, A, "holds 4h - that is a swing trader")
    assert wallets.follow(conn, A) is False
    assert wallets.get(conn, A)["state"] == "rejected"


def test_profiling_again_is_what_clears_a_refusal(conn):
    wallets.see(conn, A, "pool")
    wallets.reject(conn, A, "only 2 round trips")
    wallets.profiled(conn, A, {"roundtrips": 14, "median_hold_min": 7.0,
                               "trades_per_hour": 3.1, "win_rate": 0.58,
                               "median_pct": 4.2, "median_sol": 0.8,
                               "profile_window_h": 24.0})
    assert wallets.get(conn, A)["reject_reason"] == ""
    assert wallets.follow(conn, A) is True


def test_following_an_unknown_wallet_does_nothing(conn):
    assert wallets.follow(conn, A) is False


def test_following_twice_is_not_a_second_start(conn):
    wallets.see(conn, A, "pool")
    assert wallets.follow(conn, A) is True
    since = wallets.get(conn, A)["following_since"]
    assert wallets.follow(conn, A) is True
    assert wallets.get(conn, A)["following_since"] == since


def test_dropping_keeps_the_reason(conn):
    wallets.see(conn, A, "pool")
    wallets.follow(conn, A)
    wallets.drop(conn, A, "has not traded in 6 hours")
    row = wallets.get(conn, A)
    assert row["state"] == "dropped"
    assert row["dropped_at"]
    assert "6 hours" in row["reject_reason"]


def test_following_is_polled_oldest_first(conn):
    """A budget that only covers half the list must cover a different half
    next time, or the wallets at the bottom are never polled at all."""
    for address in (A, B):
        wallets.see(conn, address, "pool")
        wallets.follow(conn, address)
    # Set by hand: `last_seen` is whole seconds, so polling both in one
    # second leaves them genuinely equal and this would be testing sqlite's
    # mood rather than the ordering.
    store.update(conn, "targets", {"last_seen": 2_000}, "address = ?", (A,))
    store.update(conn, "targets", {"last_seen": 1_000}, "address = ?", (B,))
    assert [r["address"] for r in wallets.following(conn)] == [B, A]


def test_wallets_polled_in_the_same_second_keep_a_fixed_order(conn):
    """An arbitrary order is one a wallet can sit at the wrong end of
    forever. A fixed one only lasts until the wallet ahead is polled."""
    for address in (A, B):
        wallets.see(conn, address, "pool")
        wallets.follow(conn, address)
        store.update(conn, "targets", {"last_seen": 1_000},
                     "address = ?", (address,))
    assert ([r["address"] for r in wallets.following(conn)]
            == sorted([A, B]))


# --- the ranking ---------------------------------------------------------

def test_the_default_ranking_is_not_total_profit(conn):
    """[[Never rank on a number one entry can carry]]. A wallet that made
    $50,000 once and lost on ninety others tops a realised ranking and is the
    opposite of a day trader."""
    wallets.see(conn, A, "pool")
    wallets.profiled(conn, A, {"roundtrips": 40, "median_hold_min": 6.0,
                               "trades_per_hour": 4.0, "win_rate": 0.6,
                               "median_pct": 5.0, "median_sol": 0.5,
                               "profile_window_h": 24.0})
    wallets.see(conn, B, "pool")
    wallets.profiled(conn, B, {"roundtrips": 2, "median_hold_min": 300.0,
                               "trades_per_hour": 0.1, "win_rate": 0.5,
                               "median_pct": 1.0, "median_sol": 40.0,
                               "profile_window_h": 24.0})
    store.update(conn, "targets", {"realized_usd": 50_000}, "address = ?", (B,))

    assert [r["address"] for r in wallets.shortlist(conn)] == [A, B]
    assert [r["address"] for r in
            wallets.shortlist(conn, rank_by="realized")] == [B, A]


def test_an_unknown_ranking_falls_back_rather_than_injecting_sql(conn):
    wallets.see(conn, A, "pool")
    wallets.profiled(conn, A, {"roundtrips": 1})
    assert wallets.shortlist(conn, rank_by="1; DROP TABLE targets")
    assert wallets.counts(conn)["total"] == 1


# --- the cursor ----------------------------------------------------------

def test_the_cursor_survives_being_dropped(conn):
    """A wallet dropped for going quiet and picked up a day later must not
    replay a day of trades as though they were happening now."""
    wallets.see(conn, A, "pool")
    wallets.follow(conn, A)
    wallets.set_cursor(conn, A, "sig-latest")
    wallets.drop(conn, A, "quiet")
    wallets.follow(conn, A)
    assert wallets.cursor(conn, A) == "sig-latest"


def test_an_empty_cursor_is_never_written(conn):
    wallets.see(conn, A, "pool")
    wallets.set_cursor(conn, A, "sig-1")
    wallets.set_cursor(conn, A, "")
    assert wallets.cursor(conn, A) == "sig-1"


# --- the trade ledger ----------------------------------------------------

def test_a_trade_is_recorded_once(conn):
    assert wallets.record(conn, trade()) is True
    assert wallets.record(conn, trade()) is False


def test_the_lag_is_how_late_we_were_not_how_old_the_trade_is(conn):
    """Measured at the moment of reading, because afterwards the only clock
    left says how long ago the trade happened - which is a different number
    and not the one that decides whether polling can copy anybody."""
    wallets.record(conn, trade(at=1_000), seen_at=1_014)
    assert store.row(conn, "SELECT lag_sec FROM wallet_trades")["lag_sec"] == 14


def test_a_clock_skew_never_produces_a_negative_lag(conn):
    wallets.record(conn, trade(at=2_000), seen_at=1_990)
    assert store.row(conn, "SELECT lag_sec FROM wallet_trades")["lag_sec"] == 0


def test_lag_reports_the_median_and_the_worst(conn):
    for i, late in enumerate((4, 9, 90)):
        wallets.record(conn, trade(signature=f"s{i}", at=1_000),
                       seen_at=1_000 + late)
    assert wallets.lag(conn) == {"n": 3, "median": 9.0, "worst": 90.0}


def test_lag_on_an_empty_ledger_is_not_a_zero_reading(conn):
    assert wallets.lag(conn)["n"] == 0


def test_every_trade_ends_up_handled_including_the_skipped_ones(conn):
    """A queue that only records the copies grows forever and says nothing
    about why the rest were passed over."""
    wallets.record(conn, trade())
    assert len(wallets.unhandled(conn)) == 1
    wallets.settle(conn, "sig-1", "signal was 214s old, floor 60s")
    assert wallets.unhandled(conn) == []
    assert store.row(conn, "SELECT outcome FROM wallet_trades")["outcome"]


def test_the_backlog_drains_oldest_first(conn):
    wallets.record(conn, trade(signature="new", at=2_000))
    wallets.record(conn, trade(signature="old", at=1_000))
    assert [r["signature"] for r in wallets.unhandled(conn)] == ["old", "new"]


def test_sells_are_not_in_the_buy_queue(conn):
    wallets.record(conn, trade(signature="s", side="sell", fraction=0.5))
    assert wallets.unhandled(conn, side="buy") == []
    assert len(wallets.unhandled(conn, side="sell")) == 1


def test_a_sell_fraction_survives_the_round_trip(conn):
    wallets.record(conn, trade(signature="s", side="sell", fraction=0.25))
    assert store.row(conn, "SELECT fraction FROM wallet_trades")["fraction"] == 0.25
