"""Scoring entry rules, and refusing to score one that reads the future.

The leakage tests are the reason this module exists. A leaked feature does not
crash: it validates perfectly, gets promoted, does nothing live, and the
conclusion drawn is that the market changed. Every one of these encodes a way
that could happen quietly.
"""

from __future__ import annotations

import pytest

from metic import store, train

TOKEN = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"
OTHER = "So11111111111111111111111111111111111111112"


@pytest.fixture()
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


def observe(conn, token=TOKEN, at=1_000, **fields):
    row = {"token": token, "symbol": "ZEBRA", "seen_at": at,
           "liquidity": 20_000, "market_cap": 50_000, "age_min": 30,
           "swaps_rate": 80, "buy_share": 0.65, "rug_ratio": 0.1}
    row.update(fields)
    store.insert(conn, "observations", row)


def path(conn, token=TOKEN, at=1_000, prices=(1.0, 1.5, 2.0, 1.8, 1.6)):
    for i, price in enumerate(prices):
        store.insert(conn, "ticks", {"token": token, "at": at + i * 10,
                                     "price": price, "block_id": at + i})


# --- the label ----------------------------------------------------------

def test_the_label_is_the_peak_after_the_observation(conn):
    observe(conn)
    path(conn)
    rows = train.samples(conn)
    assert len(rows) == 1
    assert train.label(rows[0]) == pytest.approx(100.0)       # 1.0 -> 2.0
    assert train.label(rows[0], "end") == pytest.approx(60.0)  # 1.0 -> 1.6


def test_a_path_with_too_few_ticks_is_skipped_not_estimated(conn):
    observe(conn)
    path(conn, prices=(1.0, 1.2))
    assert train.samples(conn) == []


def test_ticks_before_the_observation_are_not_part_of_the_label(conn):
    """The entry price is the first tick at or after the look. A tick from
    before it would make the token's own history part of our outcome."""
    observe(conn, at=1_000)
    path(conn, at=500, prices=(9.0, 9.0, 9.0, 9.0, 9.0))
    path(conn, at=1_000, prices=(1.0, 1.5, 2.0, 1.8, 1.6))
    rows = train.samples(conn)
    assert train.label(rows[0]) == pytest.approx(100.0)


def test_the_window_ends_at_thirty_minutes(conn):
    """Everything in the vault is scored on this window. A move after it
    belongs to a different measurement."""
    observe(conn)
    path(conn, prices=(1.0, 1.1, 1.2, 1.1, 1.0))
    store.insert(conn, "ticks", {"token": TOKEN, "at": 1_000 + train.LABEL_SEC + 60,
                                 "price": 50.0, "block_id": 99_999})
    assert train.label(train.samples(conn)[0]) == pytest.approx(20.0)


def test_a_retraced_spike_does_not_become_the_label(conn):
    """`replay.despike` runs over the path first. A nine-second quote was
    566,639x once already."""
    observe(conn)
    path(conn, prices=(1.0, 1.0, 20.0, 1.0, 1.0, 1.1))
    assert train.label(train.samples(conn)[0]) == pytest.approx(10.0)


def test_a_watched_token_is_a_sample_like_any_other(conn):
    """The whole point of watch.py. A refused token with a recorded path is
    worth exactly as much here as a bought one."""
    observe(conn, passed=0, verdict_code="liquidity_thin")
    path(conn)
    for tick in store.rows(conn, "SELECT id FROM ticks"):
        store.update(conn, "ticks", {"source": "watch"}, "id = ?", (tick["id"],))
    assert len(train.samples(conn)) == 1


# --- leakage ------------------------------------------------------------

def test_a_rule_reading_the_label_raises(conn):
    observe(conn)
    path(conn)
    rows = train.samples(conn)
    with pytest.raises(train.Leakage):
        train.score("cheat", lambda o: o.get("peak", 0) > 50, rows)


