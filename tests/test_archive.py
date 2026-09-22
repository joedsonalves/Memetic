"""Putting a run away intact, and starting the next one clean.

The reset is the only irreversible thing in this project, so every test here
is about the order of operations or about what must survive it.
"""

from __future__ import annotations

import sqlite3

import pytest

from metic import archive, chain, store, wallets

ADDRESS = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
MINT = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"


def _trade() -> chain.Trade:
    return chain.Trade(signature="sig-1", wallet=ADDRESS, side="buy",
                       mint=MINT, amount=1_000.0, balance_before=0.0,
                       balance_after=1_000.0, fraction=None, sol_delta=-1.0,
                       at=1_700_000_000)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "ARCHIVE_DIR", tmp_path / "archive")
    path = tmp_path / "memetic.db"
    conn = store.connect(path)
    store.insert(conn, "observations", {"token": "tok", "seen_at": 1, "symbol": "Z"})
    store.insert(conn, "ticks", {"token": "tok", "at": 1, "price": 1.0})
    store.insert(conn, "refusals", {"at": 1, "reason": "too_old"})
    store.insert(conn, "pairs", {"token": "tok", "pair": "pool", "seen_at": 1})
    store.insert(conn, "watchlist", {"token": "tok", "started_at": 1, "until": 2})
    conn.execute("INSERT INTO settings (key, value) VALUES ('MIN_LIQUIDITY_USD', '6000')")
    yield conn
    conn.close()


def test_the_archive_holds_every_row(db):
    result = archive.run(db, label="a-run")
    assert result["archive"].exists()
    kept = sqlite3.connect(f"file:{result['archive']}?mode=ro", uri=True)
    try:
        assert kept.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 1
        assert kept.execute("SELECT COUNT(*) FROM ticks").fetchone()[0] == 1
        assert kept.execute("SELECT COUNT(*) FROM refusals").fetchone()[0] == 1
        # the settings the run was actually made under travel with it, or the
        # archive cannot say which strategy produced it
        assert kept.execute("SELECT value FROM settings WHERE key = "
                            "'MIN_LIQUIDITY_USD'").fetchone()[0] == "6000"
    finally:
        kept.close()


def test_the_live_database_is_emptied(db):
    archive.run(db, label="a-run")
    for table in ("observations", "ticks", "refusals", "watchlist"):
        assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_the_pool_cache_survives(db):
    """A pool address does not change. Rebuilding the cache costs an API call
    per token to learn something already known."""
    archive.run(db, label="a-run")
    assert db.execute("SELECT COUNT(*) FROM pairs").fetchone()[0] == 1


def test_the_previous_strategys_overrides_are_cleared(db):
    """The important half. A stored MIN_LIQUIDITY_USD of 6,000 silently vetoes
    a new default of 8,000 - the new floor never runs while every log line
    says it did."""
    archive.run(db, label="a-run")
    assert db.execute("SELECT COUNT(*) FROM settings").fetchone()[0] == 0


def test_overrides_can_be_kept_on_purpose(db):
    archive.run(db, label="a-run", keep_settings=True)
    assert db.execute("SELECT value FROM settings WHERE key = "
                      "'MIN_LIQUIDITY_USD'").fetchone()[0] == "6000"


def test_ids_start_again(db):
    """AUTOINCREMENT counts from the high-water mark otherwise, so a fresh run
    would open at entry #1,594 and every id in the vault would be ambiguous
    between two runs."""
    archive.run(db, label="a-run")
    store.insert(db, "observations", {"token": "new", "seen_at": 2})
    assert db.execute("SELECT id FROM observations").fetchone()[0] == 1


def test_nothing_is_cleared_when_the_copy_fails(db, monkeypatch):
    """The one outcome here that cannot be undone. A reset after a failed
    archive is a lost run."""
    def broken(conn, target):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(archive, "copy_to", broken)

    with pytest.raises(sqlite3.OperationalError):
        archive.run(db, label="a-run")
    assert db.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM settings").fetchone()[0] == 1


def test_a_short_copy_is_caught_and_nothing_is_cleared(db, monkeypatch):
    """The backup API can succeed and still land something wrong. Counting is
    cheap; discovering it later is not possible at all."""
    real = archive.counts
    calls = {"n": 0}

    def lying(conn):
        calls["n"] += 1
        out = real(conn)
        if calls["n"] > 1:              # the verification read
            out["observations"] = 0
        return out
    monkeypatch.setattr(archive, "counts", lying)

    with pytest.raises(RuntimeError, match="short on observations"):
        archive.run(db, label="a-run")
    assert db.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 1


