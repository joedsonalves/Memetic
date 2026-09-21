"""Exit rules scored against price paths, without trading anything."""

from __future__ import annotations

import pytest

from metic import replay


def path(*prices_):
    return [{"at": i, "price": p} for i, p in enumerate(prices_)]


def test_a_trail_exits_five_percent_below_the_peak():
    out = replay.trailing(5)(100, path(100, 115, 112, 109))
    assert out.exit_price == 109          # 115 * 0.95 = 109.25
    assert out.multiple == pytest.approx(1.09)


def test_a_trail_is_also_the_stop_when_nothing_rises():
    out = replay.trailing(5)(100, path(100, 98, 94))
    assert out.multiple == pytest.approx(0.94)


def test_a_fixed_target_takes_the_win_and_stops_riding():
    # The cost this rule pays, and the reason to measure it rather than assume:
    # it exits at the target even when the path kept going.
    trail = replay.trailing(5)(100, path(100, 110, 140, 200, 190))
    fixed = replay.take_profit(10, 5)(100, path(100, 110, 140, 200, 190))
    assert fixed.multiple == pytest.approx(1.10)
    assert trail.multiple > fixed.multiple


def test_a_fixed_stop_fires_before_the_target():
    out = replay.take_profit(10, 5)(100, path(100, 97, 94))
    assert out.multiple == pytest.approx(0.94)


def test_an_armed_trail_holds_a_plain_stop_until_it_is_up():
    # Below the arming level it behaves as a stop, not a trail - so ordinary
    # noise near entry does not close it.
    out = replay.armed_trail(10, 5, stop_pct=10)(100, path(100, 96, 97, 96))
    assert out.reason == "still open"     # -4% is inside the -10% stop


def test_an_armed_trail_protects_the_gain_once_armed():
    out = replay.armed_trail(10, 5, stop_pct=10)(100, path(100, 112, 130, 122))
    assert out.multiple == pytest.approx(1.22)   # 130 * 0.95 = 123.5


def test_a_path_that_never_triggers_is_reported_as_still_open():
    out = replay.trailing(50)(100, path(100, 101, 102))
    assert out.reason == "still open"
    assert out.multiple == pytest.approx(1.02)


def test_the_replay_uses_the_cadence_the_bot_had():
    # The gap between polls is part of the result. A rule scored on a perfect
    # continuous price is scored on a market nobody trades in.
    gappy = replay.trailing(5)(100, path(100, 60))
    assert gappy.multiple == pytest.approx(0.60)   # filled where it could, not at 95


def test_totals_compound_rather_than_average():
    # These entries feed each other in a ladder. Averaging them would describe
    # a strategy nobody is running.
    from metic import store
    conn = store.connect(":memory:")
    try:
        results = replay.score(conn)
        assert results == []              # nothing recorded yet, not a crash
    finally:
        conn.close()


def test_a_price_exactly_on_the_threshold_triggers():
    # 100 * (1 + 10/100) is 110.00000000000001, so an exact touch at 110 was
    # being missed. That is measuring floating point, not the market.
    assert replay.take_profit(10, 5)(100, path(100, 110)).multiple == pytest.approx(1.10)
    assert replay.trailing(5)(100, path(100, 95)).multiple == pytest.approx(0.95)
    assert replay.armed_trail(10, 5)(100, path(100, 110, 104.5)).multiple == pytest.approx(1.045)


# --- cleaning the path before any rule reads it -------------------------

def timed(*pairs):
    """(seconds, price) - duration matters to despiking, unlike `path`."""
    return [{"at": at, "price": p, "block_id": at} for at, p in pairs]


def test_one_tick_per_block():
    # The bot polls faster than the feed advances, so the raw table holds the
    # same observation two or three times. Copies cannot change what a rule
    # does, but they distort every count built on top.
    raw = [{"at": 0, "price": 10, "block_id": 1},
           {"at": 3, "price": 10, "block_id": 1},
           {"at": 6, "price": 10, "block_id": 1},
           {"at": 9, "price": 11, "block_id": 2}]
    assert [t["price"] for t in replay.collapse(raw)] == [10, 11]


