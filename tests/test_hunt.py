"""Where candidate wallets come from, and which are refused on sight."""

from __future__ import annotations

import sqlite3

import pytest

from metic import hunt, store, tags, wallets

A = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
B = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
C = "41vRncq4mkPJmBzzE9vxmhYMFwJWyAaEYZsLGiStV6e7"


@pytest.fixture()
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


# --- the tag table is Memetic's, not MemeSol's ---------------------------

def test_a_short_holder_is_a_compliment_here():
    """MemeSol shrugs at paper_hand. Here it is the job description, and this
    is the clearest single difference between the two projects."""
    assert tags.describe("paper_hand")["verdict"] == "good"


def test_a_long_holder_is_disqualifying_here():
    """diamond_hand is neutral in MemeSol. Copying one means holding a
    memecoin for days behind somebody who meant to."""
    assert tags.describe("diamond_hand")["verdict"] == "bad"


def test_a_sniper_is_skilled_and_uncopyable():
    """The edge is being first. By the time the trade is visible the edge is
    spent, and copying it is paying their slippage without their speed."""
    assert tags.describe("sniper")["verdict"] == "bad"


def test_fomo_is_left_open_because_the_lag_decides_it():
    """Buying into something already running is most of what day trading is.
    Refusing it would refuse the style being looked for."""
    assert tags.describe("fomo")["verdict"] == "neutral"


def test_one_bad_tag_outweighs_any_number_of_good_ones():
    assert tags.worst("smart_degen,pump_smart,sniper") == "bad"
    assert tags.worst("smart_degen,paper_hand") == "good"
    assert tags.worst("photon,gmgn") == "neutral"
    assert tags.worst("") == "neutral"


def test_an_unknown_tag_reads_as_look_this_up_not_as_fine():
    described = tags.describe("some_tag_gmgn_added_last_week")
    assert described["verdict"] == "neutral"
    assert described["source"] == "none"
    assert described["text"] != ""


def test_a_terminal_tag_says_nothing_about_skill():
    assert tags.describe("photon")["kind"] == "terminal"
    assert tags.describe("photon")["verdict"] == "neutral"


# --- refusing before it costs a call -------------------------------------

def test_a_clean_wallet_becomes_a_candidate(conn):
    assert hunt.consider(conn, A, "pool") == "new"
    assert wallets.get(conn, A)["state"] == "candidate"


def test_a_bad_tag_refuses_it_before_anything_costs_a_call(conn):
    """A sniper refused on arrival never costs the two calls it would take to
    discover it is fast and unfollowable."""
    assert hunt.consider(conn, A, "memesol", tag_list="smart_degen,sniper") == "refused"
    row = wallets.get(conn, A)
    assert row["state"] == "rejected"
    assert "sniper" in row["reject_reason"]


def test_the_refusal_says_what_the_tag_means_not_just_its_name(conn):
    """A reason that only names the tag is not something anyone can argue
    with six weeks later."""
    hunt.consider(conn, A, "memesol", tag_list="diamond_hand")
    assert "long term" in wallets.get(conn, A)["reject_reason"]


def test_a_second_sighting_is_counted_not_rewritten(conn):
    hunt.consider(conn, A, "pool")
    assert hunt.consider(conn, A, "pool") == "seen"
    assert wallets.get(conn, A)["sightings"] == 2


def test_a_bad_tag_arriving_late_still_refuses(conn):
    """A wallet is seen in a pool first, with no tags, and MemeSol's import
    brings the tags afterwards. The refusal must not need the tags to have
    been there first."""
    hunt.consider(conn, A, "pool")
    assert hunt.consider(conn, A, "memesol", tag_list="bundler") == "refused"
    assert wallets.get(conn, A)["state"] == "rejected"


def test_a_wallet_already_being_followed_is_not_re_refused(conn):
    """`consider` only ever touches a candidate. A tag arriving after a
    decision was made does not quietly reverse it behind the dashboard."""
    hunt.consider(conn, A, "pool")
    wallets.follow(conn, A)
    hunt.consider(conn, A, "memesol", tag_list="sniper")
    assert wallets.get(conn, A)["state"] == "following"


