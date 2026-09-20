"""Paths and environment, read once.

Nothing here decides anything about money - that is `settings.py`, editable
while the bot runs. This answers only where things live and what the
environment said.
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def _load_dotenv(path: Path) -> None:
    """Read `.env` without overwriting what is already exported."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(ROOT / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


CHAIN = _env("METIC_CHAIN", "sol") or "sol"
HOST = _env("METIC_HOST", "127.0.0.1") or "127.0.0.1"
PORT = int(_env("METIC_PORT", "8700") or 8700)

DB_PATH = Path(_env("METIC_DB") or DATA / "memetic.db")
LOG_PATH = Path(_env("METIC_LOG") or DATA / "runner.log")

GMGN_CLI = _env("GMGN_CLI") or "gmgn-cli"
RPC_URL = _env("METIC_RPC") or "https://api.mainnet-beta.solana.com"

#: The outer lock. Live trading needs this *and* the LIVE_TRADING setting: one
#: is a deliberate act at the machine, the other is a click, and a stray click
#: must not be enough to start spending.
ALLOW_LIVE = _env("METIC_ALLOW_LIVE", "0") == "1"

DATA.mkdir(parents=True, exist_ok=True)
