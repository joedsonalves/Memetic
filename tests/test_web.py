"""The dashboard is a page of JavaScript living inside a Python string.

Nothing in Python's tooling looks at it, so a mismatched quote sits there
happily until the browser silently renders nothing. That has now happened
twice, so it is a test.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import tempfile

import pytest

from metic import settings, store, web


def test_the_pages_javascript_parses():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = re.search(r"<script>(.*?)</script>", web.PAGE, re.S)
    assert script, "the page should have a script block"
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                     encoding="utf-8") as handle:
        handle.write(script.group(1))
        path = handle.name
    try:
        result = subprocess.run([node, "--check", path],
                                capture_output=True, text=True)
    finally:
        pathlib.Path(path).unlink(missing_ok=True)
    assert result.returncode == 0, result.stderr


def test_every_render_function_is_called_on_load():
    # A panel that is defined and never rendered is a panel nobody notices is
    # missing - the page just quietly has a hole in it.
    defined = set(re.findall(r"function (render\w+)\(", web.PAGE))
    load = re.search(r"async function load\(\).*?\n}", web.PAGE, re.S).group(0)
    called = set(re.findall(r"(render\w+)\(\)", load))
    assert defined == called, f"never called: {defined - called}"


def test_state_is_json_serialisable_on_an_empty_database():
    import json
    conn = store.connect(":memory:")
    try:
        json.dumps(web.state(conn), default=str)
    finally:
        conn.close()


def test_every_setting_has_help_text():
    # The help is the only place the floors are labelled as hypotheses, which
    # is the difference between a number being questioned and being obeyed.
    for field in settings.FIELDS:
        assert field.help.strip(), field.key
        assert field.label.strip(), field.key


def test_every_numeric_setting_has_a_sensible_step():
    # Without one the browser steps every number by 1, which on a priority fee
    # means jumping in whole SOL - about $110 a click.
    for field in settings.describe():
        if field["kind"] not in ("int", "float"):
            continue
        assert field["step"] != "any", field["key"]
        assert float(field["step"]) > 0, field["key"]


def test_the_priority_fee_steps_in_thousandths_not_whole_sol():
    fee = next(f for f in settings.describe() if f["key"] == "PRIORITY_FEE")
    assert float(fee["step"]) <= 0.001


def test_tooltips_inside_tables_use_the_native_title():
    # A styled bubble inside a horizontally scrolling table gets clipped by the
    # scroll container. Outside one it is the readable option.
    assert "const hint = (t) =>" in web.PAGE and 'title="' in web.PAGE
    assert 'class="tip"' in web.PAGE


def test_the_bankroll_card_shows_what_the_bot_actually_sizes_against():
    # It used to show the raw setting, which never moves - so the dashboard
    # said 100 SOL while new ladders were being sized against 98.5. A number on
    # screen that is not the number being used is worse than no number.
    from metic import paper, settings as st
    conn = store.connect(":memory:")
    try:
        values = {f.key: f.default for f in st.FIELDS}
        values["BANKROLL_SOL"] = 100.0
        s = st.Settings(values)
        # a realised loss the card has to reflect
        pid = store.insert(conn, "ladders", {
            "token": "T", "day": store.today(), "opened_at": store.now(),
            "opening_stake": 1.0, "next_stake": 1.0})
        store.insert(conn, "rungs", {
            "ladder_id": pid, "idx": 1, "stake": 1.0, "opened_at": store.now(),
            "result": 0.5, "fees": 0.0})
        card = web.money(conn, s)
        assert card["started"] == 100.0
        assert card["bankroll"] < 100.0
        assert card["bankroll"] == paper.effective_bankroll(conn, s)
        assert card["next_open"] < 1.0
    finally:
        conn.close()


def test_a_schema_change_reaches_a_database_that_already_exists():
    # CREATE TABLE IF NOT EXISTS does nothing to a table that already exists,
    # so a new column is invisible to every database with real data in it.
    # The runner died with "table ladders has no column named control".
    import sqlite3
    import tempfile
    import pathlib as _p
    path = _p.Path(tempfile.mkdtemp()) / "old.db"
    old = sqlite3.connect(path)
    # The real shape of `ladders` before the control group existed - a
    # stripped-down fake would only prove the fake migrates.
    old.executescript("""
        CREATE TABLE ladders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT NOT NULL,
            symbol TEXT NOT NULL DEFAULT '', day TEXT NOT NULL,
            opened_at INTEGER NOT NULL, opening_stake REAL NOT NULL,
            next_stake REAL NOT NULL, max_rungs INTEGER NOT NULL DEFAULT 0,
            max_wins INTEGER NOT NULL DEFAULT 0, trail_pct REAL NOT NULL DEFAULT 0,
            wins INTEGER NOT NULL DEFAULT 0, losses INTEGER NOT NULL DEFAULT 0,
            realized REAL NOT NULL DEFAULT 0, fees_paid REAL NOT NULL DEFAULT 0,
            stopped TEXT NOT NULL DEFAULT '', abandoned TEXT NOT NULL DEFAULT '',
            closed_at INTEGER, paper INTEGER NOT NULL DEFAULT 1,
            UNIQUE (token, day));
        INSERT INTO ladders (token, day, opened_at, opening_stake, next_stake)
        VALUES ('OldToken', '2026-09-20', 1789900000, 1.0, 1.0);
    """)
    old.close()

    conn = store.connect(path)
    try:
        columns = [r[1] for r in conn.execute("PRAGMA table_info(ladders)")]
        assert "control" in columns
        assert "control_reason" in columns
        # and the row that was already there survives, defaulted
        row = store.row(conn, "SELECT token, control FROM ladders")
        assert row["token"] == "OldToken"
        assert row["control"] == 0
    finally:
        conn.close()


# --- one expression, one place -------------------------------------------
#
# The same profit arithmetic was written out by hand in four places across two
# files, and two of them subtracted fees from a `result` that was already net.
# The dashboard showed +8.09 SOL beside +4.90 on the same rows, with the 3.19
# of fees sitting in the card between them.

MONEY_TOKEN = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"


def test_the_money_cards_agree_with_each_other(monkeypatch):
    from metic import paper, prices
    from metic.settings import FIELDS, Settings

    values = {f.key: f.default for f in FIELDS}
    values.update({"BANKROLL_SOL": 100.0, "STAKE_PCT": 1.0, "FEE_PCT": 1.0,
                   "TRAIL_PCT": 0.0, "TAKE_PROFIT_PCT": 0.0, "STOP_PCT": 0.0,
                   "BLOWOFF_RATIO": 0.0, "MAX_SAME_TICKER": 0.0})
    s = Settings(values)
    monkeypatch.setattr(prices, "fetch", lambda mints: {
        m: prices.Tick(token=m, price=1.0, at=store.now()) for m in mints})
    monkeypatch.setattr(paper, "depth_of",
                        lambda conn, s, token, price=0.0: (True, "stubbed"))

    conn = store.connect(":memory:")
    try:
        paper.run_entries(conn, s, [{"token": MONEY_TOKEN, "symbol": "Z",
                                     "price": 1.0, "liquidity": 20_000,
                                     "market_cap": 50_000, "age_min": 30,
                                     "is_honeypot": 0}])
        rung = store.row(conn, "SELECT r.*, l.id lid FROM rungs r "
                               "JOIN ladders l ON l.id = r.ladder_id")
        assert rung, "the test needs an entry to close"
        paper.close_rung(conn, s, rung, 1.20, "by hand")

        cards = web.money(conn, s)
        assert cards["fees_all"] > 0, "needs a fee, or this cannot fail"
        assert cards["realized_today"] == pytest.approx(cards["realized_all"])
        assert cards["bankroll"] == pytest.approx(100 + cards["realized_all"])
    finally:
        conn.close()


def test_the_profit_expression_lives_in_one_place():
    """Four copies is how two of them came to disagree. Any new query that
    needs it takes the constant from paper."""
    from metic import paper
    for module in (web, paper):
        source = pathlib.Path(module.__file__).read_text(encoding="utf-8")
        assert "result - stake - fees" not in source
        assert "r.result - r.stake - r.fees" not in source


# --- the wallets panel ---------------------------------------------------

WALLET = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
TOKEN = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"


def test_the_panel_exists_in_the_page():
    for anchor in ('id="wallets"', 'id="shortlist"', 'id="wallet-refusals"',
                   'id="wallet-state"'):
        assert anchor in web.PAGE, anchor


def test_every_wallet_column_is_actually_served():
    """CLAUDE.md's rule for this machine: the extension times out, so the
    check is the served HTML plus the new column names in it."""
    for column in ("Round trips", "Without its best", "Per hour", "Copied"):
        assert column in web.PAGE, column


def test_a_wallets_realised_total_is_shown_beside_it_without_its_best():
    """One entry can carry a compounded figure entirely, and on a per-wallet
    board it is worse than usual: a wallet is followed BECAUSE it looked
    good, and the entry that made it look good is in the same column."""
    from metic import wallets
    conn = store.connect(":memory:")
    try:
        wallets.see(conn, WALLET, "pool")
        wallets.profiled(conn, WALLET, {"roundtrips": 9})
        wallets.follow(conn, WALLET)
        ladder_id = store.insert(conn, "ladders", {
            "token": TOKEN, "day": store.today(), "opened_at": store.now(),
            "opening_stake": 1.0, "next_stake": 1.0,
            "source": "mimetic", "copied_from": WALLET})
        for result in (11.0, 0.9, 0.9):
            store.insert(conn, "rungs", {
                "ladder_id": ladder_id, "idx": 0, "stake": 1.0,
                "opened_at": store.now(), "result": result})

        board = {r["address"]: r for r in web.wallet_scoreboard(conn)}[WALLET]
        assert board["realized"] == pytest.approx(9.8)      # +10, -0.1, -0.1
        assert board["realized_ex_best"] == pytest.approx(-0.2)
        assert board["settled"] == 3
    finally:
        conn.close()


def test_an_open_copy_is_counted_apart_from_a_settled_one():
    """An open position is a survivor, not a result."""
    from metic import wallets
    conn = store.connect(":memory:")
    try:
        wallets.see(conn, WALLET, "pool")
        wallets.follow(conn, WALLET)
        ladder_id = store.insert(conn, "ladders", {
            "token": TOKEN, "day": store.today(), "opened_at": store.now(),
            "opening_stake": 1.0, "next_stake": 1.0,
            "source": "mimetic", "copied_from": WALLET})
        store.insert(conn, "rungs", {"ladder_id": ladder_id, "idx": 0,
                                     "stake": 1.0, "opened_at": store.now()})
        board = web.wallet_scoreboard(conn)[0]
        assert board["still_open"] == 1
        assert board["settled"] == 0
        assert board["realized"] == 0
    finally:
        conn.close()


def test_an_ordinary_entry_never_lands_on_a_wallets_scoreboard():
    conn = store.connect(":memory:")
    try:
        ladder_id = store.insert(conn, "ladders", {
            "token": TOKEN, "day": store.today(), "opened_at": store.now(),
            "opening_stake": 1.0, "next_stake": 1.0})
        store.insert(conn, "rungs", {"ladder_id": ladder_id, "idx": 0,
                                     "stake": 1.0, "opened_at": store.now(),
                                     "result": 2.0})
        assert web.wallet_scoreboard(conn) == []
    finally:
        conn.close()


def test_the_panel_is_built_in_manual_mode_too():
    """A roster that only appears once the switch is flipped is a roster
    nobody can look at before flipping it."""
    conn = store.connect(":memory:")
    try:
        state = web.state(conn)
        assert state["mimetic"]["mode"] == "manual"
        assert "counts" in state["mimetic"]
    finally:
        conn.close()


def test_the_tag_chips_carry_memetics_verdict_not_memesols():
    """paper_hand is a compliment here and diamond_hand is a warning. A
    dashboard showing the other project's verdicts teaches the wrong thing."""
    verdicts = {t["tag"]: t["verdict"]
                for t in web.tags_of("paper_hand,diamond_hand,photon")}
    assert verdicts == {"paper_hand": "good", "diamond_hand": "bad",
                        "photon": "neutral"}


def test_the_page_parses_in_both_languages():
    """`node --check` per language, because a translation pass is a quoting
    mistake waiting to happen and the browser fails silently."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    from metic import i18n
    for lang in ("en", "pt"):
        page = i18n.translate_page(web.PAGE, lang)
        script = re.search(r"<script>(.*?)</script>", page, re.S).group(1)
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(script)
            path = handle.name
        try:
            result = subprocess.run([node, "--check", path],
                                    capture_output=True, text=True)
        finally:
            pathlib.Path(path).unlink(missing_ok=True)
        assert result.returncode == 0, f"{lang}: {result.stderr}"
