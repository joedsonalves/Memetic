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
