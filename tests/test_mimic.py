"""Copying the entry, keeping the exit.

The PRD's M2 and M3. Nothing here reaches the network: the chain reader is
stubbed, so what is tested is the rules.
"""

from __future__ import annotations


import pytest

from metic import chain, mimic, paper, prices, store, wallets
from metic.settings import FIELDS, Settings

A = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
B = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
TOKEN = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"
TOKEN2 = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"


def make_settings(**overrides):
    values = {f.key: f.default for f in FIELDS}
    values.update({k.upper(): v for k, v in overrides.items()})
    return Settings(values)


@pytest.fixture()
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


def feed(monkeypatch, price):
    """Pin the price feed, so a test is about the rules and not the market."""
    monkeypatch.setattr(prices, "fetch", lambda mints: {
        m: prices.Tick(token=m, price=price, at=store.now()) for m in mints})


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No test reaches the network. A copied entry is priced by the same feed
    that prices its exit, so opening one touches the feed too."""
    feed(monkeypatch, 1.0)
    monkeypatch.setattr(prices, "save", lambda conn, ticks: 0)
    monkeypatch.setattr(prices, "note_seen", lambda conn, ticks: 0)
    monkeypatch.setattr(paper, "depth_of",
                        lambda conn, s, token, price=0.0: (True, "stubbed"))
    monkeypatch.setattr(paper, "shape_of",
                        lambda conn, s, token: (True, "stubbed"))


def looked_at(conn, token=TOKEN, seen_at=None, **fields):
    """Record an observation, which is what a copied buy is judged against."""
    row = {"token": token, "symbol": "ZEBRA", "seen_at": seen_at or store.now(),
           "liquidity": 30_000.0, "market_cap": 400_000.0, "age_min": 40.0,
           "price": 1.0, "is_honeypot": 0}
    row.update(fields)
    store.insert(conn, "observations", row)
    return row


def bought(conn, token=TOKEN, address=A, at=None, signature="sig-1", sol=1.0):
    trade = chain.Trade(signature=signature, wallet=address, side="buy",
                        mint=token, amount=1_000.0, balance_before=0.0,
                        balance_after=1_000.0, fraction=None, sol_delta=-sol,
                        at=at if at is not None else store.now())
    wallets.record(conn, trade)
    return trade


def following(conn, address=A):
    wallets.see(conn, address, "pool")
    wallets.profiled(conn, address, {"roundtrips": 12, "median_hold_min": 7.0,
                                     "trades_per_hour": 4.0, "win_rate": 0.6,
                                     "median_pct": 5.0, "median_sol": 1.0,
                                     "profile_window_h": 6.0})
    wallets.follow(conn, address)


# --- M2: the token still has to clear the floor --------------------------

def test_a_copied_buy_on_a_good_token_becomes_an_entry(conn):
    following(conn)
    looked_at(conn)
    bought(conn)
    passed, refused = mimic.candidates(conn, make_settings())
    assert len(passed) == 1
    assert passed[0]["_mimic"] == A
    assert refused == []


def test_copying_somebody_into_a_scam_is_still_buying_a_scam(conn):
    """A wallet that has won forty times can be wrong about the forty-first,
    and the floor is not suspended because somebody I trust bought it."""
    following(conn)
    looked_at(conn, is_honeypot=1)
    bought(conn)
    passed, refused = mimic.candidates(conn, make_settings())
    assert passed == []
    # A honeypot is a safety refusal, so it is not even control-eligible.
    assert refused == []
    assert store.is_abandoned(conn, TOKEN)


def test_a_token_below_the_liquidity_floor_is_refused_but_stays_eligible(conn):
    """Refused on judgement rather than on safety, so it can be bought anyway
    as a control - which is the experiment this mode exists to run."""
    following(conn)
    # Above the abandon line - half the floor - but under the floor itself.
    # Below the abandon line it would be a drained pool, which is a SAFETY
    # refusal and not eligible for anything.
    looked_at(conn, liquidity=15_000.0)
    bought(conn)
    passed, refused = mimic.candidates(conn, make_settings(min_liquidity_usd=20_000))
    assert passed == []
    assert len(refused) == 1
    assert refused[0]["_code"] == "liquidity_thin"


def test_a_drained_pool_abandons_the_token_rather_than_just_refusing(conn):
    following(conn)
    looked_at(conn, liquidity=100.0)
    bought(conn)
    mimic.candidates(conn, make_settings())
    assert store.is_abandoned(conn, TOKEN)


def test_an_abandoned_token_is_never_copied_again(conn):
    following(conn)
    looked_at(conn)
    store.abandon_token(conn, TOKEN, "it went quiet once")
    bought(conn)
    passed, refused = mimic.candidates(conn, make_settings())
    assert passed == [] and refused == []


# --- judging against a look, and what that costs -------------------------

def test_a_token_the_screener_has_never_seen_is_refused_with_that_reason(conn):
    """Not a judgement about the token - a statement that it cannot be
    judged. The refusal count is the evidence for widening the screener."""
    following(conn)
    bought(conn)
    passed, refused = mimic.candidates(conn, make_settings())
    assert passed == [] and refused == []
    codes = [r["reason"] for r in store.rows(conn, "SELECT reason FROM refusals")]
    assert codes == ["no_recent_look"]


def test_a_stale_look_does_not_count_as_a_look(conn):
    following(conn)
    looked_at(conn, seen_at=store.now() - 900)
    bought(conn)
    passed, _ = mimic.candidates(conn, make_settings(
        mimic_max_observation_age_sec=180))
    assert passed == []


def test_the_look_age_limit_can_be_turned_off(conn):
    following(conn)
    looked_at(conn, seen_at=store.now() - 90_000)
    bought(conn)
    passed, _ = mimic.candidates(conn, make_settings(
        mimic_max_observation_age_sec=0))
    assert len(passed) == 1


def test_the_newest_look_is_the_one_that_decides(conn):
    """The pool drained since the first look. Judging against the older row
    would buy into a pool that is no longer there."""
    following(conn)
    looked_at(conn, seen_at=store.now() - 100, liquidity=30_000.0)
    looked_at(conn, seen_at=store.now(), liquidity=15_000.0)
    bought(conn)
    passed, refused = mimic.candidates(conn, make_settings(
        min_liquidity_usd=20_000))
    assert passed == []
    assert refused[0]["_code"] == "liquidity_thin"


# --- the signal age ------------------------------------------------------

def test_a_signal_that_got_too_old_is_refused(conn):
    """A copy consistently ninety seconds late is not a copy of anything - it
    is buying whatever the wallet's own buy did to the price."""
    following(conn)
    looked_at(conn)
    bought(conn, at=store.now() - 300)
    passed, _ = mimic.candidates(conn, make_settings(mimic_max_signal_age_sec=60))
    assert passed == []
    assert store.rows(conn, "SELECT * FROM refusals")[0]["reason"] == "stale_signal"


