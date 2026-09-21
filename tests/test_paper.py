"""The engine, with the price feed stubbed so the rules are what is tested."""

from __future__ import annotations

import pytest

from metic import paper, prices, screen, store
from metic.settings import FIELDS, Settings

TOKEN = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"


def make_settings(**overrides):
    values = {f.key: f.default for f in FIELDS}
    values.update({k.upper(): v for k, v in overrides.items()})
    return Settings(values)


@pytest.fixture()
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


def observation(**overrides):
    base = {"token": TOKEN, "symbol": "ZEBRA", "liquidity": 60_000,
            "market_cap": 400_000, "age_min": 90, "price": 1.0,
            "is_honeypot": 0}
    base.update(overrides)
    return base


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No test reaches the network.

    Entries are priced by the same feed that prices exits, so a test that opens
    a position touches the feed too. Without this, the suite quietly started
    making real HTTP calls - slow, flaky, and measuring Jupiter rather than the
    rules.
    """
    feed(monkeypatch, 1.0)
    # The depth check reads the chain, which is a second way out to the
    # network and one the price stub does not cover. Tests that want it say so.
    monkeypatch.setattr(paper, "depth_of",
                        lambda conn, s, token, price=0.0: (True, "stubbed"))


def depth_says(monkeypatch, ok, why="stubbed"):
    monkeypatch.setattr(paper, "depth_of",
                        lambda conn, s, token, price=0.0: (ok, why))


def feed(monkeypatch, price):
    """Pin the price feed so the test is about the rules, not the market."""
    monkeypatch.setattr(prices, "fetch", lambda mints: {
        m: prices.Tick(token=m, price=price, at=store.now()) for m in mints})
    monkeypatch.setattr(prices, "save", lambda conn, ticks: 0)


def test_a_first_entry_stakes_a_percentage_of_the_bankroll(conn, monkeypatch):
    s = make_settings(bankroll_sol=100, stake_pct=1)
    paper.run_entries(conn, s, [observation()])
    rung = store.row(conn, "SELECT * FROM rungs")
    assert rung["stake"] == pytest.approx(1.0)
    assert rung["entry_price"] == 1.0
    assert rung["peak_price"] == 1.0          # the peak starts at entry


def test_one_ladder_per_token_per_day(conn):
    # Two ladders would compound two stakes in parallel and double the
    # exposure without anything looking wrong.
    s = make_settings()
    paper.run_entries(conn, s, [observation()])
    paper.run_entries(conn, s, [observation()])
    assert store.row(conn, "SELECT COUNT(*) n FROM ladders")["n"] == 1


def test_only_one_entry_is_open_at_a_time(conn):
    s = make_settings()
    paper.run_entries(conn, s, [observation()])
    paper.run_entries(conn, s, [observation()])
    assert store.row(conn, "SELECT COUNT(*) n FROM rungs WHERE result IS NULL")["n"] == 1


def test_a_fall_of_the_trail_closes_the_entry(conn, monkeypatch):
    s = make_settings(trail_pct=5, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 0.94)                   # -6% with no higher peak
    assert paper.run_exits(conn, s)
    rung = store.row(conn, "SELECT * FROM rungs")
    assert rung["result"] == pytest.approx(0.94)
    assert rung["reason"] == "trailing stop"


def test_the_peak_rises_and_the_stop_follows_it(conn, monkeypatch):
    s = make_settings(trail_pct=5, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 1.15)                   # a new peak, no exit
    assert paper.run_exits(conn, s) == []
    assert store.row(conn, "SELECT peak_price FROM rungs")["peak_price"] == 1.15
    feed(monkeypatch, 1.09)                   # 1.15 * 0.95 = 1.0925
    assert paper.run_exits(conn, s)
    # +9% on the way out, not +15% and not -5%.
    assert store.row(conn, "SELECT result FROM rungs")["result"] == pytest.approx(1.09)


def test_a_missing_price_closes_nothing(conn, monkeypatch):
    # A feed that stopped and a market that went quiet are the same number,
    # and only one of them is a price somebody would pay.
    s = make_settings(trail_pct=5)
    paper.run_entries(conn, s, [observation()])
    monkeypatch.setattr(prices, "fetch", lambda mints: {})
    monkeypatch.setattr(prices, "save", lambda conn, ticks: 0)
    assert paper.run_exits(conn, s) == []
    assert store.row(conn, "SELECT result FROM rungs")["result"] is None


def test_the_next_entry_compounds_on_what_came_back(conn, monkeypatch):
    s = make_settings(bankroll_sol=100, stake_pct=1, trail_pct=5, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 1.20)
    paper.run_exits(conn, s)                  # peak moves, no exit
    feed(monkeypatch, 1.13)                   # 1.20 * 0.95 = 1.14 -> stops
    paper.run_exits(conn, s)
    ladder = store.row(conn, "SELECT next_stake, wins FROM ladders")
    assert ladder["wins"] == 1
    assert ladder["next_stake"] == pytest.approx(1.13)


def test_a_time_stop_closes_an_entry_that_became_a_hold(conn, monkeypatch):
    s = make_settings(trail_pct=5, max_hold_min=1, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    conn.execute("UPDATE rungs SET opened_at = opened_at - 600")
    feed(monkeypatch, 1.01)
    assert paper.run_exits(conn, s)
    assert store.row(conn, "SELECT reason FROM rungs")["reason"] == "time stop"


def test_a_total_loss_abandons_the_token(conn, monkeypatch):
    s = make_settings(trail_pct=5, fee_pct=0, rug_return_pct=50)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 0.02)                   # the stop never executed
    paper.run_exits(conn, s)                  # one reading: held, not acted on
    paper.run_exits(conn, s)                  # a second agrees - now it is real
    assert store.is_abandoned(conn, TOKEN)
    assert store.row(conn, "SELECT abandoned FROM ladders")["abandoned"]


def test_an_abandoned_token_gets_no_new_ladder(conn):
    s = make_settings()
    store.abandon_token(conn, TOKEN, "rugged earlier")
    paper.run_entries(conn, s, [observation()])
    assert store.row(conn, "SELECT COUNT(*) n FROM ladders")["n"] == 0


def test_drained_liquidity_abandons_a_running_ladder(conn):
    s = make_settings()
    paper.run_entries(conn, s, [observation()])
    stopped = paper.run_guards(conn, s, {TOKEN: observation(liquidity=2_000)})
    assert stopped
    assert store.is_abandoned(conn, TOKEN)


def test_a_running_ladder_survives_a_market_cap_slip(conn):
    # It needs the token sellable, not attractive.
    s = make_settings()
    paper.run_entries(conn, s, [observation()])
    assert paper.run_guards(conn, s, {TOKEN: observation(market_cap=1_000)}) == []


def test_the_daily_loss_limit_stops_new_entries(conn, monkeypatch):
    """The loss is counted from the entries themselves, not from the total
    stored on the ladder. A money rule reading a denormalised column is a
    money rule that can be wrong while the rows underneath it are right."""
    s = make_settings(max_daily_loss_sol=0.5, trail_pct=0, take_profit_pct=0,
                      stop_pct=0, bankroll_sol=100, stake_pct=1)
    feed(monkeypatch, 1.0)
    paper.run_entries(conn, s, [observation()])
    rung = store.row(conn, "SELECT r.*, l.id lid FROM rungs r "
                           "JOIN ladders l ON l.id = r.ladder_id")
    paper.close_rung(conn, s, rung, 0.10, "by hand")      # -90% of the stake
    result = paper.run_entries(conn, s, [observation(token="OTHER")])
    assert result and "daily loss limit" in result[0]
    assert store.row(conn, "SELECT COUNT(*) n FROM ladders")["n"] == 1


def test_fees_come_out_of_what_compounds(conn, monkeypatch):
    s = make_settings(bankroll_sol=100, stake_pct=1, trail_pct=5, fee_pct=1)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 0.94)
    paper.run_exits(conn, s)
    ladder = store.row(conn, "SELECT next_stake, fees_paid FROM ladders")
    assert ladder["fees_paid"] == pytest.approx(0.01)
    assert ladder["next_stake"] == pytest.approx(0.93)   # 0.94 - 0.01


def test_the_gap_between_where_the_stop_should_fire_and_where_it_filled(conn, monkeypatch):
    # The first live cycle exited at -9.15% on a 5% trail: the price gapped
    # between two polls. A trail bounds a loss only as tightly as the feed
    # refreshes, and that gap is the number that decides whether this works.
    s = make_settings(trail_pct=5, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 0.90)                   # stop was 0.95, it filled at 0.90
    paper.run_exits(conn, s)
    rung = store.row(conn, "SELECT stop_price, exit_price, gap_pct FROM rungs")
    assert rung["stop_price"] == pytest.approx(0.95)
    assert rung["exit_price"] == pytest.approx(0.90)
    assert rung["gap_pct"] == pytest.approx(-5.26, abs=0.01)


def test_a_clean_fill_has_no_gap(conn, monkeypatch):
    s = make_settings(trail_pct=5, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 0.95)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT gap_pct FROM rungs")["gap_pct"] == pytest.approx(0.0)


# --- the bankroll compounds too, not just the ladder --------------------

def test_a_new_ladder_sizes_against_the_grown_bankroll(conn, monkeypatch):
    # The ladder compounds within a token. Without this, the first entry of
    # the NEXT token stayed pinned to the day-one figure forever, so the two
    # halves of the same idea disagreed.
    s = make_settings(bankroll_sol=100, stake_pct=1, trail_pct=5, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 0.50)                    # a big loss, realised
    paper.run_exits(conn, s)

    assert paper.realized_all(conn) < 0
    assert paper.effective_bankroll(conn, s) < 100
    paper.run_entries(conn, s, [observation(token="SECOND", symbol="TWO")])
    second = store.row(conn, "SELECT stake FROM rungs WHERE ladder_id = "
                             "(SELECT id FROM ladders WHERE token = 'SECOND')")
    assert second["stake"] < 1.0               # sized off the smaller account


def test_a_win_raises_the_next_tokens_opening_stake(conn, monkeypatch):
    s = make_settings(bankroll_sol=100, stake_pct=1, trail_pct=5, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 3.0)
    paper.run_exits(conn, s)                   # a 3x in one tick waits
    paper.run_exits(conn, s)                   # confirmed, so the peak moves
    feed(monkeypatch, 2.8)
    paper.run_exits(conn, s)                   # stops out well up
    assert paper.effective_bankroll(conn, s) > 100
    paper.run_entries(conn, s, [observation(token="SECOND", symbol="TWO")])
    second = store.row(conn, "SELECT stake FROM rungs WHERE ladder_id = "
                             "(SELECT id FROM ladders WHERE token = 'SECOND')")
    assert second["stake"] > 1.0


def test_compounding_can_be_switched_off(conn, monkeypatch):
    s = make_settings(bankroll_sol=100, stake_pct=1, trail_pct=5, fee_pct=0,
                      compound_bankroll=False)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 0.50)
    paper.run_exits(conn, s)
    assert paper.effective_bankroll(conn, s) == 100


# --- the control group, which is how the floor gets judged --------------

def refused(token, code, **over):
    return {**observation(token=token, **over), "_code": code}


def test_a_share_of_refused_tokens_is_traded_anyway(conn):
    s = make_settings(control_pct=50)
    rows = [refused(f"Tok{i}", "market_cap_small") for i in range(40)]
    picked = paper.pick_control(rows, s)
    assert 5 < len(picked) < 35          # roughly half, by hash not by luck
    assert all(p["_control"] == "market_cap_small" for p in picked)


def test_the_same_token_always_lands_in_the_same_group(conn):
    # A token drifting between groups between sweeps would make the whole
    # comparison meaningless while looking perfectly reasonable.
    s = make_settings(control_pct=30)
    rows = [refused(f"Tok{i}", "too_old") for i in range(60)]
    first = {p["token"] for p in paper.pick_control(rows, s)}
    second = {p["token"] for p in paper.pick_control(list(reversed(rows)), s)}
    assert first == second


def test_safety_refusals_are_never_traded_as_a_control(conn):
    # Buying a known honeypot for science is not science.
    s = make_settings(control_pct=100)
    rows = [refused("Tok1", "honeypot"), refused("Tok2", "wash_trading"),
            refused("Tok3", "rug_ratio"), refused("Tok4", "liquidity_drained"),
            refused("Tok5", "abandoned")]
    assert paper.pick_control(rows, s) == []


def test_judgement_refusals_are_eligible(conn):
    s = make_settings(control_pct=100)
    rows = [refused("Tok1", "market_cap_small"), refused("Tok2", "too_old"),
            refused("Tok3", "liquidity_thin"), refused("Tok4", "too_young")]
    assert len(paper.pick_control(rows, s)) == 4


def test_a_control_of_zero_trades_nothing_extra(conn):
    s = make_settings(control_pct=0)
    assert paper.pick_control([refused("Tok1", "too_old")], s) == []


def test_a_control_entry_is_tagged_in_storage(conn):
    s = make_settings(control_pct=100)
    picked = paper.pick_control([refused("Tok1", "too_old")], s)
    paper.run_entries(conn, s, picked)
    row = store.row(conn, "SELECT control, control_reason FROM ladders")
    assert row["control"] == 1
    assert row["control_reason"] == "too_old"


def test_an_ordinary_entry_is_not_tagged(conn):
    s = make_settings()
    paper.run_entries(conn, s, [observation()])
    assert store.row(conn, "SELECT control FROM ladders")["control"] == 0


# --- one ruler, not two --------------------------------------------------

def test_the_entry_price_comes_from_the_exit_feed(conn, monkeypatch):
    # The bug that invented 559,000 SOL: entries were priced by the screener
    # (GMGN) and exits by the tick feed (Jupiter). On 14 of 40 tokens those
    # disagreed by more than 1.5x - one by 31x - and every gap was booked as
    # profit, then compounded into the next stake.
    feed(monkeypatch, 2.0)                       # the feed says 2.0
    s = make_settings()
    paper.run_entries(conn, s, [observation(price=0.05)])   # screener says 0.05
    rung = store.row(conn, "SELECT entry_price FROM rungs")
    assert rung["entry_price"] == 2.0            # the feed wins, always


def test_no_entry_when_the_feed_has_no_price(conn, monkeypatch):
    # Better to skip than to enter at a price the stop will not recognise.
    monkeypatch.setattr(prices, "fetch", lambda mints: {})
    monkeypatch.setattr(prices, "save", lambda conn, ticks: 0)
    s = make_settings()
    paper.run_entries(conn, s, [observation(price=0.05)])
    assert store.row(conn, "SELECT COUNT(*) n FROM rungs")["n"] == 0
    assert store.row(conn, "SELECT reason FROM refusals")["reason"] == "no_price"


def test_entries_are_priced_in_one_batched_call(conn, monkeypatch):
    calls = []
    def counting(mints):
        mints = list(mints)
        calls.append(len(mints))
        return {m: prices.Tick(token=m, price=1.0, at=store.now()) for m in mints}
    monkeypatch.setattr(prices, "fetch", counting)
    monkeypatch.setattr(prices, "save", lambda conn, ticks: 0)
    s = make_settings()
    paper.run_entries(conn, s, [observation(token=f"T{i}", symbol=f"S{i}")
                                for i in range(12)])
    assert len(calls) == 1 and calls[0] == 12


# --- one tick is one reading --------------------------------------------

def test_a_violent_tick_is_held_until_a_second_agrees(conn, monkeypatch):
    # SCAM printed 15.8x for nine seconds. A trailing stop that believed it
    # would have raised its peak to a price with no bid behind it, then sold a
    # healthy position at a "loss" measured from that fantasy.
    s = make_settings(trail_pct=5, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 15.8)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT peak_price FROM rungs")["peak_price"] == 1.0
    feed(monkeypatch, 1.0)                     # the spike retraced: never real
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT peak_price FROM rungs")["peak_price"] == 1.0
    assert store.row(conn, "SELECT closed_at FROM rungs")["closed_at"] is None


def test_a_confirmed_move_is_acted_on(conn, monkeypatch):
    # The guard filters evidence, not size. A real 15x is why these tokens are
    # traded at all, and it costs exactly one polling interval.
    s = make_settings(trail_pct=5, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 15.8)
    paper.run_exits(conn, s)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT peak_price FROM rungs")["peak_price"] == 15.8


def test_ordinary_movement_is_never_delayed(conn, monkeypatch):
    s = make_settings(trail_pct=5, fee_pct=0)
    paper.run_entries(conn, s, [observation()])
    feed(monkeypatch, 1.4)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT peak_price FROM rungs")["peak_price"] == 1.4


def test_the_confirming_tick_must_actually_agree():
    # A second wild reading that disagrees with the first is not confirmation;
    # it is two bad quotes.
    assert paper.confirmed(1.0, 1.2, 0) is True          # ordinary
    assert paper.confirmed(1.0, 15.8, 0) is False        # first sighting
    assert paper.confirmed(1.0, 15.8, 15.0) is True      # agrees
    assert paper.confirmed(1.0, 15.8, 0.05) is False     # disagrees


# --- how busy the token is, read from the chain --------------------------

def test_a_thinly_traded_token_is_refused(conn, monkeypatch):
    # A token that trades twice a minute fills an entry and then holds it
    # hostage. Measured over 696 entries: requiring 10 trades in 10 seconds
    # took the median 30-minute peak from +21.2% to +34.4%.
    s = make_settings()
    depth_says(monkeypatch, False, "only 2 trades in 10s, needs 10")
    paper.run_entries(conn, s, [observation()])
    assert store.row(conn, "SELECT COUNT(*) n FROM ladders")["n"] == 0
    refusal = store.row(conn, "SELECT reason, detail FROM refusals ORDER BY id DESC")
    assert refusal["reason"] == "thin_trading"


def test_a_busy_token_is_allowed(conn, monkeypatch):
    s = make_settings()
    depth_says(monkeypatch, True)
    paper.run_entries(conn, s, [observation()])
    assert store.row(conn, "SELECT COUNT(*) n FROM ladders")["n"] == 1


def test_the_control_group_skips_the_depth_check(conn, monkeypatch):
    # The control exists to test the judgement floors by ignoring them. A
    # control entry that obeyed one of them would not be a control.
    s = make_settings()
    depth_says(monkeypatch, False, "thin")
    paper.run_entries(conn, s, [{**observation(), "_control": "liquidity_thin"}])
    assert store.row(conn, "SELECT COUNT(*) n FROM ladders")["n"] == 1


def test_the_check_can_be_switched_off(conn, monkeypatch):
    s = make_settings(depth_check=False)
    depth_says(monkeypatch, False, "thin")
    paper.run_entries(conn, s, [observation()])
    assert store.row(conn, "SELECT COUNT(*) n FROM ladders")["n"] == 1


# --- a token that stopped trading is a position with no exit -------------

def test_a_token_that_stopped_trading_is_closed(conn, monkeypatch):
    # CASH sat 2h53m on a single blockId while the feed answered instantly
    # every time. The feed was fine; the token was over. A trailing stop
    # cannot fire on it, because firing needs a new price and none is coming.
    s = make_settings(trail_pct=5, fee_pct=0, max_quiet_min=30)
    paper.run_entries(conn, s, [observation()])
    # The offline fixture stubs prices.save, so the tick goes in by hand.
    store.insert(conn, "ticks", {"token": TOKEN, "at": store.now() - 40 * 60,
                                 "price": 1.0, "block_id": 1, "source": "test"})
    done = paper.run_exits(conn, s)
    assert done and "no trade in" in done[0]
    assert store.row(conn, "SELECT closed_at FROM rungs")["closed_at"]


def test_a_token_still_trading_is_left_alone(conn, monkeypatch):
    s = make_settings(trail_pct=5, fee_pct=0, max_quiet_min=30)
    paper.run_entries(conn, s, [observation()])
    store.insert(conn, "ticks", {"token": TOKEN, "at": store.now(),
                                 "price": 1.0, "block_id": 1, "source": "test"})
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT closed_at FROM rungs")["closed_at"] is None


def test_silence_can_be_switched_off(conn, monkeypatch):
    s = make_settings(trail_pct=5, fee_pct=0, max_quiet_min=0)
    paper.run_entries(conn, s, [observation()])
    store.insert(conn, "ticks", {"token": TOKEN, "at": store.now() - 10 * 3600,
                                 "price": 1.0, "block_id": 1, "source": "test"})
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT closed_at FROM rungs")["closed_at"] is None


def test_the_feed_answering_is_recorded_apart_from_the_ticks(conn, monkeypatch):
    # Ticks are written once per block, so the newest tick says when the token
    # last TRADED. Whether the feed is working is a different question and for
    # a while the dashboard read one for the other.
    from metic import prices
    tick = prices.Tick(token=TOKEN, price=1.0, at=store.now(), block_id=7)
    prices.note_seen(conn, [tick])
    assert prices.feed_age(conn, TOKEN) >= 0
    assert prices.feed_age(conn, "NEVER-SEEN") == -1


# --- the target and the hard stop ---------------------------------------
#
# Added with the first measured strategy. The trail stays, but it is no longer
# the only thing that can close a position, and these two are measured from
# the entry price - a level that cannot drift.

def open_one(conn, monkeypatch, price=1.0, **overrides):
    s = make_settings(bankroll_sol=100, stake_pct=1, **overrides)
    feed(monkeypatch, price)
    paper.run_entries(conn, s, [observation(price=price)])
    return s


def test_a_target_closes_the_whole_entry(conn, monkeypatch):
    s = open_one(conn, monkeypatch, take_profit_pct=20, stop_pct=0, trail_pct=0)
    feed(monkeypatch, 1.25)
    lines = paper.run_exits(conn, s)
    rung = store.row(conn, "SELECT * FROM rungs")
    assert rung["result"] is not None
    assert "target +20%" in rung["reason"]
    assert lines and "took profit" in lines[0]


def test_a_target_does_not_fire_below_it(conn, monkeypatch):
    s = open_one(conn, monkeypatch, take_profit_pct=20, stop_pct=0, trail_pct=0)
    feed(monkeypatch, 1.19)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT * FROM rungs")["result"] is None


def test_the_hard_stop_is_measured_from_the_entry_not_the_peak(conn, monkeypatch):
    """The trail's promise is not kept: a 5% rule delivers -6.28% at the
    median because the price gaps between readings. A level measured from a
    price that cannot move is the one thing here that does not drift."""
    s = open_one(conn, monkeypatch, take_profit_pct=0, stop_pct=10, trail_pct=0)
    feed(monkeypatch, 2.0)          # peak far above the entry
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT * FROM rungs")["result"] is None
    feed(monkeypatch, 0.89)         # -11% from ENTRY, -55% from the peak
    paper.run_exits(conn, s)
    rung = store.row(conn, "SELECT * FROM rungs")
    assert rung["result"] is not None
    assert "hard stop" in rung["reason"]
    assert rung["stop_price"] == pytest.approx(0.9)


def test_the_target_is_checked_before_the_trail(conn, monkeypatch):
    """Both could fire on one tick. The target is the tighter promise, and a
    position that reached it should be recorded as having reached it."""
    s = open_one(conn, monkeypatch, take_profit_pct=20, stop_pct=0, trail_pct=5)
    feed(monkeypatch, 1.30)
    paper.run_exits(conn, s)
    assert "target" in store.row(conn, "SELECT * FROM rungs")["reason"]


def test_zero_turns_the_target_and_the_stop_off(conn, monkeypatch):
    """`0` means off, never 'sell immediately' and never 'stop at zero loss'.
    This is the single most dangerous ambiguity in a trading configuration."""
    s = open_one(conn, monkeypatch, take_profit_pct=0, stop_pct=0, trail_pct=0)
    feed(monkeypatch, 5.0)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT * FROM rungs")["result"] is None
    feed(monkeypatch, 0.01)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT * FROM rungs")["result"] is None


def test_the_trail_still_works_with_both_off(conn, monkeypatch):
    s = open_one(conn, monkeypatch, take_profit_pct=0, stop_pct=0, trail_pct=5)
    feed(monkeypatch, 2.0)
    paper.run_exits(conn, s)
    feed(monkeypatch, 1.85)         # -7.5% off the peak
    paper.run_exits(conn, s)
    assert "trailing" in store.row(conn, "SELECT * FROM rungs")["reason"]


def test_a_violent_tick_still_waits_for_a_second_one(conn, monkeypatch):
    """The confirmation rule predates this and must survive it: a fake spike
    that closed a healthy position is exactly what it exists to stop."""
    s = open_one(conn, monkeypatch, take_profit_pct=20, stop_pct=10, trail_pct=0)
    feed(monkeypatch, 0.05)         # a 95% fall in one reading
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT * FROM rungs")["result"] is None


# --- a token that stopped trading is not a position ----------------------
#
# The trailing stop cannot fire without a new price, and no new price is
# coming. Closing the entry is half the answer: the ladder re-enters the
# moment the token clears the floor, and it does clear it, because the floor
# reads the screener's daily totals and a daily total does not go quiet.

def quiet_for(monkeypatch, seconds):
    monkeypatch.setattr(prices, "quiet_for", lambda conn, token: seconds)


def test_a_quiet_token_closes_and_is_abandoned(conn, monkeypatch):
    s = open_one(conn, monkeypatch, max_quiet_min=1, abandon_when_quiet=True,
                 trail_pct=0, take_profit_pct=0, stop_pct=0)
    quiet_for(monkeypatch, 75)
    lines = paper.run_exits(conn, s)

    rung = store.row(conn, "SELECT * FROM rungs")
    assert rung["result"] is not None
    assert "stopped trading for 75s" in rung["reason"]
    assert store.is_abandoned(conn, TOKEN)
    assert store.row(conn, "SELECT abandoned FROM ladders")["abandoned"]
    assert lines and "abandoned" in lines[0]


def test_an_abandoned_token_is_never_entered_again(conn, monkeypatch):
    """The whole point of abandoning rather than closing."""
    s = open_one(conn, monkeypatch, max_quiet_min=1, abandon_when_quiet=True,
                 trail_pct=0, take_profit_pct=0, stop_pct=0)
    quiet_for(monkeypatch, 75)
    paper.run_exits(conn, s)

    monkeypatch.setattr(prices, "quiet_for", lambda conn, token: 0)
    paper.run_entries(conn, s, [observation()])
    assert store.row(conn, "SELECT COUNT(*) n FROM rungs")["n"] == 1


def test_it_can_close_without_abandoning(conn, monkeypatch):
    s = open_one(conn, monkeypatch, max_quiet_min=1, abandon_when_quiet=False,
                 trail_pct=0, take_profit_pct=0, stop_pct=0)
    quiet_for(monkeypatch, 75)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT * FROM rungs")["result"] is not None
    assert not store.is_abandoned(conn, TOKEN)


def test_under_the_threshold_nothing_happens(conn, monkeypatch):
    s = open_one(conn, monkeypatch, max_quiet_min=1, abandon_when_quiet=True,
                 trail_pct=0, take_profit_pct=0, stop_pct=0)
    quiet_for(monkeypatch, 59)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT * FROM rungs")["result"] is None
    assert not store.is_abandoned(conn, TOKEN)


def test_zero_holds_forever(conn, monkeypatch):
    """`0` means off. It must never read as 'give up immediately'."""
    s = open_one(conn, monkeypatch, max_quiet_min=0, abandon_when_quiet=True,
                 trail_pct=0, take_profit_pct=0, stop_pct=0)
    quiet_for(monkeypatch, 86_400)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT * FROM rungs")["result"] is None
    assert not store.is_abandoned(conn, TOKEN)


def test_a_token_never_priced_is_not_abandoned(conn, monkeypatch):
    """`quiet_for` returns -1 for a token it has never seen. That is 'no
    evidence', not 'silent forever' - and treating it as silence would
    abandon every token on the cycle it first opens."""
    s = open_one(conn, monkeypatch, max_quiet_min=1, abandon_when_quiet=True,
                 trail_pct=0, take_profit_pct=0, stop_pct=0)
    quiet_for(monkeypatch, -1)
    paper.run_exits(conn, s)
    assert store.row(conn, "SELECT * FROM rungs")["result"] is None
    assert not store.is_abandoned(conn, TOKEN)


def test_minutes_are_used_once_it_is_long(conn, monkeypatch):
    s = open_one(conn, monkeypatch, max_quiet_min=1, abandon_when_quiet=True,
                 trail_pct=0, take_profit_pct=0, stop_pct=0)
    quiet_for(monkeypatch, 480)
    paper.run_exits(conn, s)
    assert "8min" in store.row(conn, "SELECT reason FROM rungs")["reason"]


# --- what the token's own chart says -------------------------------------
#
# The moving averages found nothing worth entering ON. These are exclusions.

def history(conn, token, points):
    """points: [(seconds_ago, price), ...] oldest first."""
    now = store.now()
    for ago, price in points:
        store.insert(conn, "ticks", {"token": token, "at": now - ago,
                                     "price": price, "block_id": 10_000 - ago})


def blowoff(conn, token=TOKEN):
    """A vertical move: flat for four minutes, then straight up."""
    pts = [(300 - i * 10, 1.0) for i in range(24)]
    pts += [(60 - i * 5, 1.0 + i * 0.30) for i in range(12)]
    history(conn, token, pts)


def test_a_blow_off_is_refused(conn):
    s = make_settings(blowoff_ratio=1.10, blowoff_slope_pct=8)
    blowoff(conn)
    ok, why = paper.shape_of(conn, s, TOKEN)
    assert not ok
    assert "blow-off" in why


def test_a_steady_climb_is_not_a_blow_off(conn):
    """A high ratio alone is a token that has simply risen. Both halves of
    the test have to hold or this refuses every winner."""
    s = make_settings(blowoff_ratio=1.10, blowoff_slope_pct=8)
    history(conn, TOKEN, [(300 - i * 10, 1.0 + i * 0.004) for i in range(30)])
    assert paper.shape_of(conn, s, TOKEN)[0]


def test_no_history_passes(conn):
    """A token's FIRST entry never has history. Refusing it would refuse
    every ladder's opening rung - the same rule the depth check follows."""
    s = make_settings(blowoff_ratio=1.10, blowoff_slope_pct=8)
    ok, why = paper.shape_of(conn, s, TOKEN)
    assert ok and "no history" in why
    history(conn, TOKEN, [(20, 1.0), (10, 1.0)])
    assert paper.shape_of(conn, s, TOKEN)[0]