def test_a_rule_reading_a_whole_life_feature_raises(conn):
    """`down_share` separates beautifully and is mostly the future."""
    observe(conn)
    path(conn)
    rows = train.samples(conn)
    with pytest.raises(train.Leakage) as exc:
        train.score("cheat", lambda o: o.get("down_share", 0) < 30, rows)
    assert "whole life" in str(exc.value)


def test_the_error_says_which_field_and_why(conn):
    """The difference between a five-second fix and an afternoon."""
    with pytest.raises(train.Leakage) as exc:
        train.check_rule(lambda o: o.get("peak_market_cap", 0) > 1)
    assert "peak_market_cap" in str(exc.value)
    assert "future" in str(exc.value)


def test_an_unknown_field_raises_rather_than_returning_none(conn):
    """A silent None makes the rule False on every row - a filter that looks
    useless rather than broken."""
    with pytest.raises(train.Leakage):
        train.check_rule(lambda o: o.get("invented_field", 0) > 1)


def test_square_brackets_are_guarded_too(conn):
    with pytest.raises(train.Leakage):
        train.check_rule(lambda o: o["peak"] > 1)


def test_an_entry_time_field_passes_the_guard(conn):
    train.check_rule(lambda o: o.get("liquidity", 0) > 1)
    train.check_rule(lambda o: o.get("buy_share", 0) > 0.5)


def test_every_shipped_rule_survives_the_guard():
    """If one of these leaks, nothing else in the module is trustworthy."""
    for name, rule in train.RULES.items():
        train.check_rule(rule)


def test_truncating_the_future_does_not_change_a_verdict(conn):
    """The check that catches the subtle cases. A rule that reads only
    entry-time fields must say the same thing about a row whose path was cut
    short as about the full one - if it does not, it read the future."""
    observe(conn)
    path(conn, prices=(1.0, 1.5, 2.0, 1.8, 1.6))
    full = train.samples(conn)[0]

    conn.execute("DELETE FROM ticks WHERE at > 1020")
    path(conn, at=1_030, prices=(0.1, 0.1, 0.1))
    short = train.samples(conn)[0]

    for name, rule in train.RULES.items():
        assert rule(full) == rule(short), name


# --- scoring ------------------------------------------------------------

def test_a_rule_that_fires_on_nothing_scores_zero_not_the_open_book(conn):
    """A rule that has not fired is not being compared. The replay table
    printed the same 6.06% for a rule that closed 3 entries and one that
    closed 232."""
    observe(conn)
    path(conn)
    rows = train.samples(conn)
    result = train.score("never", lambda o: _n(o.get("liquidity")) > 1e12, rows)
    assert result.n == 0
    assert result.median_peak == 0.0
    assert result.lift == 0.0


def _n(v):
    return float(v or 0)


def test_thin_is_reported_rather_than_dropped(conn):
    observe(conn)
    path(conn)
    rows = train.samples(conn)
    assert train.score("all", lambda o: True, rows).thin is True


def test_lift_is_measured_against_the_unfiltered_median(conn):
    for i in range(6):
        observe(conn, token=f"tok{i}", at=1_000 + i,
                liquidity=50_000 if i < 3 else 1_000)
        path(conn, token=f"tok{i}", at=1_000 + i,
             prices=(1.0, 2.0, 2.0, 2.0, 2.0) if i < 3 else (1.0, 1.0, 1.0, 1.0, 1.0))
    rows = train.samples(conn)
    rich = train.score("rich", train.band("liquidity", 10_000, 0), rows)
    assert rich.median_peak == pytest.approx(100.0)
    assert rich.lift == pytest.approx(50.0)     # book median is 50%