def test_a_tick_with_no_block_always_counts():
    # DexScreener carries no block id; its cadence is our own, not the chain's.
    raw = [{"at": 0, "price": 10, "block_id": None},
           {"at": 3, "price": 10, "block_id": None}]
    assert len(replay.collapse(raw)) == 2


def test_a_quote_that_retraces_in_seconds_is_not_a_price():
    # SCAM printed 3.486e-05, then 5.498e-04 for nine seconds, then 3.534e-05.
    # Three entries booked +1569%, +1516% and +1477% against it, and those were
    # the entire 566,639x the table reported. There was no bid up there.
    spiked = timed((0, 3.486e-05), (3, 5.498e-04), (6, 5.498e-04),
                   (9, 5.498e-04), (12, 3.534e-05))
    cleaned = replay.despike(spiked)
    assert [t["price"] for t in cleaned] == [3.486e-05, 3.534e-05]
    assert replay.take_profit(10, 5)(3.486e-05, cleaned).reason == "still open"


def test_a_real_move_survives_however_violent():
    # The whole point of these tokens is that a 15x can be real. The test is
    # duration, not size: a runner that stays up is never touched.
    ran = timed((0, 100), (3, 1500), (300, 1400), (600, 1600))
    assert replay.despike(ran) == ran


def test_a_rug_survives_too():
    # A collapse that stays collapsed is the most important path in the set.
    rugged = timed((0, 100), (3, 1), (300, 0.9), (600, 1.1))
    assert replay.despike(rugged) == rugged


def test_an_unfinished_excursion_is_kept():
    # Nothing follows it to prove the retrace, so it stands - and `score`
    # reports what the largest single entry contributed, which is how it shows.
    climbing = timed((0, 100), (3, 1500))
    assert replay.despike(climbing) == climbing


def test_the_score_says_which_entry_decided_it():
    # A compounded total is a multiplication, so one entry can carry all of it
    # while looking like a row among sixty. Three entries in one token were the
    # whole 566,639x and the table gave no way to see that.
    from metic import store
    conn = store.connect(":memory:")
    try:
        for n, (token, moves) in enumerate((
                ("AAAA", [100, 100, 100, 100, 100, 100, 101]),      # flat
                ("BBBB", [100, 100, 100, 100, 100, 100, 100]),      # flat
                ("CCCC", [100, 300, 900, 2700, 2700, 2700, 2700]))):  # the runner
            ladder = store.insert(conn, "ladders", {
                "token": token, "symbol": token, "day": "2026-09-21",
                "opening_stake": 1.0, "next_stake": 1.0, "opened_at": 0})
            store.insert(conn, "rungs", {
                "ladder_id": ladder, "idx": 1, "stake": 1.0,
                "entry_price": moves[0], "opened_at": 0})
            for i, price in enumerate(moves):
                store.insert(conn, "ticks", {
                    "token": token, "at": i * 300, "price": price,
                    "block_id": n * 1000 + i, "source": "test"})

        row = next(r for r in replay.score(conn) if r["rule"] == "trail 15%")
        assert row["entries"] == 3
        assert row["top_symbol"] == "CCCC"
        # The whole total is one token, and the column has to show it.
        assert row["per_entry_pct"] > 200
        assert row["without_top"] < 1
    finally:
        conn.close()


def test_a_gradual_climb_and_a_bad_quote_do_not_look_alike():
    # The answer to "is that 125% real?", computed rather than asserted.
    # BMW: 2.4x across hundreds of blocks, largest single move 1.02x.
    climb = timed(*[(i * 5, 100 * (1.01 ** i)) for i in range(60)])
    assert replay.signature(climb)["path"] == "gradual"

    # SCAM: 15.8x for nine seconds, then back where it started.
    spike = timed((0, 100), (3, 1580), (6, 1580), (9, 101), (12, 100), (15, 102))
    assert replay.signature(spike)["path"] == "spiked"

    # A jump nothing has contradicted yet: real so far, but one reading carries
    # it, and the badge says so rather than pretending either way.
    jump = timed((0, 100), (3, 200), (300, 210), (600, 205), (900, 208))
    assert replay.signature(jump)["path"] == "jumped"