def test_zero_turns_each_exclusion_off(conn):
    blowoff(conn)
    assert paper.shape_of(conn, make_settings(blowoff_ratio=0, blowoff_slope_pct=8,
                                              dead_zone_vol_pct=0), TOKEN)[0]
    assert paper.shape_of(conn, make_settings(blowoff_ratio=1.10, blowoff_slope_pct=0,
                                              dead_zone_vol_pct=0), TOKEN)[0]


def test_the_dead_zone_ships_off(conn):
    """It frees a slot rather than avoiding a loss, and there is no slot
    limit yet."""
    from metic.settings import BY_KEY
    assert BY_KEY["DEAD_ZONE_VOL_PCT"].default == 0.0
    s = make_settings(blowoff_ratio=0, blowoff_slope_pct=0, dead_zone_vol_pct=1.0)
    history(conn, TOKEN, [(300 - i * 10, 1.0) for i in range(30)])
    ok, why = paper.shape_of(conn, s, TOKEN)
    assert not ok and "dead" in why


def test_a_refused_shape_opens_nothing(conn, monkeypatch):
    s = make_settings(blowoff_ratio=1.10, blowoff_slope_pct=8,
                      bankroll_sol=100, stake_pct=1)
    blowoff(conn)
    feed(monkeypatch, 5.0)
    paper.run_entries(conn, s, [observation(price=5.0)])
    assert store.row(conn, "SELECT COUNT(*) n FROM rungs")["n"] == 0
    assert store.row(conn, "SELECT reason FROM refusals")["reason"] == "bad_shape"


def test_a_control_entry_ignores_the_shape(conn, monkeypatch):
    """It skips every judgement floor. This exclusion above all needs a
    control group, because the measurement behind it is small."""
    s = make_settings(blowoff_ratio=1.10, blowoff_slope_pct=8,
                      bankroll_sol=100, stake_pct=1)
    blowoff(conn)
    feed(monkeypatch, 5.0)
    paper.run_entries(conn, s, [{**observation(price=5.0),
                                 "_control": "liquidity_thin"}])
    assert store.row(conn, "SELECT COUNT(*) n FROM rungs")["n"] == 1