def test_the_signal_age_limit_can_be_turned_off(conn):
    following(conn)
    looked_at(conn)
    bought(conn, at=store.now() - 3_000)
    passed, _ = mimic.candidates(conn, make_settings(mimic_max_signal_age_sec=0))
    assert len(passed) == 1


def test_the_age_is_recorded_whether_or_not_it_refuses(conn):
    """What the setting costs has to be measurable, so the number is kept on
    every trade rather than only on the ones that survived."""
    following(conn)
    bought(conn, at=store.now() - 42)
    assert store.row(conn, "SELECT lag_sec FROM wallet_trades")["lag_sec"] == 42


# --- every trade ends up handled -----------------------------------------

@pytest.mark.parametrize("setup,expected", [
    ("good", "copied"),
    ("stale", "old"),
    ("unseen", "no look"),
    ("thin", "floor"),
])
def test_every_copied_buy_is_settled_with_what_happened_to_it(conn, setup, expected):
    """A queue that records only the copies grows forever and says nothing
    about why the rest were passed over."""
    following(conn)
    if setup == "good":
        looked_at(conn)
        bought(conn)
    elif setup == "stale":
        looked_at(conn)
        bought(conn, at=store.now() - 900)
    elif setup == "unseen":
        bought(conn)
    else:
        looked_at(conn, liquidity=9_000.0)
        bought(conn)

    mimic.candidates(conn, make_settings(min_liquidity_usd=20_000))
    row = store.row(conn, "SELECT handled, outcome FROM wallet_trades")
    assert row["handled"] == 1
    assert expected in row["outcome"]


def test_a_sell_is_never_turned_into_an_entry(conn):
    """M3. A day trader's exit is a signal, not an instruction, and it is
    certainly not a reason to buy."""
    following(conn)
    looked_at(conn)
    wallets.record(conn, chain.Trade(
        signature="s1", wallet=A, side="sell", mint=TOKEN, amount=1_000.0,
        balance_before=1_000.0, balance_after=0.0, fraction=1.0,
        sol_delta=1.2, at=store.now()))
    passed, refused = mimic.candidates(conn, make_settings())
    assert passed == [] and refused == []
    assert len(wallets.unhandled(conn, side="sell")) == 1


