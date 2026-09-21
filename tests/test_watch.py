"""Watching refused tokens without buying them.

Every test here encodes something that would silently corrupt the training set
rather than crash: a watch that never ends, a held token priced twice, a
research feature allowed to delay an exit.
"""

from __future__ import annotations

import pytest

from metic import paper, prices, store, watch
from metic.settings import FIELDS, Settings
from metic.errors import MeticError

TOKEN = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"
OTHER = "So11111111111111111111111111111111111111112"


def make_settings(**overrides):
    values = {f.key: f.default for f in FIELDS}
    values.update({k.upper(): v for k, v in overrides.items()})
    return Settings(values)


@pytest.fixture()
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(prices, "fetch", lambda mints: {
        m: prices.Tick(token=m, price=1.0, at=store.now()) for m in mints})
    monkeypatch.setattr(paper, "depth_of",
                        lambda conn, s, token, price=0.0: (True, "stubbed"))


def refused(token=TOKEN, code="liquidity_thin", **over):
    base = {"token": token, "symbol": "ZEBRA", "_code": code,
            "liquidity": 4_000, "market_cap": 9_000, "age_min": 5}
    base.update(over)
    return base


def test_a_refused_token_is_enrolled_and_priced(conn):
    s = make_settings(watch_max=10, watch_min=30)
    assert watch.enrol(conn, [refused()], s) == [TOKEN]
    assert watch.run(conn, s) == 1
    tick = store.row(conn, "SELECT * FROM ticks WHERE token = ?", (TOKEN,))
    assert tick["source"] == watch.SOURCE


def test_watching_buys_nothing(conn):
    """The whole point. A watch that opened a position would be a control
    entry with no tag on it, which is worse than no watch at all."""
    s = make_settings(watch_max=10, watch_min=30)
    watch.enrol(conn, [refused()], s)
    watch.run(conn, s)
    assert store.row(conn, "SELECT COUNT(*) n FROM rungs")["n"] == 0
    assert store.row(conn, "SELECT COUNT(*) n FROM ladders")["n"] == 0


def test_zero_means_off(conn):
    """`0` disables, the same as every other threshold in this project."""
    assert watch.enrol(conn, [refused()], make_settings(watch_max=0, watch_min=30)) == []
    assert watch.enrol(conn, [refused()], make_settings(watch_max=10, watch_min=0)) == []


def test_the_ceiling_is_respected(conn):
    s = make_settings(watch_max=2, watch_min=30)
    rows = [refused(token=f"tok{i}") for i in range(5)]
    assert len(watch.enrol(conn, rows, s)) == 2
    assert len(watch.active(conn)) == 2


def test_a_watch_ends_and_frees_its_slot(conn):
    """A watch that never expires fills the ceiling within an hour and the
    feature quietly stops enrolling anything new."""
    s = make_settings(watch_max=1, watch_min=30)
    at = store.now()
    watch.enrol(conn, [refused()], s, at=at)
    assert watch.enrol(conn, [refused(token=OTHER)], s, at=at) == []

    later = at + 31 * 60
    assert watch.expire(conn, later) == 1
    assert watch.active(conn, later) == []
    assert watch.enrol(conn, [refused(token=OTHER)], s, at=later) == [OTHER]


def test_a_token_is_not_enrolled_twice(conn):
    """It reappears in the trending list every sweep. Re-enrolling would
    restart its clock forever and overlap two watches in the tick table."""
    s = make_settings(watch_max=10, watch_min=30)
    watch.enrol(conn, [refused()], s)
    assert watch.enrol(conn, [refused()], s) == []
    assert len(watch.active(conn)) == 1


def test_a_held_token_is_never_watched(conn):
    """It is already priced by run_exits on a faster clock. Two writers on one
    token fight over the block-id dedup and each drops the other's ticks."""
    s = make_settings(watch_max=10, watch_min=30, bankroll_sol=100, stake_pct=1)
    paper.run_entries(conn, s, [{"token": TOKEN, "symbol": "ZEBRA",
                                 "liquidity": 60_000, "market_cap": 400_000,
                                 "age_min": 90, "price": 1.0, "is_honeypot": 0}])
    assert store.row(conn, "SELECT COUNT(*) n FROM rungs")["n"] == 1
    assert watch.enrol(conn, [refused()], s) == []


def test_safety_refusals_are_watched_too(conn):
    """Nothing is bought, so there is nothing to be unsafe about - and how a
    honeypot's price actually behaves is worth having on record."""
    s = make_settings(watch_max=10, watch_min=30)
    assert watch.enrol(conn, [refused(code="honeypot")], s) == [TOKEN]


def test_a_dead_feed_does_not_raise_into_the_cycle(conn, monkeypatch):
    """Research must never be the reason an exit is late. The runner catches
    MeticError; anything else would reach the bare handler and beat the
    heartbeat with a research failure."""
    s = make_settings(watch_max=10, watch_min=30)
    watch.enrol(conn, [refused()], s)

    def dead(mints):
        raise MeticError("price feed: HTTP 429")
    monkeypatch.setattr(prices, "fetch", dead)
    with pytest.raises(MeticError):
        watch.run(conn, s)


def test_the_watchlist_table_survives_an_existing_database(conn):
    """New tables cannot go in SCHEMA: it does not run against a database that
    already exists. This is the migration equivalent for a whole table."""
    conn.execute("DROP TABLE watchlist")
    store.migrate(conn)
    s = make_settings(watch_max=10, watch_min=30)
    assert watch.enrol(conn, [refused()], s) == [TOKEN]
