"""How busy a token is, with whose money, and what that means for an entry."""

from __future__ import annotations

from metic import depth
from metic.settings import FIELDS, Settings


def make_settings(**overrides):
    values = {f.key: f.default for f in FIELDS}
    values.update({k.upper(): v for k, v in overrides.items()})
    return Settings(values)


def measured(trades=20, window=10, avg=180.0, median=128.0, tiny=0.2, read=10):
    return depth.Depth(trades=trades, window_sec=window, avg_usd=avg,
                       covered_sec=222, median_usd=median, tiny_share=tiny,
                       read=read, buys=12, sells=8)


def test_a_token_nobody_is_trading_is_refused():
    # 696 entries, scored by the peak the token reached in the 30 minutes
    # after entry: no filter gave +21.2% median, 10 trades in 10s gave +34.4%.
    ok, why = depth.verdict(measured(trades=2), make_settings())
    assert not ok
    assert "2 trades" in why


def test_a_busy_token_with_real_money_passes():
    ok, why = depth.verdict(measured(trades=25), make_settings())
    assert ok
    assert "typical" in why


def test_ten_trades_of_fifty_cents_is_not_a_token_worth_entering():
    # Joedson's question, and the one a count cannot answer. On a token up
    # 250% with $100k of liquidity, real swaps ran $45 to $1,102 - and $0.58
    # trades sat beside them. Ten of each give the same count.
    ok, why = depth.verdict(measured(trades=10, median=0.50, avg=0.60), make_settings())
    assert not ok
    assert "busy with nothing" in why


def test_a_window_made_of_dust_is_bot_noise():
    # A token can show a hundred trades in ten seconds and all of them be dust.
    ok, why = depth.verdict(measured(trades=100, median=25.0, tiny=0.9),
                            make_settings())
    assert not ok
    assert "bot noise" in why


def test_the_median_is_used_so_one_whale_cannot_vouch_for_a_dead_book():
    # Nine trades of a dollar and one of ten thousand average out to a
    # thousand. The median says what is really going on.
    ok, _ = depth.verdict(measured(trades=10, avg=1000.0, median=1.0, tiny=0.9),
                          make_settings())
    assert not ok


def test_a_high_average_trade_is_refused_when_that_ceiling_is_on():
    # A high average means FEW LARGE trades - a token being moved rather than
    # traded. Above a $300 average, nothing in the sample reached +50%.
    s = make_settings(max_avg_trade_usd=300)
    ok, why = depth.verdict(measured(avg=5_000, median=4_000, tiny=0.0), s)
    assert not ok
    assert "above" in why


def test_a_median_of_three_thousand_would_refuse_almost_everything():
    # The median trade in this database is $43.84 and only 0.1% of
    # observations average $3,000 or more. Kept as a test because the number
    # looked reasonable when it was proposed.
    s = make_settings(min_median_trade_usd=3000, max_tiny_share_pct=0)
    assert not depth.verdict(measured(median=43.84), s)[0]
    assert not depth.verdict(measured(median=157.40), s)[0]   # 90th percentile
    assert not depth.verdict(measured(median=959.74), s)[0]   # 99th


def test_each_threshold_is_off_at_zero():
    s = make_settings(min_trades_in_window=0, min_median_trade_usd=0,
                      max_tiny_share_pct=0, max_avg_trade_usd=0)
    assert depth.verdict(measured(trades=1, median=0.01, tiny=1.0), s)[0]


def test_sizes_that_could_not_be_read_are_not_evidence():
    # The public node throttles batched getTransaction - 5 of 20 came back
    # with 429s. A window nobody could size is not a bad token.
    ok, why = depth.verdict(measured(read=0, median=0, tiny=0), make_settings())
    assert ok
    assert "unread" in why
    assert not depth.verdict(measured(read=0), make_settings(depth_required=True))[0]


def test_an_unreadable_chain_does_not_decide_by_itself():
    assert depth.verdict(None, make_settings(depth_required=False))[0]
    assert not depth.verdict(None, make_settings(depth_required=True))[0]


def test_the_window_is_reported_as_a_rate():
    assert measured(trades=30, window=10).per_10s == 30
    assert measured(trades=30, window=60).per_10s == 5


def test_sizing_needs_a_price_to_mean_anything():
    # A token delta is not a dollar until something says what the token is
    # worth, and guessing would be worse than declining to measure.
    assert depth.trade_sizes(["sig"], "MINT", token_price=0) == ([], 0, 0, [])
    assert depth.trade_sizes([], "MINT", token_price=200) == ([], 0, 0, [])


def test_the_pool_reader_asks_for_version_1_transactions(monkeypatch):
    # Asked for version 0, the node answers every v1 transaction with an error
    # item, and the sizing read those as swaps that moved nothing.
    asked = []

    def fake_post(url, body, timeout=30):
        asked.extend(call["params"][1]["maxSupportedTransactionVersion"] for call in body)
        return []

    monkeypatch.setattr(depth, "_post", fake_post)
    depth.trade_sizes(["a", "b"], "TOKEN", 1.0)
    assert asked and min(asked) >= 1