# --- the roster ----------------------------------------------------------

def test_the_best_profiled_wallets_are_followed_automatically(conn):
    """A roster of five wallets chosen by hand is a sample of five, and
    sample size is this project's whole problem."""
    for address in (A, B):
        wallets.see(conn, address, "pool")
        wallets.profiled(conn, address, {"roundtrips": 10, "median_pct": 4.0,
                                         "trades_per_hour": 3.0})
    started = mimic.follow_the_best(conn, make_settings(mimic_max_targets=5))
    assert sorted(started) == sorted([A, B])
    assert len(wallets.following(conn)) == 2


def test_the_roster_has_a_ceiling(conn):
    for address in (A, B):
        wallets.see(conn, address, "pool")
        wallets.profiled(conn, address, {"roundtrips": 10, "median_pct": 4.0,
                                         "trades_per_hour": 3.0})
    mimic.follow_the_best(conn, make_settings(mimic_max_targets=1))
    assert len(wallets.following(conn)) == 1


def test_automatic_following_can_be_turned_off(conn):
    """The right setting the day this trades live."""
    wallets.see(conn, A, "pool")
    wallets.profiled(conn, A, {"roundtrips": 10})
    assert mimic.follow_the_best(conn, make_settings(mimic_auto_follow=False)) == []


def test_a_rejected_wallet_is_never_promoted(conn):
    wallets.see(conn, A, "pool")
    wallets.reject(conn, A, "holds 4h")
    assert mimic.follow_the_best(conn, make_settings()) == []


def test_the_ranking_decides_who_gets_the_last_seat(conn):
    wallets.see(conn, A, "pool")
    wallets.profiled(conn, A, {"roundtrips": 40, "trades_per_hour": 4.0,
                               "median_pct": 5.0, "win_rate": 0.55})
    wallets.see(conn, B, "pool")
    wallets.profiled(conn, B, {"roundtrips": 3, "trades_per_hour": 0.2,
                               "median_pct": 1.0, "win_rate": 0.99})
    assert mimic.follow_the_best(conn, make_settings(mimic_max_targets=1)) == [A]
    assert mimic.follow_the_best(
        conn, make_settings(mimic_max_targets=1, mimic_rank_by="consistency",
                            )) == []      # A already has the only seat


def test_a_wallet_that_went_quiet_is_dropped(conn):
    """A roster full of wallets that were day traders last week produces
    nothing while looking perfectly healthy."""
    following(conn)
    store.update(conn, "targets", {"following_since": store.now() - 90_000},
                 "address = ?", (A,))
    dropped = mimic.drop_the_quiet(conn, make_settings(mimic_drop_quiet_min=90))
    assert dropped == [A]
    assert "nothing on the chain" in wallets.get(conn, A)["reject_reason"]


def test_a_wallet_just_followed_is_not_dropped_for_being_new(conn):
    following(conn)
    assert mimic.drop_the_quiet(conn, make_settings(mimic_drop_quiet_min=90)) == []


def test_a_wallet_that_traded_recently_stays(conn):
    following(conn)
    store.update(conn, "targets", {"following_since": store.now() - 90_000},
                 "address = ?", (A,))
    bought(conn)
    assert mimic.drop_the_quiet(conn, make_settings(mimic_drop_quiet_min=90)) == []


# --- polling -------------------------------------------------------------

def test_polling_records_what_a_wallet_did_and_moves_its_cursor(conn, monkeypatch):
    following(conn)
    trade = chain.Trade(signature="sig-9", wallet=A, side="buy", mint=TOKEN,
                        amount=1_000.0, balance_before=0.0, balance_after=1_000.0,
                        fraction=None, sol_delta=-1.0, at=store.now())
    monkeypatch.setattr(mimic.chain, "trades_since",
                        lambda address, **k: ([trade], "sig-newest", 0))
    assert mimic.poll(conn, make_settings())["new"] == 1
    assert wallets.cursor(conn, A) == "sig-newest"