def test_a_pasted_ticker_never_becomes_a_candidate(conn):
    assert hunt.consider(conn, "BONK", "pool") == ""
    assert wallets.counts(conn)["total"] == 0


# --- the free source -----------------------------------------------------

def test_the_pool_harvest_collects_everyone_it_was_handed(conn):
    assert hunt.from_pool(conn, (A, B, C)) == {"new": 3, "seen": 0, "refused": 0}
    assert wallets.counts(conn)["candidate"] == 3


def test_the_same_trader_twice_in_one_window_is_one_wallet(conn):
    """depth.Depth.traders is already deduplicated, but a repeat must be
    counted as a sighting rather than lost or double-created."""
    hunt.from_pool(conn, (A,))
    assert hunt.from_pool(conn, (A,)) == {"new": 0, "seen": 1, "refused": 0}
    assert wallets.get(conn, A)["sightings"] == 2


def test_an_empty_reading_is_not_an_error(conn):
    assert hunt.from_pool(conn, ()) == {"new": 0, "seen": 0, "refused": 0}
    assert hunt.from_pool(conn, None) == {"new": 0, "seen": 0, "refused": 0}


def test_a_pool_full_of_junk_addresses_collects_nothing(conn):
    assert hunt.from_pool(conn, ("", "x", None)) == {"new": 0, "seen": 0,
                                                     "refused": 0}


# --- the head start ------------------------------------------------------