def test_the_largest_contributor_can_be_removed(conn):
    """One token appearing twenty times can be an entire result."""
    for i in range(4):
        observe(conn, token=TOKEN, at=1_000 + i * 100)
        path(conn, token=TOKEN, at=1_000 + i * 100,
             prices=(1.0, 5.0, 5.0, 5.0, 5.0))
    observe(conn, token=OTHER, at=9_000)
    path(conn, token=OTHER, at=9_000, prices=(1.0, 1.1, 1.1, 1.1, 1.1))

    rows = train.samples(conn)
    everything = train.score("all", lambda o: True, rows)
    trimmed = train.without_largest("all", lambda o: True, rows)
    assert everything.median_peak == pytest.approx(400.0)
    assert trimmed.median_peak == pytest.approx(10.0)
    assert TOKEN[:8] in trimmed.name


# --- walk forward -------------------------------------------------------

def test_the_split_is_by_the_clock(conn):
    """A random split puts the same minute of the same token on both sides,
    and a rule validated against its own training data is validated against
    nothing."""
    for i in range(20):
        at = 1_000 + i * 100
        observe(conn, token=f"tok{i}", at=at,
                liquidity=50_000 if i >= 10 else 1_000)
        path(conn, token=f"tok{i}", at=at,
             prices=(1.0, 3.0, 3.0, 3.0, 3.0) if i >= 10
             else (1.0, 1.0, 1.0, 1.0, 1.0))

    rows = train.samples(conn)
    out = train.walk_forward(rows, {"rich": train.band("liquidity", 10_000, 0)},
                             slices=2)
    fold = out[0]["folds"][0]
    # Everything rich is in the second half, so the rule fires on none of the
    # training slice and all of the validation slice. A random split could not
    # produce that, which is how the test knows the cut was by time.
    assert fold["train"].n == 0
    assert fold["valid"].n == 10


def test_ranking_is_on_the_worst_fold_not_the_average(conn):
    """A rule that works in one regime and fails in another is not a rule,
    and an average hides exactly that."""
    for i in range(30):
        at = 1_000 + i * 100
        observe(conn, token=f"tok{i}", at=at, liquidity=50_000)
        # good in the first third, terrible in the last
        prices = (1.0, 4.0, 4.0, 4.0, 4.0) if i < 10 else (1.0, 1.0, 1.0, 1.0, 1.0)
        path(conn, token=f"tok{i}", at=at, prices=prices)

    rows = train.samples(conn)
    out = train.walk_forward(rows, {"rich": train.band("liquidity", 10_000, 0)},
                             slices=3)
    entry = out[0]
    assert len(entry["folds"]) == 2
    assert entry["worst_lift"] == min(f["valid"].lift for f in entry["folds"])


def test_too_little_data_returns_nothing_rather_than_a_number(conn):
    observe(conn)
    path(conn)
    assert train.walk_forward(train.samples(conn), train.RULES, slices=2) == []


# --- bootstrap ----------------------------------------------------------

def test_a_rule_that_does_nothing_has_an_interval_touching_zero(conn):
    for i in range(40):
        observe(conn, token=f"tok{i}", at=1_000 + i * 100)
        path(conn, token=f"tok{i}", at=1_000 + i * 100,
             prices=(1.0, 1.5, 1.5, 1.5, 1.5))
    rows = train.samples(conn)
    lo, hi, positive = train.bootstrap(rows, lambda o: True, rounds=200)
    assert lo <= 0 <= hi
    assert positive == 0.0


def test_the_bootstrap_is_deterministic(conn):
    """A confidence interval that moves between runs is not a measurement."""
    for i in range(40):
        observe(conn, token=f"tok{i}", at=1_000 + i * 100,
                liquidity=50_000 if i % 2 else 1_000)
        path(conn, token=f"tok{i}", at=1_000 + i * 100,
             prices=(1.0, 3.0, 3.0, 3.0, 3.0) if i % 2
             else (1.0, 1.0, 1.0, 1.0, 1.0))
    rows = train.samples(conn)
    rule = train.band("liquidity", 10_000, 0)
    assert train.bootstrap(rows, rule, rounds=200) == \
           train.bootstrap(rows, rule, rounds=200)