def test_one_unreadable_wallet_does_not_cost_the_others_their_turn(conn, monkeypatch):
    from metic.errors import MeticError
    following(conn, A)
    following(conn, B)
    trade = chain.Trade(signature="sig-b", wallet=B, side="buy", mint=TOKEN,
                        amount=1.0, balance_before=0.0, balance_after=1.0,
                        fraction=None, sol_delta=-1.0, at=store.now())

    def flaky(address, **k):
        if address == A:
            raise MeticError("rpc: HTTP 429")
        return [trade], "sig-b", 0

    monkeypatch.setattr(mimic.chain, "trades_since", flaky)
    result = mimic.poll(conn, make_settings())
    assert result == {"seen": 1, "new": 1, "unreadable": 1, "missed": 0}
    # And the failed wallet's cursor stays put, so nothing is skipped.
    assert wallets.cursor(conn, A) == ""


def test_the_same_trade_read_twice_is_recorded_once(conn, monkeypatch):
    following(conn)
    trade = chain.Trade(signature="sig-9", wallet=A, side="buy", mint=TOKEN,
                        amount=1.0, balance_before=0.0, balance_after=1.0,
                        fraction=None, sol_delta=-1.0, at=store.now())
    monkeypatch.setattr(mimic.chain, "trades_since",
                        lambda address, **k: ([trade], "sig-9", 0))
    mimic.poll(conn, make_settings())
    assert mimic.poll(conn, make_settings())["new"] == 0


# --- the ladder remembers whose idea it was ------------------------------

def test_a_copied_entry_records_the_wallet_behind_it(conn):
    """A wallet cannot be scored on its copies without knowing which entries
    were its."""
    following(conn)
    looked_at(conn)
    bought(conn)
    passed, _ = mimic.candidates(conn, make_settings())
    paper.run_entries(conn, make_settings(), passed)
    ladder = store.row(conn, "SELECT source, copied_from FROM ladders")
    assert ladder["source"] == "mimetic"
    assert ladder["copied_from"] == A


def test_an_ordinary_entry_is_still_marked_as_the_floors(conn):
    paper.run_entries(conn, make_settings(), [{
        "token": TOKEN, "symbol": "ZEBRA", "liquidity": 30_000,
        "market_cap": 400_000, "age_min": 40, "price": 1.0, "is_honeypot": 0}])
    ladder = store.row(conn, "SELECT source, copied_from FROM ladders")
    assert ladder["source"] == "floor"
    assert ladder["copied_from"] == ""


# --- M3: the exits stay mine ---------------------------------------------

def test_the_trailing_stop_runs_on_a_copied_position(conn, monkeypatch):
    """A day trader's exit is a signal, not an instruction. If the target
    rides a token to zero, I am not obliged to follow it there."""
    following(conn)
    looked_at(conn)
    bought(conn)
    s = make_settings(trail_pct=5, take_profit_pct=0, stop_pct=0)
    passed, _ = mimic.candidates(conn, s)
    paper.run_entries(conn, s, passed)

    feed(monkeypatch, 0.90)              # -10%, and the peak started at entry
    assert paper.run_exits(conn, s)
    closed = store.row(conn, "SELECT reason FROM rungs WHERE result IS NOT NULL")
    assert closed and closed["reason"]


def test_a_copied_position_is_not_held_because_the_target_still_holds(conn, monkeypatch):
    """Nothing the target does can keep a position open. It has not sold, and
    the stop fires anyway."""
    following(conn)
    looked_at(conn)
    bought(conn)
    s = make_settings(trail_pct=5, take_profit_pct=0, stop_pct=0)
    passed, _ = mimic.candidates(conn, s)
    paper.run_entries(conn, s, passed)
    assert store.row(conn, "SELECT COUNT(*) n FROM wallet_trades "
                           "WHERE side = 'sell'")["n"] == 0

    feed(monkeypatch, 0.80)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT COUNT(*) n FROM rungs "
                           "WHERE result IS NOT NULL")["n"] == 1


def test_a_poll_that_missed_reads_reports_the_gap(conn, monkeypatch):
    """A poll routinely missing half its reads is a poll that needs a better
    node, and that is only knowable if the number is carried out."""
    following(conn)
    monkeypatch.setattr(mimic.chain, "trades_since",
                        lambda address, **k: ([], "sig-newest", 7))
    assert mimic.poll(conn, make_settings())["missed"] == 7


def test_the_cursor_moves_even_on_a_partial_read(conn, monkeypatch):
    """Holding it would re-read the same window every pass and never catch
    up, and a copied signal is perishable: by the time a missed trade could
    be re-read it is older than the age gate would accept."""
    following(conn)
    monkeypatch.setattr(mimic.chain, "trades_since",
                        lambda address, **k: ([], "sig-newest", 7))
    mimic.poll(conn, make_settings())
    assert wallets.cursor(conn, A) == "sig-newest"
