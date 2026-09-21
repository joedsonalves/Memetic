"""Re-running a measurement against any database.

The two functions worth testing here are the ones that turned a +18pp result
into -0.3pp: counting each token once, and splitting by token rather than by
the clock.
"""

from __future__ import annotations

import io

import pytest

from metic import store, study


def test_each_token_counts_once_however_many_rows_it_has():
    """One token with a hundred overlapping decision points outvoted fifty
    tokens with two, and that is the whole reason the moving-average result
    looked real."""
    rows = [{"token": "loud", "peak": 100.0} for _ in range(100)]
    rows += [{"token": f"quiet{i}", "peak": 0.0} for i in range(50)]
    assert study.med([r["peak"] for r in rows]) == pytest.approx(100.0)
    assert study.med(study.by_token(rows)) == pytest.approx(0.0)


def test_a_token_contributes_the_median_of_its_own_rows():
    rows = [{"token": "a", "peak": 0.0}, {"token": "a", "peak": 10.0},
            {"token": "a", "peak": 100.0}, {"token": "b", "peak": 5.0}]
    assert sorted(study.by_token(rows)) == [5.0, 10.0]


def test_by_token_reads_the_key_it_is_given():
    rows = [{"token": "a", "peak": 1.0, "end": -50.0}]
    assert study.by_token(rows, "end") == [-50.0]


def test_the_split_holds_out_whole_tokens():
    """A token priced for an hour straddles any cut by time, so a time split
    validates a rule against its own training data."""
    # a quarter of the tokens are good, so the held-out baseline is 0
    # whichever half is drawn and the lift cannot come out of the shuffle
    rows = []
    for i in range(60):
        for _ in range(10):
            rows.append({"token": f"t{i}", "peak": 50.0 if i % 4 == 0 else 0.0,
                         "end": 0.0})
    got = study.disjoint_split(rows, lambda r: r["peak"] >= 50, rounds=10)
    assert got["splits"] == 10
    assert got["lift"] == pytest.approx(50.0)
    assert got["positive"] == 100.0


def test_a_rule_that_does_nothing_splits_to_nothing():
    rows = [{"token": f"t{i}", "peak": 10.0, "end": 0.0}
            for i in range(40) for _ in range(5)]
    got = study.disjoint_split(rows, lambda r: True, rounds=10)
    assert got["lift"] == pytest.approx(0.0)


def test_too_few_tokens_returns_nothing_rather_than_a_number():
    rows = [{"token": "a", "peak": 1.0, "end": 0.0}] * 50
    assert study.disjoint_split(rows, lambda r: True) == {}


def test_the_blow_off_needs_both_halves():
    """A high ratio alone is a token that has risen; a steep slope alone is
    one that is moving. Only together are they a vertical move."""
    assert study.BLOWOFF({"ratio": 1.2, "slope": 9})
    assert not study.BLOWOFF({"ratio": 1.2, "slope": 2})
    assert not study.BLOWOFF({"ratio": 1.0, "slope": 9})


def test_every_study_runs_on_an_empty_database(tmp_path):
    """It is pointed at archives, and an archive can be anything. A study
    that raises on thin data cannot be used to find out that the data is
    thin."""
    conn = store.connect(tmp_path / "empty.db")
    try:
        for name, run in study.STUDIES.items():
            out = io.StringIO()
            run(conn, out)
            assert out.getvalue()
    finally:
        conn.close()


def test_summarise_of_nothing_is_empty_not_a_zero():
    assert study.summarise([]) == {}
