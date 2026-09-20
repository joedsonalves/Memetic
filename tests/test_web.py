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
