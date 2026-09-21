"""The logger must not be able to kill the bot.

It did. A memecoin symbol with emoji raised UnicodeEncodeError on a cp1252
console; the cycle's `except Exception` caught it and called `log()` to report
it, which raised the same error again outside any guard and ended the process.
The safety net was the failure.
"""

from __future__ import annotations

import io

from metic import runner


def test_a_symbol_the_console_cannot_encode_does_not_raise(monkeypatch):
    class Cp1252Stdout(io.StringIO):
        def write(self, text):
            text.encode("cp1252")      # what the real console does
            return super().write(text)

    monkeypatch.setattr("sys.stdout", Cp1252Stdout())
    runner.log("entry  \U0001F438COIN at 0.001")      # a frog, on purpose


def test_a_broken_stdout_does_not_raise(monkeypatch):
    class Broken(io.StringIO):
        def write(self, text):
            raise OSError("pipe closed")

    monkeypatch.setattr("sys.stdout", Broken())
    runner.log("anything at all")


def test_the_line_still_reaches_the_file(tmp_path, monkeypatch):
    path = tmp_path / "runner.log"
    monkeypatch.setattr(runner.config, "LOG_PATH", path)
    runner.log("kept \U0001F438")
    assert "kept" in path.read_text(encoding="utf-8")
