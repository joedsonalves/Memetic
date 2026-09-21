"""How busy a token is, and what that should mean for an entry."""

from __future__ import annotations

from metic import depth
from metic.settings import FIELDS, Settings


def make_settings(**overrides):
    values = {f.key: f.default for f in FIELDS}
    values.update({k.upper(): v for k, v in overrides.items()})
    return Settings(values)


def measured(trades=20, window=10, avg=80.0):
    return depth.Depth(trades=trades, window_sec=window, avg_usd=avg,
                       buys=12, sells=8, covered_sec=222)


def test_a_token_nobody_is_trading_is_refused():
    # 696 entries, scored by the peak the token reached in the 30 minutes
    # after entry: no filter gave +21.2% median, 10 trades in 10s gave +34.4%.
    ok, why = depth.verdict(measured(trades=2), make_settings())
    assert not ok
    assert "2 trades" in why


def test_a_busy_token_passes():
    ok, _ = depth.verdict(measured(trades=25), make_settings())
    assert ok


def test_a_high_average_trade_is_refused_not_rewarded():
    # The counter-intuitive one, and the reason this ceiling exists: a high
    # average means FEW LARGE trades - a token being moved rather than traded.
    # Above a $300 average, not one token in the sample reached +50%.
    # Switched on explicitly, because it ships off: the size measurement is
    # not trustworthy yet even though the rule it would enforce is.
    s = make_settings(max_avg_trade_usd=300)
    ok, why = depth.verdict(measured(avg=5_000), s)
    assert not ok
    assert "above" in why


def test_the_size_rules_ship_off():
    # Not because they are wrong - the measurement behind them is. A rule that
    # reads $0.42 on a token trading for real would refuse everything.
    s = make_settings()
    assert s.min_avg_trade_usd == 0
    assert s.max_avg_trade_usd == 0
    assert depth.verdict(measured(avg=0.42), s)[0]


def test_a_saturated_window_is_a_floor_not_a_count():
    # One call returns 100 swaps. When all of them land inside the window the
    # token is busier than this can see, and "at least 100" is the honest
    # reading - which is fine for an "at least N" test and wrong for a rate.
    busy = depth.Depth(trades=100, window_sec=10, avg_usd=0, buys=0, sells=0,
                       covered_sec=0, saturated=True)
    assert busy.saturated
    assert depth.verdict(busy, make_settings())[0]


def test_a_trade_size_of_three_thousand_would_refuse_almost_everything():
    # The median trade in this database is $43.84 and only 0.1% of
    # observations average $3,000 or more, so a floor there is a floor above
    # the whole market. Kept as a test because the number looked reasonable.
    s = make_settings(min_avg_trade_usd=3000, max_avg_trade_usd=0)
    assert not depth.verdict(measured(avg=43.84), s)[0]
    assert not depth.verdict(measured(avg=157.40), s)[0]     # the 90th percentile
    assert not depth.verdict(measured(avg=959.74), s)[0]     # the 99th


def test_each_threshold_is_off_at_zero():
    s = make_settings(min_trades_in_window=0, min_avg_trade_usd=0,
                      max_avg_trade_usd=0)
    assert depth.verdict(measured(trades=1, avg=99_999), s)[0]


def test_an_unreadable_chain_does_not_decide_by_itself():
    # A node that did not answer is not evidence about a token. Which way that
    # falls is a setting, made explicitly.
    assert depth.verdict(None, make_settings(depth_required=False))[0]
    assert not depth.verdict(None, make_settings(depth_required=True))[0]


def test_the_window_is_reported_as_a_rate():
    assert measured(trades=30, window=10).per_10s == 30
    assert measured(trades=30, window=60).per_10s == 5


def test_size_needs_a_sol_price_to_mean_anything():
    # A lamport delta is not a dollar until something says what SOL is worth,
    # and guessing would be worse than declining to measure.
    assert depth.trade_sizes(["sig"], sol_price=0) == (0.0, 0, 0)
    assert depth.trade_sizes([], sol_price=200) == (0.0, 0, 0)