def test_an_existing_archive_is_never_overwritten(db):
    result = archive.run(db, label="a-run", at=1_000_000)
    assert result["archive"].exists()
    with pytest.raises(FileExistsError):
        archive.run(db, label="a-run", at=1_000_000)


def test_the_label_lands_in_the_filename(db):
    result = archive.run(db, label="before the first strategy")
    assert "before-the-first-strategy" in result["archive"].name


def test_the_archive_opens_on_its_own(db):
    """train.py and replay.py take a path. Every measurement in the vault has
    to stay reproducible against the run that produced it."""
    result = archive.run(db, label="a-run")
    kept = store.connect(result["archive"])
    try:
        assert store.rows(kept, "SELECT * FROM observations")[0]["token"] == "tok"
    finally:
        kept.close()


def test_a_reset_database_still_works(db):
    """It is the same file the runner had open. If the schema did not survive
    the vacuum, the next cycle finds out instead of this test."""
    archive.run(db, label="a-run")
    store.insert(db, "ticks", {"token": "fresh", "at": 9, "price": 2.0})
    assert store.rows(db, "SELECT * FROM ticks")[0]["token"] == "fresh"
    store.beat(db, "")


# --- the mimetic tables --------------------------------------------------

def test_what_a_wallet_did_is_run_data(db):
    """`wallet_trades` is the wallet-side twin of `observations`, and it
    belongs to the run that recorded it."""
    conn = db
    wallets.see(conn, ADDRESS, "pool")
    wallets.record(conn, _trade())
    archive.run(conn, label="test")
    assert store.row(conn, "SELECT COUNT(*) n FROM wallet_trades")["n"] == 0


def test_the_wallets_themselves_survive_a_reset(db):
    """Finding a wallet costs days of watching. A pool address costs one
    call - that is why they are on different piles."""
    conn = db
    wallets.see(conn, ADDRESS, "pool")
    wallets.see(conn, ADDRESS, "pool")
    archive.run(conn, label="test")
    kept = wallets.get(conn, ADDRESS)
    assert kept is not None
    assert kept["sightings"] == 2
    assert kept["source"] == "pool"


def test_a_judgement_made_by_the_old_rule_does_not_survive(db):
    """A run ends because the rule changed. A wallet still marked 'following'
    afterwards is one the new rule never examined, being copied while the
    dashboard says it was profiled."""
    conn = db
    wallets.see(conn, ADDRESS, "pool")
    wallets.profiled(conn, ADDRESS, {"roundtrips": 22, "median_hold_min": 6.0,
                                     "trades_per_hour": 3.0, "win_rate": 0.61,
                                     "median_pct": 5.5, "median_sol": 0.4,
                                     "profile_window_h": 24.0})
    wallets.follow(conn, ADDRESS)
    wallets.set_cursor(conn, ADDRESS, "sig-from-the-old-run")

    archive.run(conn, label="test")

    back = wallets.get(conn, ADDRESS)
    assert back["state"] == "candidate"
    assert back["roundtrips"] == 0
    assert back["win_rate"] == 0
    assert back["profiled_at"] is None
    assert back["following_since"] is None
    # The cursor goes too: a cursor kept across a reset would have the new run
    # start reading a wallet from wherever the old one stopped.
    assert back["last_signature"] == ""


def test_a_refusal_by_the_old_rule_does_not_survive_either(db):
    """Rejections are as much the old rule's opinion as the profiles are, and
    a wallet the new rule would have taken must get its chance."""
    conn = db
    wallets.see(conn, ADDRESS, "pool")
    wallets.reject(conn, ADDRESS, "holds 40 minutes, floor 15")
    archive.run(conn, label="test")
    back = wallets.get(conn, ADDRESS)
    assert back["state"] == "candidate"
    assert back["reject_reason"] == ""


def test_the_archive_keeps_the_wallets_the_live_database_forgets(db):
    """Stripping the live row is only safe because the archive holds the
    whole thing - profile, state and all."""
    conn = db
    wallets.see(conn, ADDRESS, "pool")
    wallets.profiled(conn, ADDRESS, {"roundtrips": 22, "win_rate": 0.61})
    wallets.follow(conn, ADDRESS)
    result = archive.run(conn, label="test")

    saved = sqlite3.connect(f"file:{result['archive']}?mode=ro", uri=True)
    saved.row_factory = sqlite3.Row
    try:
        row = saved.execute("SELECT * FROM targets").fetchone()
    finally:
        saved.close()
    assert row["state"] == "following"
    assert row["roundtrips"] == 22