def memesol_db(path, rows):
    """A stand-in for MemeSol's candidates table, with only the columns the
    import is allowed to read."""
    other = sqlite3.connect(path)
    other.execute(
        "CREATE TABLE candidates (address TEXT PRIMARY KEY, name TEXT, "
        " tags TEXT, trades_seen INTEGER, last_seen INTEGER, status TEXT, "
        " roi REAL, avg_hold_hours REAL, style TEXT, realized_profit REAL)")
    other.executemany(
        "INSERT INTO candidates VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    other.commit()
    other.close()
    return path


def test_memesols_verdict_does_not_cross(conn, tmp_path):
    """A wallet MemeSol rejected for being too fast to copy is one this
    project is specifically looking for. Its shortlist and its reject pile
    arrive here as the same thing: addresses nobody has measured yet."""
    path = memesol_db(tmp_path / "memesol.db", [
        (A, "Scalper", "", 9, 1, "rejected", 0.05, 0.1,
         "grinder, scalper", 30.0),
        (B, "Big shot", "", 2, 1, "shortlisted", 4.2, 61.0,
         "one big shot, swing trader", 90_000.0),
    ])
    result = hunt.import_memesol(conn, path)
    assert result == {"read": 2, "new": 2, "seen": 0, "refused": 0}
    for address in (A, B):
        row = wallets.get(conn, address)
        assert row["state"] == "candidate"
        assert row["source"] == "memesol"
        assert row["roi"] == 0
        assert row["median_hold_min"] == 0
        assert row["realized_usd"] == 0
        assert row["profiled_at"] is None


def test_the_label_and_the_tags_do_cross(conn, tmp_path):
    """Those are facts about the wallet rather than MemeSol's opinion of it,
    and the tags are what makes a free refusal possible."""
    path = memesol_db(tmp_path / "memesol.db", [
        (A, "Nice name", "smart_degen,photon", 1, 1, "shortlisted", 0, 0, "", 0),
    ])
    hunt.import_memesol(conn, path)
    row = wallets.get(conn, A)
    assert row["label"] == "Nice name"
    assert row["tags"] == "smart_degen,photon"


def test_an_imported_wallet_with_a_bad_tag_is_refused_on_arrival(conn, tmp_path):
    path = memesol_db(tmp_path / "memesol.db", [
        (A, "", "dev_bot,bundler", 1, 1, "shortlisted", 0, 0, "", 0),
        (B, "", "paper_hand", 1, 1, "rejected", 0, 0, "", 0),
    ])
    result = hunt.import_memesol(conn, path)
    assert result["refused"] == 1
    assert result["new"] == 1
    assert wallets.get(conn, A)["state"] == "rejected"
    assert wallets.get(conn, B)["state"] == "candidate"


def test_importing_twice_does_not_duplicate_anyone(conn, tmp_path):
    path = memesol_db(tmp_path / "memesol.db", [
        (A, "", "", 1, 1, "shortlisted", 0, 0, "", 0)])
    hunt.import_memesol(conn, path)
    result = hunt.import_memesol(conn, path)
    assert result["new"] == 0
    assert result["seen"] == 1
    assert wallets.counts(conn)["total"] == 1


def test_a_wallet_seen_in_our_pools_keeps_that_source(conn, tmp_path):
    """Which source found a wallet is how the two are compared later. The
    import must not relabel a wallet we found ourselves."""
    hunt.consider(conn, A, "pool")
    path = memesol_db(tmp_path / "memesol.db", [
        (A, "", "", 1, 1, "shortlisted", 0, 0, "", 0)])
    hunt.import_memesol(conn, path)
    assert wallets.get(conn, A)["source"] == "pool"


def test_a_missing_memesol_says_so_rather_than_importing_nothing(conn, tmp_path):
    """An import that quietly finds zero wallets looks exactly like an import
    that worked and MemeSol had none."""
    with pytest.raises(FileNotFoundError):
        hunt.import_memesol(conn, tmp_path / "not-here.db")


def test_the_import_never_writes_to_memesol(conn, tmp_path):
    """MemeSol is normally running while this runs."""
    path = memesol_db(tmp_path / "memesol.db", [
        (A, "", "", 1, 1, "shortlisted", 0, 0, "", 0)])
    hunt.import_memesol(conn, path)
    other = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        assert other.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 1
    finally:
        other.close()


# --- the wiring ----------------------------------------------------------
#
# `paper.depth_of` is where the harvest actually happens, and a wiring that
# is not tested is a wiring that silently does not happen. These reach
# through the real `depth_of` rather than the stub the engine tests use.

def make_settings(**overrides):
    from metic.settings import FIELDS, Settings
    values = {f.key: f.default for f in FIELDS}
    values.update({k.upper(): v for k, v in overrides.items()})
    return Settings(values)


def depth_reading(monkeypatch, traders):
    from metic import depth, paper
    monkeypatch.setattr(paper.depth, "measure", lambda *a, **k: depth.Depth(
        trades=30, window_sec=10, avg_usd=50.0, covered_sec=10,
        median_usd=44.0, read=12, buys=6, sells=6, traders=tuple(traders)))


def test_an_entry_check_collects_the_wallets_it_already_paid_for(conn, monkeypatch):
    from metic import paper
    depth_reading(monkeypatch, (A, B))
    paper.depth_of(conn, make_settings(), "token", price=1.0)
    assert wallets.counts(conn)["candidate"] == 2


def test_collecting_can_be_turned_off(conn, monkeypatch):
    from metic import paper
    depth_reading(monkeypatch, (A, B))
    paper.depth_of(conn, make_settings(hunt_from_pools=False), "token", price=1.0)
    assert wallets.counts(conn)["total"] == 0


def test_the_depth_verdict_is_unchanged_by_collecting(conn, monkeypatch):
    """Research must never alter a trading decision, in either direction."""
    from metic import paper
    depth_reading(monkeypatch, (A, B))
    on = paper.depth_of(conn, make_settings(), "token", price=1.0)
    off = paper.depth_of(conn, make_settings(hunt_from_pools=False),
                         "token", price=1.0)
    assert on == off


def test_an_unreadable_pool_collects_nobody_and_does_not_raise(conn, monkeypatch):
    from metic import paper
    from metic.errors import MeticError
    monkeypatch.setattr(paper.depth, "measure",
                        lambda *a, **k: (_ for _ in ()).throw(MeticError("rpc")))
    ok, why = paper.depth_of(conn, make_settings(depth_required=False),
                             "token", price=1.0)
    assert ok is True
    assert wallets.counts(conn)["total"] == 0


def test_collecting_must_never_be_why_an_entry_check_fails(conn, monkeypatch):
    """A research feature that can throw inside the entry path is a research
    feature that can stop the bot trading."""
    from metic import paper
    depth_reading(monkeypatch, (A,))
    monkeypatch.setattr(
        hunt, "from_pool",
        lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
    ok, why = paper.depth_of(conn, make_settings(), "token", price=1.0)
    assert ok is True
