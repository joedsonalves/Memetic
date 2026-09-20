"""The live settings: everything that governs a trade, editable while it runs.

Nothing that decides money is a constant in the source. Every threshold is
declared here with its help text, persisted, and takes effect on the next cycle.

**The floors are hypotheses, and the help text says so.** This project exists to
replace them with measured numbers, and a setting that reads like established
fact is one nobody will think to question when the data disagrees with it.

`0` means off, the same convention as everywhere else - and here it has a
second use: a floor set to 0 is how the wide, indiscriminate paper phase gets
its sample.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from . import store


@dataclass(frozen=True)
class Field:
    key: str
    group: str
    kind: str          # int / float / bool / text / choice
    default: Any
    label: str
    help: str
    unit: str = ""
    choices: tuple = ()


FIELDS: tuple[Field, ...] = (
    # --- capital ----------------------------------------------------------
    Field("BANKROLL_SOL", "Capital", "float", 100.0, "Bankroll",
          "The whole account, in SOL. Every stake is measured against it.",
          "SOL"),
    Field("STAKE_PCT", "Capital", "float", 1.0, "Stake",
          "What a token's FIRST entry commits, as a share of the bankroll. "
          "1% of 100 SOL is 1 SOL. Every entry after that stakes what the "
          "previous one returned - that is where the compounding happens.", "%"),
    Field("STAKE_MAX_SOL", "Capital", "float", 0.0, "Stake ceiling",
          "No single entry exceeds this, however far a ladder has compounded. "
          "0 = no ceiling.", "SOL"),
    Field("MAX_OPEN_TOKENS", "Capital", "int", 0, "Max tokens at once",
          "How many ladders may run together. 0 = no limit, which is the "
          "point in the paper phase: a narrow filter produces a small sample, "
          "and a small sample is what this project cannot afford yet."),
    Field("MAX_DAILY_LOSS_SOL", "Capital", "float", 0.0, "Daily loss limit",
          "Stop everything for the day at this much realised loss. Many small "
          "losses is this strategy's failure mode, and no per-trade stop can "
          "see it. 0 = no limit.", "SOL"),

    # --- the ladder -------------------------------------------------------
    Field("MAX_ENTRIES_PER_TOKEN", "Ladder", "int", 15, "Max entries",
          "Every entry counts, losses included. A budget that losses spend. "
          "0 = off."),
    Field("MAX_WINS_PER_TOKEN", "Ladder", "int", 0, "Max wins",
          "Only winning entries count. A target rather than a budget - and it "
          "keeps you in a token roughly twice as long at a 50% hit rate. "
          "0 = off."),
    Field("LADDER_FLOOR_PCT", "Ladder", "float", 25.0, "Ladder floor",
          "Stop a ladder that has compounded down to this share of its "
          "opening stake. Compounding downward forever is how a bankroll dies "
          "without any single trade looking like the problem. 0 = off.", "%"),
    Field("RUG_RETURN_PCT", "Ladder", "float", 50.0, "Rug threshold",
          "An entry returning less than this share of its stake did not lose - "
          "the stop never executed, which means the token could not be sold. "
          "Abandons the token. With a 5% trail an ordinary loss returns ~95%, "
          "so there is a wide gap between the two. 0 = off.", "%"),
    Field("FEE_PCT", "Ladder", "float", 1.0, "Assumed fee per entry",
          "Gas plus slippage, charged against every paper entry. At a 5% "
          "target this is a large share of the result, and a model that "
          "ignores it is a model that always works.", "%"),

    # --- the exit ---------------------------------------------------------
    Field("TRAIL_PCT", "Exit", "float", 5.0, "Trailing stop",
          "One order doing two jobs: the peak starts at entry, so a position "
          "that never rises stops at -5%, and one that peaks at +15% exits at "
          "+9.25% - the 5% comes off the peak, not the entry. Configurable "
          "from day one because whether 5% survives memecoin noise is exactly "
          "what the paper phase has to answer.", "%"),
    Field("MAX_HOLD_MIN", "Exit", "float", 0.0, "Time stop",
          "Close an entry after this many minutes whatever the price. A day "
          "trade that has become a hold is no longer the strategy. 0 = off.",
          "min"),

    # --- the floor --------------------------------------------------------
    Field("MIN_LIQUIDITY_USD", "Floor", "float", 20_000.0, "Min liquidity",
          "HYPOTHESIS, to be replaced by data. Under ~$4k is nearly always a "
          "scam; $20k is a wide margin above that. Thin liquidity means the "
          "exit costs more than the edge - and liquidity is the one thing a "
          "day trader feels last, at the moment the stop finds nobody there.",
          "$"),
    Field("ABANDON_LIQUIDITY_PCT", "Floor", "float", 50.0, "Abandon below",
          "As a share of the entry floor. Deliberately a different number: one "
          "line for both would abandon and re-enter a token hovering at the "
          "boundary, over and over.", "%"),
    Field("MIN_MARKET_CAP_USD", "Floor", "float", 50_000.0, "Min market cap",
          "HYPOTHESIS. Below this the book cannot absorb a ladder.", "$"),
    Field("MIN_AGE_MIN", "Floor", "float", 15.0, "Min age",
          "HYPOTHESIS. A token younger than this has no price history to "
          "trail against, and its first minutes are the sniper's game rather "
          "than a day trader's.", "min"),
    Field("MAX_AGE_HOURS", "Floor", "float", 0.0, "Max age",
          "0 = off. Here for when the data says freshness matters.", "h"),
    Field("MAX_RUG_RATIO", "Floor", "float", 0.5, "Max rug ratio",
          "GMGN's own rug ratio ceiling. 0 = do not check."),
    Field("MAX_TOP10_RATE", "Floor", "float", 0.0, "Max top-10 concentration",
          "0 = off. On these launchpads concentration is the norm, so this is "
          "a flag to weigh rather than an automatic block - which is why it "
          "ships off and gets recorded instead."),
    Field("SKIP_WASH_TRADING", "Floor", "bool", True, "Skip wash trading",
          "GMGN flags tokens whose volume it believes is manufactured. That "
          "volume is the thing a day trader is trying to trade."),

    # --- execution --------------------------------------------------------
    Field("MODE", "Execution", "choice", "manual", "Mode",
          "manual = trade anything that clears the floor. mimetic = copy the "
          "entries of a day trader found on-chain, with my own exits still "
          "running underneath.",
          choices=("manual", "mimetic")),
    Field("LIVE_TRADING", "Execution", "bool", False, "Live trading",
          "Off = paper. Every decision still runs and is recorded; only the "
          "submission is skipped. Also needs METIC_ALLOW_LIVE=1."),
    Field("SCREEN_SEC", "Execution", "int", 60, "Screen interval",
          "How often the trending list is re-read. One call returns up to 100 "
          "tokens fully described, so this is the cheapest thing the bot does.",
          "s"),
    Field("PRICE_SEC", "Execution", "int", 10, "Price interval",
          "How often open entries are re-priced. The trailing stop is only as "
          "good as this number.", "s"),
    Field("TICK_KEEP_DAYS", "Execution", "int", 7, "Keep ticks for",
          "A hundred tokens priced every few seconds is millions of rows a "
          "day. A week is long enough for any moving average here and short "
          "enough that the file stays openable. 0 = keep everything.", "d"),
    Field("STALE_PRICE_SEC", "Execution", "float", 45.0, "Stale after",
          "A price older than this is not trusted for a trailing stop. A price "
          "that stopped moving because the market is quiet and one that "
          "stopped because the feed broke are the same number, and only one of "
          "them should close a position.", "s"),
    Field("SCREEN_LIMIT", "Execution", "int", 100, "Tokens per screen",
          "How many trending tokens to pull per call. 100 is the maximum and "
          "costs the same as 10."),
    Field("SLIPPAGE_PCT", "Execution", "int", 20, "Slippage", "Price "
          "tolerance on a swap, 0-100.", "%"),
    Field("PRIORITY_FEE", "Execution", "float", 0.0, "Priority fee",
          "Extra SOL for inclusion. 0 = let GMGN decide.", "SOL"),
)

BY_KEY = {f.key: f for f in FIELDS}
GROUPS = tuple(dict.fromkeys(f.group for f in FIELDS))


def _cast(field: Field, raw: Any) -> Any:
    if field.kind == "choice":
        value = str(raw).strip().lower()
        return value if value in field.choices else field.default
    try:
        if field.kind == "int":
            return int(float(raw))
        if field.kind == "float":
            return float(raw)
        if field.kind == "bool":
            return str(raw).strip().lower() in ("1", "true", "on", "yes")
        return str(raw)
    except (TypeError, ValueError):
        return field.default


class Settings:
    """A snapshot, read once per cycle so every decision in it sees the same
    numbers. A threshold changed mid-cycle takes effect on the next one."""

    def __init__(self, values: dict[str, Any]) -> None:
        self._values = values

    def __getattr__(self, name: str) -> Any:
        key = name.upper()
        if key in self._values:
            return self._values[key]
        raise AttributeError(name)

    def __getitem__(self, key: str) -> Any:
        return self._values[key.upper()]

    def as_dict(self) -> dict[str, Any]:
        return dict(self._values)


def load(conn: sqlite3.Connection) -> Settings:
    stored = {r["key"]: r["value"]
              for r in store.rows(conn, "SELECT key, value FROM settings")}
    values: dict[str, Any] = {}
    for field in FIELDS:
        values[field.key] = (_cast(field, stored[field.key])
                             if field.key in stored else field.default)
    return Settings(values)


def save(conn: sqlite3.Connection, updates: dict[str, Any]) -> list[str]:
    changed: list[str] = []
    current = load(conn)
    for key, raw in updates.items():
        key = key.upper()
        field = BY_KEY.get(key)
        if field is None:
            continue
        value = _cast(field, raw)
        if value == current[key]:
            continue
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)))
        changed.append(key)
    return changed


def describe() -> list[dict]:
    return [{"key": f.key, "group": f.group, "kind": f.kind,
             "default": f.default, "label": f.label, "help": f.help,
             "unit": f.unit, "choices": list(f.choices)} for f in FIELDS]