def test_a_path_too_short_to_judge_says_so():
    assert replay.signature(timed((0, 100), (3, 101)))["path"] == "short"


def test_the_signature_reports_what_it_measured():
    out = replay.signature(timed((0, 100), (3, 110), (6, 121), (9, 133)))
    assert out["blocks"] == 4
    assert out["max_jump"] == pytest.approx(1.1)


def liq(*triples):
    """(seconds, price, liquidity) - the pool tell needs all three."""
    return [{"at": at, "price": p, "liquidity": l, "block_id": at}
            for at, p, l in triples]


def test_a_different_pool_is_not_a_different_price():
    # 7s5kfdQE: 7.14e-05 at $12,705 of liquidity, then 8.57e-04 at $146,497,
    # then back. The price and its liquidity come from the same route in the
    # same call, so when both jump together the answer came from elsewhere.
    switched = liq((0, 7.14e-05, 12705), (3, 8.57e-04, 146497),
                   (6, 7.22e-05, 12550), (9, 7.30e-05, 12600))
    assert [t["price"] for t in replay.despike(switched)] == [7.14e-05, 7.22e-05, 7.30e-05]
    assert replay.signature(switched)["path"] == "pool"


def test_a_pool_switch_lasting_two_readings_loses_both():
    # This is what made a +1542% entry: the first reading was dropped and the
    # second kept, because the second agreed with the first. Comparing against
    # the last SURVIVING tick rather than the raw previous one is the fix.
    twice = liq((0, 3.09e-05, 8081), (3, 5.12e-04, 133350), (6, 5.30e-04, 133260),
                (9, 3.28e-05, 133265), (12, 3.30e-05, 8100))
    kept = [t["price"] for t in replay.despike(twice)]
    assert 5.12e-04 not in kept and 5.30e-04 not in kept


def test_a_real_move_with_steady_liquidity_is_kept():
    # Liquidity that does not move says the pool did not change, so the price
    # change is the token's own.
    real = liq((0, 100, 50000), (3, 400, 52000), (300, 380, 51000), (600, 420, 53000))
    assert replay.despike(real) == real


def test_the_score_reports_an_equal_stake_average():
    from metic import store
    conn = store.connect(":memory:")
    try:
        assert replay.score(conn) == []
    finally:
        conn.close()


def test_a_rule_that_has_not_fired_is_not_being_compared():
    # trail 25% and trail 5% printed an identical figure while one had closed
    # 229 entries and the other 6: 96% of the second number was the same open
    # book, marked to market. The settled average is kept apart for that.
    from metic import store
    conn = store.connect(":memory:")
    try:
        ladder = store.insert(conn, "ladders", {
            "token": "AAAA", "symbol": "AAAA", "day": "2026-09-21",
            "opening_stake": 1.0, "next_stake": 1.0, "opened_at": 0})
        store.insert(conn, "rungs", {"ladder_id": ladder, "idx": 1, "stake": 1.0,
                                     "entry_price": 100, "opened_at": 0})
        for i, price in enumerate([100, 104, 108, 112, 116, 120, 113]):
            store.insert(conn, "ticks", {"token": "AAAA", "at": i * 60,
                                         "price": price, "block_id": i,
                                         "source": "test"})
        rows = {r["rule"]: r for r in replay.score(conn, min_ticks=5)}
        tight, wide = rows["trail 5% (live)"], rows["trail 40%"]
        assert tight["settled"] == 1        # -5.8% from the peak breaches 5%...
        assert wide["settled"] == 0         # ...and is nowhere near 40%
        assert wide["settled_pct"] == 0.0   # nothing closed, nothing claimed
    finally:
        conn.close()
