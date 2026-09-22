"""The dashboard: one page, one JSON endpoint, no framework and no build step.

It shows two things that are normally kept apart, and keeping them together is
the point of this project.

**The money**, which any trading dashboard shows: open entries, where each
trailing stop currently sits, what a ladder has compounded to.

**The study**, which most do not: what the floors refused and why, how far each
exit filled from where its stop should have fired, and whether a token's own
one-minute noise is wider than the stop meant to protect it. Those three
answer whether this strategy works at all, and none of them is visible from a
P&L.

    python -m metic.web        # http://127.0.0.1:8700
"""

from __future__ import annotations

import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import (config, i18n, paper, presets, prices, replay, screen,
               settings, signals, store, tags, trail, wallets)
from .errors import MeticError

_lock = threading.Lock()


# --- what the page is told ----------------------------------------------

def open_entries(conn: sqlite3.Connection, s: Any) -> list[dict]:
    """Open entries with their trail state worked out.

    The stop price is computed here rather than stored, because it is a pure
    function of the peak and the trail percentage - and a stored copy would be
    one more thing that can disagree with the rule.
    """
    out = []
    for row in paper.open_rungs(conn):
        watcher = trail.Trail(entry=row["entry_price"],
                              pct=float(row["trail_pct"] or 0),
                              peak=row["peak_price"] or row["entry_price"])
        price = row["last_price"] or row["entry_price"]
        value = row["qty"] * price
        tick = prices.latest(conn, row["token"])
        # How much of this position's number rests on a single reading. The
        # honest answer to "is that 125% real?", computed rather than asserted.
        path = replay.signature(prices.history(conn, row["token"],
                                               since=row["opened_at"],
                                               limit=5000))
        out.append({
            **row,
            "path": path["path"],
            "path_blocks": path["blocks"],
            "path_max_jump": path["max_jump"],
            "price_now": price,
            "value": value,
            "pnl": value - row["stake"],
            "pnl_pct": ((price / row["entry_price"] - 1) * 100
                        if row["entry_price"] else 0),
            "stop_price": watcher.stop,
            "from_peak_pct": ((price / watcher.peak - 1) * 100
                              if watcher.peak else 0),
            "would_return": watcher.outcome(),
            "age_sec": store.now() - row["opened_at"],
            # Two different problems that used to wear one label. An old
            # tick means the TOKEN stopped trading - the price is real, just
            # not moving. A feed that stopped answering is our problem, and
            # only that one deserves alarm.
            "quiet_sec": prices.quiet_for(conn, row["token"]),
            "feed_sec": prices.feed_age(conn, row["token"]),
            "stale": prices.is_stale(tick, float(s.stale_price_sec or 0)),
        })
    return out


def ladders(conn: sqlite3.Connection, limit: int = 40) -> list[dict]:
    return store.rows(
        conn,
        "SELECT l.*, "
        "  (SELECT COUNT(*) FROM rungs r WHERE r.ladder_id = l.id) AS entries, "
        "  (SELECT COUNT(*) FROM rungs r WHERE r.ladder_id = l.id "
        "     AND r.result IS NULL) AS open_entries "
        "FROM ladders l WHERE l.day = ? "
        "ORDER BY (l.realized) DESC, l.opened_at DESC LIMIT ?",
        (store.today(), limit))


def money(conn: sqlite3.Connection, s: Any) -> dict:
    closed = store.row(
        conn,
        f"SELECT COUNT(*) n, COALESCE(SUM{paper.PNL_SQL}, 0) pnl, "
        f"       COALESCE(SUM(fees), 0) fees, "
        f"       COALESCE(SUM(result > stake), 0) wins "
        f"FROM rungs WHERE result IS NOT NULL") or {}
    deployed = paper.deployed(conn)
    # The card used to show the raw setting, which never moves - so the
    # dashboard said 100 SOL while the bot was quietly sizing new ladders
    # against 98.5. The number on screen has to be the number being used, or
    # it is worse than no number at all.
    started = float(s.bankroll_sol or 0)
    bankroll = paper.effective_bankroll(conn, s)
    return {
        "bankroll": bankroll,
        "started": started,
        "grown": bankroll - started,
        "compounding": bool(s.compound_bankroll),
        "next_open": bankroll * float(s.stake_pct or 0) / 100,
        "deployed": deployed,
        "free": bankroll - deployed,
        "realized_today": paper.realized_today(conn),
        "realized_all": closed.get("pnl", 0),
        "fees_all": closed.get("fees", 0),
        "closed": closed.get("n", 0),
        "wins": closed.get("wins", 0),
        "win_rate": ((closed.get("wins", 0) / closed["n"] * 100)
                     if closed.get("n") else None),
        "live": bool(s.live_trading) and config.ALLOW_LIVE,
    }


def trail_study(conn: sqlite3.Connection, s: Any) -> dict:
    """Does the trail actually bound the loss it promises?

    The first live cycle closed a 5% trail at -9.15% because the price gapped
    between two polls. This is that question asked of every exit since: how far
    from its own stop did each one fill, and how bad does it get.
    """
    row = store.row(
        conn,
        "SELECT COUNT(*) n, AVG(gap_pct) avg_gap, MIN(gap_pct) worst_gap, "
        "       AVG(CASE WHEN result < stake THEN (result/stake - 1)*100 END) avg_loss, "
        "       MIN((result/stake - 1)*100) worst_loss "
        "FROM rungs WHERE result IS NOT NULL AND reason = 'trailing stop' "
        "  AND stop_price > 0") or {}
    return {
        "samples": row.get("n", 0),
        "trail_pct": float(s.trail_pct or 0),
        "avg_gap_pct": row.get("avg_gap"),
        "worst_gap_pct": row.get("worst_gap"),
        "avg_loss_pct": row.get("avg_loss"),
        "worst_loss_pct": row.get("worst_loss"),
    }


def floor_study(conn: sqlite3.Connection) -> list[dict]:
    """Is the floor worth anything? The question the control group answers.

    Until there were control entries this was unanswerable: the floor had let
    through every trade in the database, so there was nothing to compare it
    against. A filter cannot be judged from the trades it allowed.
    """
    rows = store.rows(
        conn,
        "SELECT l.control, l.control_reason, COUNT(*) n, "
        "  AVG((r.result/r.stake - 1) * 100) avg_pct, "
        f"  SUM{paper.PNL_SQL_R} pnl, "
        "  SUM(r.result > r.stake) wins, "
        "  MIN((r.result/r.stake - 1) * 100) worst "
        "FROM rungs r JOIN ladders l ON l.id = r.ladder_id "
        "WHERE r.result IS NOT NULL AND r.stake > 0 "
        "GROUP BY l.control")
    out = []
    for row in rows:
        out.append({
            "group": "refused by the floor (control)" if row["control"]
                     else "passed the floor",
            "control": bool(row["control"]),
            "entries": row["n"],
            "avg_pct": row["avg_pct"],
            "pnl": row["pnl"],
            "win_rate": (row["wins"] / row["n"] * 100) if row["n"] else None,
            "worst": row["worst"],
        })

    by_reason = store.rows(
        conn,
        "SELECT l.control_reason reason, COUNT(*) n, "
        "  AVG((r.result/r.stake - 1) * 100) avg_pct, "
        "  SUM(r.result > r.stake) wins "
        "FROM rungs r JOIN ladders l ON l.id = r.ladder_id "
        "WHERE r.result IS NOT NULL AND l.control = 1 AND r.stake > 0 "
        "GROUP BY l.control_reason ORDER BY n DESC")
    return [{"groups": out, "by_reason": by_reason}]


def noise_study(conn: sqlite3.Connection, s: Any, limit: int = 12) -> list[dict]:
    """Is each token's ordinary minute wider than the stop guarding it?

    If a token routinely ranges 8% in a minute, a 5% trail is not protecting a
    position - it is closing it on noise, and the record will show a string of
    small losses with no bad decision behind any of them.
    """
    trail_pct = float(s.trail_pct or 0)
    out = []
    for row in store.rows(
            conn,
            "SELECT DISTINCT l.token, l.symbol FROM ladders l "
            "WHERE l.day = ? LIMIT ?", (store.today(), limit)):
        ticks = prices.history(conn, row["token"],
                               since=store.now() - 900, limit=400)
        if len(ticks) < 3:
            continue
        snap = signals.snapshot(row["token"], ticks)
        out.append({
            "token": row["token"], "symbol": row["symbol"],
            "ticks": snap.ticks,
            "volatility_1m": snap.volatility_1m,
            "change_5m": snap.change_5m,
            "slope_5m": snap.slope_5m,
            "crossed_up": snap.crossed_up,
            "swamps_trail": snap.noise_swamps_trail(trail_pct),
        })
    out.sort(key=lambda r: (r["volatility_1m"] or 0), reverse=True)
    return out


def wallet_scoreboard(conn: sqlite3.Connection) -> list[dict]:
    """What each followed wallet's copies actually paid.

    Beside every wallet's realised total sits the same total **without its
    single best entry**. That is a rule in this project, not a flourish: one
    entry can carry a compounded figure entirely, and on a per-wallet board
    the effect is worse than usual, because a wallet is followed *because* it
    looked good and the entry that made it look good is in the same column.

    `settled` and `open` are kept apart for the other reason in that list: a
    rule that has not fired is not being compared, and an open position is a
    survivor rather than a result.
    """
    rows = store.rows(
        conn,
        "SELECT l.copied_from AS address, "
        "       COUNT(*) AS entries, "
        f"      COALESCE(SUM(CASE WHEN r.result IS NOT NULL THEN {paper.PNL_SQL_R} END), 0) AS realized, "
        "       COALESCE(MAX(CASE WHEN r.result IS NOT NULL "
        f"                  THEN {paper.PNL_SQL_R} END), 0) AS best, "
        "       COALESCE(SUM(r.result IS NULL), 0) AS still_open, "
        "       COALESCE(SUM(r.result IS NOT NULL), 0) AS settled, "
        f"      COALESCE(SUM(CASE WHEN r.result IS NOT NULL AND {paper.PNL_SQL_R} > 0 "
        "                  THEN 1 END), 0) AS wins "
        "FROM rungs r JOIN ladders l ON l.id = r.ladder_id "
        "WHERE l.copied_from != '' GROUP BY l.copied_from")
    for row in rows:
        row["realized_ex_best"] = round(row["realized"] - row["best"], 9)
        row["win_rate"] = (row["wins"] / row["settled"]) if row["settled"] else None
    return rows


def mimetic(conn: sqlite3.Connection, s: Any) -> dict:
    """Everything the wallets panel shows.

    Built whatever the mode is. A roster that only appears once the switch is
    flipped is a roster nobody can look at before flipping it, and the
    candidate pile fills up in manual mode too - collecting is free and
    happens inside the entry check.
    """
    scored = {r["address"]: r for r in wallet_scoreboard(conn)}
    roster = []
    for target in wallets.following(conn):
        roster.append({**target, **scored.get(target["address"], {}),
                       "tags": tags_of(target["tags"])})
    # Best first here, unlike the polling order, because this is a list to
    # read rather than a queue to work through.
    roster.sort(key=lambda t: t.get("realized", 0), reverse=True)

    return {
        "mode": str(s.mode),
        "counts": wallets.counts(conn),
        "following": roster,
        "shortlist": [{**t, "tags": tags_of(t["tags"])} for t in
                      wallets.shortlist(conn, limit=20,
                                        rank_by=str(s.mimic_rank_by or "edge"))
                      if t["state"] == "profiled"],
        "rejected": wallets.rejected(conn, limit=20),
        "lag": wallets.lag(conn, since=store.now() - 86400),
        "queue": len(wallets.unhandled(conn, side="buy", limit=200)),
        "rank_by": str(s.mimic_rank_by or "edge"),
    }


def tags_of(raw: str) -> list[dict]:
    """A wallet's tags with this project's verdict on each, for the tooltip.

    Memetic's table, not MemeSol's: `paper_hand` is a compliment here and
    `diamond_hand` is a warning, and a dashboard showing the other project's
    verdicts would be quietly teaching the wrong thing.
    """
    return [tags.describe(t) for t in tags.split(raw)][:6]

def state(conn: sqlite3.Connection, lang: str = "en") -> dict:
    s = settings.load(conn)
    lang = i18n.normalise(lang)
    return {
        "money": money(conn, s),
        "entries": open_entries(conn, s),
        "ladders": ladders(conn),
        "refusals": screen.refusal_counts(conn, store.now() - 86400),
        "trail_study": trail_study(conn, s),
        "floor_study": floor_study(conn)[0],
        "rules": replay.score(conn),
        "rule_rows": replay.per_entry(conn)[:14],
        "noise": noise_study(conn, s),
        "mimetic": mimetic(conn, s),
        "recent_exits": store.rows(
            conn,
            "SELECT r.*, l.symbol, l.token FROM rungs r "
            "JOIN ladders l ON l.id = r.ladder_id "
            "WHERE r.result IS NOT NULL ORDER BY r.closed_at DESC LIMIT 20"),
        "counts": {
            "observations": (store.row(conn, "SELECT COUNT(*) n FROM observations") or {}).get("n", 0),
            "ticks": (store.row(conn, "SELECT COUNT(*) n FROM ticks") or {}).get("n", 0),
            "tokens": (store.row(conn, "SELECT COUNT(*) n FROM tokens") or {}).get("n", 0),
            "abandoned": (store.row(conn, "SELECT COUNT(*) n FROM tokens WHERE abandoned != ''") or {}).get("n", 0),
        },
        "settings": s.as_dict(),
        "lang": lang,
        "presets": i18n.translate_presets(presets.describe(), lang),
        "preset_kinds": presets.kinds(),
        "fields": i18n.translate_fields(settings.describe(), lang),
        "groups": i18n.translate_groups(settings.GROUPS, lang),
        "heartbeat": store.row(conn, "SELECT * FROM heartbeat WHERE id = 1") or {},
        "now": store.now(),
    }


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Memetic</title>
<style>
  :root { color-scheme: light;
    --bg:#f5f6f8; --card:#fff; --line:#e4e7ec; --text:#141922; --dim:#6b7583;
    --up:#0f7a45; --down:#c0392b; --warn:#b26a00; --accent:#0d7ea8;
    --accent-soft:#e6f4fa;
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
  html[data-theme="dark"] { color-scheme: dark;
    --bg:#0d1117; --card:#151b23; --line:#262d38; --text:#e6edf3; --dim:#8b949e;
    --up:#3fb950; --down:#f85149; --warn:#d29922; --accent:#39c0e8;
    --accent-soft:#12242c; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text); font:13px/1.5 var(--mono); }
  .wrap { max-width:1280px; margin:0 auto; padding:20px 16px 72px; }
  header { display:flex; align-items:center; gap:12px; flex-wrap:wrap; margin-bottom:14px; }
  h1 { font-size:18px; margin:0; letter-spacing:.06em; }
  h1 span { color:var(--accent); }
  h2 { font-size:12px; margin:24px 0 9px; letter-spacing:.1em; text-transform:uppercase;
       color:var(--dim); font-weight:600; }
  .grow { flex:1; }
  button { font:inherit; cursor:pointer; border:1px solid var(--line); background:var(--card);
           color:var(--text); border-radius:7px; padding:5px 10px; }
  button:hover { border-color:var(--accent); }
  button.ghost { color:var(--dim); padding:4px 7px; font-size:11px; }
  .pill { border-radius:999px; padding:3px 10px; font-size:11px; border:1px solid var(--line); }
  .pill.paper { background:var(--accent-soft); color:var(--accent); border-color:transparent; }
  .pill.live { background:var(--down); color:#fff; border-color:var(--down); }
  /* A wallet's GMGN tags, coloured by THIS project's reading of them -
     paper_hand is a compliment here and diamond_hand is a warning, which is
     the opposite of what MemeSol's table says. */
  .chip { display:inline-block; border-radius:5px; padding:1px 5px; font-size:10px;
          border:1px solid var(--line); color:var(--dim); margin-left:3px;
          cursor:help; vertical-align:middle; }
  .chip.good { color:var(--up); border-color:var(--up); }
  .chip.bad { color:var(--down); border-color:var(--down); }
  a.mono { color:var(--accent); text-decoration:none; }
  a.mono:hover { text-decoration:underline; }
  .cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:10px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:11px; padding:12px 14px; }
  .card .k { color:var(--dim); font-size:11px; letter-spacing:.06em; text-transform:uppercase; }
  .card .v { font-size:18px; margin-top:4px; font-variant-numeric:tabular-nums; }
  table { width:100%; border-collapse:collapse; background:var(--card);
          border:1px solid var(--line); border-radius:11px; overflow:hidden; }
  th, td { text-align:right; padding:7px 10px; border-bottom:1px solid var(--line);
           font-variant-numeric:tabular-nums; white-space:nowrap; }
  th:first-child, td:first-child { text-align:left; }
  th { color:var(--dim); font-weight:600; font-size:11px; letter-spacing:.06em;
       text-transform:uppercase; }
  tr:last-child td { border-bottom:none; }
  tbody tr:hover { background:var(--accent-soft); }
  .up { color:var(--up); } .down { color:var(--down); } .dim { color:var(--dim); }
  .warn { color:var(--warn); }
  .scroll { overflow-x:auto; }
  .empty { color:var(--dim); padding:14px; background:var(--card);
           border:1px dashed var(--line); border-radius:11px; }
  .note { background:var(--card); border:1px solid var(--line); border-left:4px solid var(--accent);
          border-radius:9px; padding:11px 14px; margin-bottom:12px; line-height:1.6; }
  .note.bad { border-left-color:var(--down); }
  .note b { color:var(--accent); }
  .note.bad b { color:var(--down); }
  .bar { height:5px; border-radius:3px; background:var(--line); overflow:hidden; margin-top:6px; }
  .bar > i { display:block; height:100%; background:var(--accent); }
  .info { display:inline-flex; width:15px; height:15px; border-radius:50%;
          border:1px solid var(--line); color:var(--dim); font-size:10px;
          font-style:italic; align-items:center; justify-content:center;
          cursor:help; margin-left:5px; flex:none; position:relative;
          vertical-align:middle; }
  .info:hover { border-color:var(--accent); color:var(--accent); }
  /* The bubble, not the browser's own tooltip - readable, themed, and wide
     enough for a sentence that explains rather than labels. It is only used
     outside tables: inside one, a scroll container clips it. */
  .info .tip { display:none; position:absolute; bottom:135%; left:-8px;
               width:300px; max-width:70vw; background:var(--card);
               border:1px solid var(--accent); border-radius:9px;
               padding:9px 11px; font-size:11px; font-style:normal;
               line-height:1.55; color:var(--text); text-align:left; z-index:60;
               box-shadow:0 10px 28px rgba(0,0,0,.22); white-space:normal; }
  .info:hover .tip { display:block; }
  a.btn { display:inline-block; text-decoration:none; border:1px solid var(--line);
          border-radius:7px; padding:4px 8px; font-size:11px; color:var(--dim); }
  a.btn:hover { border-color:var(--accent); color:var(--accent); }
  form.settings { display:grid; grid-template-columns:repeat(auto-fit,minmax(230px,1fr)); gap:12px; }
  .field { background:var(--card); border:1px solid var(--line); border-radius:9px; padding:10px 12px; }
  .field label { display:flex; align-items:center; font-size:11px; color:var(--dim);
                 text-transform:uppercase; letter-spacing:.06em; margin-bottom:5px; }
  .field input, .field select { width:100%; font:inherit; padding:5px 7px; border-radius:6px;
      border:1px solid var(--line); background:var(--bg); color:var(--text); }
  .row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
  #toast { position:fixed; right:16px; bottom:16px; background:var(--card);
           border:1px solid var(--accent); border-radius:9px; padding:9px 13px;
           opacity:0; transition:opacity .2s; max-width:340px; }
  #toast.on { opacity:1; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>Meme<span>tic</span></h1>
    <span id="mode" class="pill paper">paper</span>
    <span id="beat" class="dim"></span>
    <span class="grow"></span>
    <button class="ghost" onclick="toggleLang()">português</button>
    <button class="ghost" onclick="toggleTheme()">theme</button>
    <button class="ghost" onclick="load()">refresh</button>
  </header>

  <div id="study"></div>
  <div class="cards" id="money"></div>

  <h2>Open entries</h2>
  <div id="entries"></div>

  <h2>Ladders today</h2>
  <div id="ladders"></div>

  <h2>Does the trail hold? <span class="dim" id="trail-n"></span></h2>
  <div id="trail"></div>

  <h2>Exit rules, replayed over the same prices <span class="dim" id="rules-n"></span></h2>
  <div id="rules"></div>

  <h2>Is the floor worth anything?</h2>
  <div id="floor"></div>

  <h2>Noise against the stop</h2>
  <div id="noise"></div>

  <h2>What the floor refused <span class="dim">(24h)</span></h2>
  <div id="refusals"></div>

  <h2>Recent exits</h2>
  <div id="exits"></div>

  <h2>Wallets I am following</h2>
  <div id="wallet-state"></div>
  <div id="wallets"></div>

  <h2>Profiled and waiting <span class="dim" id="shortlist-rank"></span></h2>
  <div id="shortlist"></div>

  <h2>What the day-trade profile refused</h2>
  <div id="wallet-refusals"></div>

  <h2>Strategy presets</h2>
  <div id="presets"></div>

  <h2>Settings</h2>
  <div id="settings"></div>
</div>
<div id="toast"></div>

<script>
const $ = (id) => document.getElementById(id);
let S = null;
const T = { saved: "Saved:",
            presetAsk: "Apply this preset? It overwrites the floor and exit settings. Bankroll, stake, safety floors and the control group are never touched.",
            presetDone: " settings changed",
            presetSame: "Already set to that",
            kind: { floor: "Screener and exits", chart: "Chart analysis" } };

const sol = (v, d = 4) => (Number(v) || 0).toFixed(d) + " SOL";
const pct = (v, d = 2) => v === null || v === undefined ? "-"
  : (Number(v) >= 0 ? "+" : "") + Number(v).toFixed(d) + "%";
const sign = (v) => Number(v) > 0 ? "up" : Number(v) < 0 ? "down" : "dim";
const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g,
  c => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }[c]));
const short = (a) => a ? a.slice(0,4) + "…" + a.slice(-4) : "-";
const px = (v) => v ? Number(v).toPrecision(5) : "-";
const ago = (t) => { if (!t) return "-"; const s = Math.max(0, S.now - t);
  return s < 60 ? s + "s" : s < 3600 ? Math.floor(s/60) + "m" : Math.floor(s/3600) + "h"; };
// Outside a table: the styled bubble. Inside one: the browser's own tooltip,
// because a scroll container clips anything absolutely positioned within it.
const info = (t) => '<span class="info">i<span class="tip">' + esc(t) + '</span></span>';
const hint = (t) => '<span class="info" title="' + esc(t) + '">i</span>';

function toast(m) { const e = $("toast"); e.textContent = m; e.classList.add("on");
  clearTimeout(e._t); e._t = setTimeout(() => e.classList.remove("on"), 3000); }

function toggleTheme() {
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  document.documentElement.setAttribute("data-theme", dark ? "light" : "dark");
  try { localStorage.setItem("metic-theme", dark ? "light" : "dark"); } catch (e) {}
}
// The language is a display choice, not a money setting, so it lives in the
// browser rather than in the settings table: two people can read the same bot
// in two languages, and nothing about a trade changes.
function toggleLang() {
  const next = document.documentElement.lang === "pt" ? "en" : "pt";
  try { localStorage.setItem("metic-lang", next); } catch (e) {}
  location.search = next === "en" ? "" : "?lang=" + next;
}
try {
  const want = localStorage.getItem("metic-lang");
  const have = document.documentElement.lang;
  if (want && want !== have) location.search = want === "en" ? "" : "?lang=" + want;
} catch (e) {}

try {
  const saved = localStorage.getItem("metic-theme");
  if (saved) document.documentElement.setAttribute("data-theme", saved);
  else if (matchMedia("(prefers-color-scheme: dark)").matches)
    document.documentElement.setAttribute("data-theme", "dark");
} catch (e) {}

async function post(path, body) {
  const r = await fetch(path, { method: "POST",
    headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.error) throw new Error(d.error || ("HTTP " + r.status));
  return d;
}

function renderMoney() {
  const m = S.money, b = S.heartbeat || {};
  $("mode").className = "pill " + (m.live ? "live" : "paper");
  $("mode").textContent = m.live ? "LIVE" : "paper";
  $("beat").innerHTML = b.last_cycle
    ? "cycle " + ago(b.last_cycle) + " ago · " + (b.cycles || 0) + " total"
      + (b.last_error ? ' <span class="down">· ' + esc(b.last_error.slice(0,80)) + "</span>" : "")
    : '<span class="warn">the runner has not completed a cycle yet</span>';

  const used = m.bankroll ? Math.min(100, m.deployed / m.bankroll * 100) : 0;
  $("money").innerHTML = [
    ["Bankroll", sol(m.bankroll, 3)
      + (m.compounding
          ? '<div class="k ' + sign(m.grown) + '" style="text-transform:none">'
            + (m.grown >= 0 ? "+" : "") + m.grown.toFixed(3) + " on "
            + m.started.toFixed(0) + "</div>"
          : '<div class="k dim" style="text-transform:none">flat</div>'), ""],
    ["Next new ladder", sol(m.next_open, 4), ""],
    ["Deployed", sol(m.deployed, 3),
     '<div class="bar"><i style="width:' + used + '%"></i></div>'],
    ["Free", sol(m.free, 3), ""],
    ["Realised today", '<span class="' + sign(m.realized_today) + '">' + sol(m.realized_today) + "</span>", ""],
    ["Realised all", '<span class="' + sign(m.realized_all) + '">' + sol(m.realized_all) + "</span>", ""],
    ["Fees paid", sol(m.fees_all), ""],
    ["Closed", m.closed + (m.win_rate !== null ? ' <span class="dim">' + m.win_rate.toFixed(0) + "% won</span>" : ""), ""],
    ["Observations", (S.counts.observations || 0).toLocaleString(), ""],
    ["Ticks", (S.counts.ticks || 0).toLocaleString(), ""],
    ["Abandoned", S.counts.abandoned + " of " + S.counts.tokens, ""],
  ].map(([k, v, x]) => '<div class="card"><div class="k">' + k + '</div><div class="v">'
    + v + "</div>" + x + "</div>").join("");
}

function renderStudy() {
  const t = S.trail_study;
  if (!t.samples) { $("study").innerHTML = ""; return; }
  const bad = t.avg_loss_pct !== null && Math.abs(t.avg_loss_pct) > t.trail_pct * 1.3;
  $("study").innerHTML = '<div class="note' + (bad ? " bad" : "") + '">'
    + "<b>" + (bad ? "The trail is not holding" : "The trail is holding") + "</b> — "
    + "over " + t.samples + " stopped entries on a " + t.trail_pct + "% trail, the average "
    + "loss came out at <b>" + pct(t.avg_loss_pct) + "</b> and the worst at <b>"
    + pct(t.worst_loss_pct) + "</b>. Each exit filled on average " + pct(t.avg_gap_pct)
    + " away from where its own stop sat"
    + (bad ? ". A trail bounds a loss only as tightly as the feed refreshes — "
           + "either price more often, or widen the trail so the gap is a smaller "
           + "share of it." : ".")
    + "</div>";
}

// The answer to "is that percentage real?", computed from the path rather than
// asserted. A real climb and a bad quote do not look alike.
function pathBadge(r) {
  const n = r.path_blocks || 0, jump = r.path_max_jump || 0;
  const tail = n + " blocks, largest single move " + jump.toFixed(2) + "x.";
  if (r.path === "gradual")
    return '<span class="up" title="Every move was confirmed by the next block. '
      + tail + '">gradual</span>';
  if (r.path === "jumped")
    return '<span class="warn" title="One reading carries much of this result and nothing '
      + 'has contradicted it yet. ' + tail + '">jumped ' + jump.toFixed(1) + 'x</span>';
  if (r.path === "spiked")
    return '<span class="down" title="An excursion in this path fully retraced within '
      + 'seconds - a quote nobody could have traded at. ' + tail + '">spiked</span>';
  return '<span class="dim" title="Too few blocks recorded yet to say anything.">–</span>';
}

// "stale price" used to mean both of these, which are opposite problems.
// The feed answering instantly with the same block is a dead TOKEN; the feed
// not answering at all is a dead FEED. One position sat 2h53m on one block
// while the feed was perfectly healthy.
function healthBadge(r) {
  const feed = r.feed_sec, quiet = r.quiet_sec;
  if (feed > 120)
    return ' <span class="down" title="The price feed has not answered for this '
      + 'token in ' + mins(feed) + '. This one is ours, not the token.">feed down</span>';
  if (r.stale)
    return ' <span class="warn" title="Nobody has traded this token for '
      + mins(quiet) + '. The feed is answering instantly - there is simply nothing '
      + 'new to report. The price shown is the last one anyone really paid, and a '
      + 'trailing stop cannot fire without a new one.">not traded ' + mins(quiet)
      + "</span>";
  return "";
}

function mins(sec) {
  if (sec < 0) return "ever";
  if (sec < 90) return sec + "s";
  if (sec < 5400) return Math.round(sec / 60) + "m";
  return (sec / 3600).toFixed(1) + "h";
}

function renderEntries() {
  const rows = S.entries || [];
  if (!rows.length) { $("entries").innerHTML =
    '<div class="empty">Nothing open. The runner enters when a token clears the floor.</div>'; return; }
  $("entries").innerHTML = '<div class="scroll"><table><thead><tr>'
    + ["Token", "Entry", "Now", "Peak", "Stop sits at", "From peak", "P&L", "Path", "Staked", "Age", ""]
        .map((h, i) => "<th>" + h
          + (h === "Stop sits at" ? hint("Where the trailing stop currently sits, and what "
              + "the position would return if it filled exactly there. The peak starts at "
              + "entry, so this is the stop-loss too.") : "")
          + (h === "Path" ? hint("How this position's number was built, so you never have "
              + "to take a big percentage on faith. GRADUAL: every move was small enough "
              + "that the next block agreed - BMW climbed 2.4x across 541 blocks with a "
              + "largest single move of 1.02x. JUMPED: one reading carries much of the "
              + "result and nothing has contradicted it yet. SPIKED: the path contains an "
              + "excursion that fully retraced within seconds, which is what a quote nobody "
              + "could trade at looks like - SCAM printed 15.8x for nine seconds.") : "")
          + "</th>").join("")
    + "</tr></thead><tbody>" + rows.map(r => "<tr>"
      + "<td><b>" + esc(r.symbol || short(r.token)) + "</b> <span class=\"dim\">#" + r.idx + "</span>"
        + healthBadge(r) + "</td>"
      + "<td>" + px(r.entry_price) + "</td>"
      + "<td>" + px(r.price_now) + "</td>"
      + "<td class=\"dim\">" + px(r.peak_price) + "</td>"
      + "<td>" + px(r.stop_price) + ' <span class="dim">'
        + pct((r.would_return - 1) * 100, 1) + "</span></td>"
      + '<td class="' + sign(r.from_peak_pct) + '">' + pct(r.from_peak_pct, 1) + "</td>"
      + '<td class="' + sign(r.pnl_pct) + '">' + pct(r.pnl_pct) + "</td>"
      + "<td>" + pathBadge(r) + "</td>"
      + "<td>" + sol(r.stake, 3) + "</td>"
      + '<td class="dim">' + ago(r.opened_at) + "</td>"
      + '<td class="row" style="justify-content:flex-end">'
        + '<a class="btn" href="https://gmgn.ai/sol/token/' + esc(r.token)
          + '" target="_blank" rel="noopener noreferrer" title="Open this token\'s chart on GMGN">chart \u2197</a>'
        + '<button class="ghost" onclick="closeEntry(' + r.id + ')">'
          + (S.money.live ? "sell" : "close") + '</button>'
        + '</td>'
      + "</tr>").join("") + "</tbody></table></div>";
}

function renderLadders() {
  const rows = S.ladders || [];
  if (!rows.length) { $("ladders").innerHTML = '<div class="empty">No ladders today.</div>'; return; }
  $("ladders").innerHTML = '<div class="scroll"><table><thead><tr>'
    + [["Token", ""], ["Opening", "What this token's FIRST entry staked - a "
        + "percentage of the bankroll at the time it opened."],
       ["Next stake", "What the NEXT entry in this token will stake: whatever the "
        + "last one returned. This is the compounding, and it is per token."],
       ["Entries", "How many entries this ladder has taken today, and how many are "
        + "still in the market."],
       ["W / L", "Wins and losses among the entries that have closed."],
       ["Realised", "Profit taken in this token today, after fees."],
       ["Fees", ""],
       ["State", "holding = an entry is open in the market. waiting = the ladder is "
        + "free and will take its next entry the moment this token clears the floor "
        + "again, which is checked once every screen interval. stopped or abandoned "
        + "= it is finished, for the reason shown."]]
        .map(([h, tip]) => "<th>" + h + (tip ? hint(tip) : "") + "</th>").join("")
    + "</tr></thead><tbody>" + rows.map(l => "<tr>"
      + "<td><b>" + esc(l.symbol || short(l.token)) + "</b></td>"
      + "<td>" + sol(l.opening_stake, 3) + "</td>"
      + '<td class="' + (l.next_stake > l.opening_stake ? "up" : l.next_stake < l.opening_stake ? "down" : "") + '">'
        + sol(l.next_stake, 3) + "</td>"
      + '<td class="dim">' + l.entries + (l.open_entries ? " (" + l.open_entries + " open)" : "") + "</td>"
      + "<td>" + l.wins + " / " + l.losses + "</td>"
      + '<td class="' + sign(l.realized) + '">' + sol(l.realized) + "</td>"
      + '<td class="dim">' + sol(l.fees_paid) + "</td>"
      + "<td>" + (l.abandoned ? '<span class="down">' + esc(l.abandoned.slice(0,44)) + "</span>"
                : l.stopped ? '<span class="warn">' + esc(l.stopped.slice(0,44)) + "</span>"
                : l.open_entries ? '<span class="up">holding</span>'
                : '<span class="dim">waiting for the next entry</span>') + "</td>"
      + "</tr>").join("") + "</tbody></table></div>";
}

function renderTrail() {
  const t = S.trail_study;
  $("trail-n").textContent = t.samples ? "· " + t.samples + " stopped entries" : "";
  if (!t.samples) { $("trail").innerHTML =
    '<div class="empty">No entry has stopped out yet. This is the first question the '
    + 'paper phase has to answer: does a ' + t.trail_pct + '% trail actually bound the loss?</div>'; return; }
  $("trail").innerHTML = '<div class="scroll"><table><thead><tr>'
    + ["Measure", "Value", "What it means"].map(h => "<th>" + h + "</th>").join("")
    + "</tr></thead><tbody>"
    + [["Trail setting", pct(-t.trail_pct), "what the stop promises"],
       ["Average loss", pct(t.avg_loss_pct), "what a stopped entry actually returned"],
       ["Worst loss", pct(t.worst_loss_pct), "the tail, which is what compounds against you"],
       ["Average fill gap", pct(t.avg_gap_pct), "how far past its own stop each exit filled"],
       ["Worst fill gap", pct(t.worst_gap_pct), "the price gapping between two polls"]]
      .map(([k, v, why]) => "<tr><td>" + k + '</td><td class="' + sign(-Math.abs(Number(v.replace(/[+%]/g,"")) || 0)) + '">'
        + v + '</td><td class="dim">' + why + "</td></tr>").join("")
    + "</tbody></table></div>";
}

function renderRules() {
  const rows = S.rules || [];
  $("rules-n").textContent = rows.length ? "· " + rows[0].entries + " entries" : "";
  if (!rows.length) { $("rules").innerHTML =
    '<div class="empty">Not enough recorded price history yet. Every tick is kept, so '
    + 'each exit rule can be scored against the same real paths without trading anything.</div>';
    return; }
  const cols = rows.map(r => r.rule);
  const per = S.rule_rows || [];
  $("rules").innerHTML = '<div class="scroll"><table><thead><tr>'
    + [["Rule", ""], ["Per entry", "Stake the same amount on every entry and "
        + "average the results - which is what the bot does: about a SOL per "
        + "entry, twenty live at once. This column used to multiply all the "
        + "entries together, as if the whole bankroll went into one trade and "
        + "then into the next. That is what printed 2,637x beside a +0.68% "
        + "median."],
       ["Without its best", "The same figure with the single entry that "
        + "contributed most removed. If the two columns are far apart, the rule "
        + "was not measured on hundreds of entries - it was measured on one."],
       ["Settled", "The average over the entries this rule actually CLOSED, "
        + "and the count it closed them from. Read it with care in both "
        + "directions: a rule that has closed almost nothing is not being "
        + "compared at all, and a wide trail only closes the collapses - its "
        + "winners are still open, so its settled average is selected against "
        + "it. Neither column is the answer on its own."],
       ["Median", ""], ["Best", ""], ["Worst", ""],
       ["Win rate", "Counted over every entry, marking the unresolved ones to "
        + "the last price seen."],
       ["Fired", "How many entries this rule actually closed. The rest are "
        + "still open and scored where they stand, so a rule that rarely fires "
        + "is largely reporting unrealised paper."]]
        .map(([h, tip]) => "<th>" + h + (tip ? hint(tip) : "") + "</th>").join("")
    + "</tr></thead><tbody>" + rows.map(r => "<tr>"
      + "<td>" + esc(r.rule) + "</td>"
      + '<td class="' + sign(r.per_entry_pct) + '"><b>'
        + pct(r.per_entry_pct) + "</b></td>"
      + '<td class="' + sign(r.without_top) + '">' + pct(r.without_top)
        + ' <span class="dim">' + esc(r.top_symbol) + "</span></td>"
      + '<td class="' + (r.settled < 20 ? "dim" : sign(r.settled_pct)) + '">'
        + pct(r.settled_pct) + ' <span class="dim">' + r.settled + "/" + r.entries
        + (r.settled < 20 ? " too few" : "") + "</span></td>"
      + '<td class="' + sign(r.median_pct) + '">' + pct(r.median_pct) + "</td>"
      + '<td class="up">' + pct(r.best_pct) + "</td>"
      + '<td class="down">' + pct(r.worst_pct) + "</td>"
      + '<td class="dim">' + r.win_rate.toFixed(0) + "%</td>"
      + '<td class="dim">' + r.resolved + " / " + r.entries + "</td>"
      + "</tr>").join("") + "</tbody></table></div>"
    + (per.length
       ? '<div class="k dim" style="margin:12px 0 8px">Entry by entry, where a total hides the story'
         + info("One entry can decide the whole comparison. Read this before believing "
                + "the totals above - a single rug or a single runner moves an "
                + "average further than every other row put together.") + "</div>"
         + '<div class="scroll"><table><thead><tr><th>Token</th>'
         + cols.map(c => "<th>" + esc(c) + "</th>").join("") + "</tr></thead><tbody>"
         + per.map(e => "<tr><td><b>" + esc(e.symbol || short(e.token)) + "</b></td>"
             + cols.map(c => '<td class="' + sign(e.results[c]) + '">'
                 + pct(e.results[c]) + "</td>").join("") + "</tr>").join("")
         + "</tbody></table></div>"
       : "");
}

function renderFloor() {
  const f = S.floor_study || {}, groups = f.groups || [];
  const tip = "A filter cannot be judged from the trades it allowed. So a share "
    + "of the tokens the floor REFUSES gets traded anyway, tagged as a control - "
    + "safety refusals excluded, since buying a known honeypot for science is "
    + "not science. If the control group does as well as the floor group, the "
    + "floor is costing opportunities and buying nothing.";
  if (groups.length < 2) {
    $("floor").innerHTML = '<div class="empty">Waiting for control entries'
      + info(tip) + '. Set <b>Control group</b> above 0 in the Floor settings and '
      + 'the comparison fills in as they close.</div>';
    return;
  }
  $("floor").innerHTML = '<div class="scroll"><table><thead><tr>'
    + ["Group", "Entries", "Average", "Win rate", "Worst", "Total"]
        .map(h => "<th>" + h + "</th>").join("")
    + "</tr></thead><tbody>" + groups.map(g => "<tr>"
      + "<td>" + esc(g.group) + (g.control ? "" : info(tip)) + "</td>"
      + '<td class="dim">' + g.entries + "</td>"
      + '<td class="' + sign(g.avg_pct) + '">' + pct(g.avg_pct) + "</td>"
      + '<td class="dim">' + (g.win_rate === null ? "-" : g.win_rate.toFixed(0) + "%") + "</td>"
      + '<td class="down">' + pct(g.worst) + "</td>"
      + '<td class="' + sign(g.pnl) + '">' + sol(g.pnl) + "</td>"
      + "</tr>").join("") + "</tbody></table></div>"
    + ((f.by_reason || []).length
       ? '<div class="k dim" style="margin:12px 0 8px">Control entries by the reason '
         + 'they were refused' + info("Which specific floor was wrong. A refusal "
             + "reason whose control trades do well is a floor set too tight.")
         + "</div><div class=\"scroll\"><table><thead><tr>"
         + ["Refused for", "Entries", "Average", "Wins"].map(h => "<th>" + h + "</th>").join("")
         + "</tr></thead><tbody>" + f.by_reason.map(r => "<tr>"
             + '<td class="warn">' + esc(r.reason) + "</td>"
             + '<td class="dim">' + r.n + "</td>"
             + '<td class="' + sign(r.avg_pct) + '">' + pct(r.avg_pct) + "</td>"
             + '<td class="dim">' + r.wins + "</td></tr>").join("")
         + "</tbody></table></div>"
       : "");
}

function renderNoise() {
  const rows = S.noise || [];
  if (!rows.length) { $("noise").innerHTML =
    '<div class="empty">Not enough ticks yet. A token needs a few minutes of price history '
    + 'before its noise can be measured against the stop.</div>'; return; }
  $("noise").innerHTML = '<div class="scroll"><table><thead><tr>'
    + ["Token", "1m range" , "5m move", "Trend", "Ticks", "Verdict"]
        .map(h => "<th>" + h + "</th>").join("")
    + "</tr></thead><tbody>" + rows.map(r => "<tr>"
      + "<td><b>" + esc(r.symbol || short(r.token)) + "</b></td>"
      + '<td class="' + (r.swamps_trail ? "down" : "") + '">'
        + (r.volatility_1m === null ? "-" : r.volatility_1m.toFixed(2) + "%") + "</td>"
      + '<td class="' + sign(r.change_5m) + '">' + pct(r.change_5m, 1) + "</td>"
      + '<td class="' + sign(r.slope_5m) + '">'
        + (r.slope_5m === null ? "-" : pct(r.slope_5m, 2) + "/min") + "</td>"
      + '<td class="dim">' + r.ticks + "</td>"
      + "<td>" + (r.swamps_trail === null ? '<span class="dim">unknown</span>'
          : r.swamps_trail ? '<span class="down">noise wider than the stop</span>'
          : '<span class="up">stop is outside the noise</span>') + "</td>"
      + "</tr>").join("") + "</tbody></table></div>";
}

function renderRefusals() {
  const rows = S.refusals || [];
  if (!rows.length) { $("refusals").innerHTML =
    '<div class="empty">Nothing refused yet.</div>'; return; }
  $("refusals").innerHTML = '<div class="scroll"><table><thead><tr>'
    + ["Reason", "Count", "Avg liquidity", "Avg market cap", "Example"]
        .map(h => "<th>" + h + "</th>").join("")
    + "</tr></thead><tbody>" + rows.map(r => "<tr>"
      + '<td class="warn">' + esc(r.reason) + "</td>"
      + "<td>" + r.n + "</td>"
      + '<td class="dim">' + (r.avg_liquidity ? "$" + Number(r.avg_liquidity).toLocaleString() : "-") + "</td>"
      + '<td class="dim">' + (r.avg_market_cap ? "$" + Number(r.avg_market_cap).toLocaleString() : "-") + "</td>"
      + '<td class="dim">' + esc((r.example || "").slice(0,52)) + "</td>"
      + "</tr>").join("") + "</tbody></table></div>";
}

function renderExits() {
  const rows = S.recent_exits || [];
  if (!rows.length) { $("exits").innerHTML = '<div class="empty">Nothing closed yet.</div>'; return; }
  $("exits").innerHTML = '<div class="scroll"><table><thead><tr>'
    + ["Token", "Staked", "Returned", "Result", "Gap from stop", "Why", "When"]
        .map(h => "<th>" + h + "</th>").join("")
    + "</tr></thead><tbody>" + rows.map(r => {
      const mult = r.stake ? (r.result / r.stake - 1) * 100 : 0;
      return "<tr>"
        + "<td><b>" + esc(r.symbol || short(r.token)) + "</b> <span class=\"dim\">#" + r.idx + "</span></td>"
        + "<td>" + sol(r.stake, 3) + "</td>"
        + "<td>" + sol(r.result, 3) + "</td>"
        + '<td class="' + sign(mult) + '">' + pct(mult) + "</td>"
        + '<td class="' + sign(r.gap_pct) + '">' + (r.stop_price ? pct(r.gap_pct) : "-") + "</td>"
        + '<td class="dim">' + esc(r.reason) + "</td>"
        + '<td class="dim">' + ago(r.closed_at) + "</td>"
        + "</tr>";
    }).join("") + "</tbody></table></div>";
}

// The page refreshes every six seconds and renderSettings rebuilds the whole
// form from the server's values. Typing 10 over a 5 and reaching for the save
// button took longer than that, so the field reverted on the way. Two fixes,
// and both are needed: the form is not rebuilt while it is being used, and a
// change saves itself so there is nothing to lose.
let editing = 0;              // when the last keystroke landed
const dirty = new Set();      // fields changed but not yet accepted

function busy() {
  const el = document.activeElement;
  return dirty.size > 0
    || (el && el.id && el.id.indexOf("set-") === 0)
    || (Date.now() - editing) < 4000;
}

function fieldOf(key) { return S.fields.find(f => f.key === key); }

function valueOf(el, f) {
  return f.kind === "bool" ? (el.checked ? 1 : 0) : el.value;
}

// A number field fires `change` on blur, which can be a long time after the
// last keystroke, so typing also saves on its own after a pause. Anything
// that saves on every keystroke would write "1" on the way to "10".
let pending = null;
function saveOne(key) {
  const el = $("set-" + key), f = fieldOf(key);
  if (!el || !f) return;
  dirty.add(key);
  clearTimeout(pending);
  pending = setTimeout(async () => {
    const body = {};
    body[key] = valueOf(el, f);
    try {
      const r = await post("/api/settings", body);
      dirty.delete(key);
      if (r.changed && r.changed.length) {
        S.settings[key] = valueOf(el, f);
        toast(T.saved + " " + r.changed.join(", "));
      }
    } catch (e) {
      toast(e.message);
    }
  }, 700);
}

function wireSettings() {
  S.fields.forEach(f => {
    const el = $("set-" + f.key);
    if (!el) return;
    el.oninput = () => { editing = Date.now(); saveOne(f.key); };
    el.onchange = () => { editing = Date.now(); saveOne(f.key); };
  });
}

// A preset is a claim, so each button carries why its numbers are what they
// are. None of them writes money, safety or the control group - see
// presets.PROTECTED for the reasoning.
function renderPresets() {
  const rows = S.presets || [];
  if (!rows.length) { $("presets").innerHTML = ""; return; }
  // Two kinds, shown apart, because they answer different questions and
  // applying one must not disturb the other.
  const byKind = {};
  rows.forEach(p => (byKind[p.kind] = byKind[p.kind] || []).push(p));
  $("presets").innerHTML = (S.preset_kinds || Object.keys(byKind)).map(kind =>
    '<div class="k dim" style="margin:10px 0 6px;text-transform:uppercase;letter-spacing:.08em">'
    + esc(T.kind[kind] || kind) + "</div><div class=\"row\">"
    + (byKind[kind] || []).map(p => '<button onclick="usePreset(&quot;'
        + esc(p.key) + '&quot;)">' + esc(p.label) + "</button>"
        + info(p.why)).join(" ")
    + "</div>").join("");
}

async function usePreset(name) {
  if (!confirm(T.presetAsk)) return;
  try {
    const r = await post("/api/preset", { name: name });
    dirty.clear();
    toast(r.changed.length ? T.saved + " " + r.changed.length + T.presetDone
                           : T.presetSame);
    editing = 0;
    load();
  } catch (e) { toast(e.message); }
}

function renderSettings() {
  if (busy()) return;         // do not pull the form out from under a hand
  const byGroup = {};
  S.fields.forEach(f => (byGroup[f.group] = byGroup[f.group] || []).push(f));
  $("settings").innerHTML = S.groups.map(group =>
    '<div class="k dim" style="margin:14px 0 8px;text-transform:uppercase;letter-spacing:.08em">'
    + esc(group) + "</div><form class=\"settings\">"
    + (byGroup[group] || []).map(f => {
      const v = S.settings[f.key];
      const input = f.kind === "bool"
        ? '<input type="checkbox" id="set-' + f.key + '"' + (v ? " checked" : "") + ">"
        : f.kind === "choice"
        ? '<select id="set-' + f.key + '">' + f.choices.map(c =>
            '<option value="' + esc(c) + '"' + (String(v) === c ? " selected" : "") + ">"
            + esc(c) + "</option>").join("") + "</select>"
        : '<input type="' + (f.kind === "text" ? "text" : "number")
          + '" step="' + esc(f.step || "any") + '" id="set-'
          + f.key + '" value="' + esc(v) + '">';
      return '<div class="field"><label>' + esc(f.label)
        + (f.unit ? ' <span class="dim">(' + esc(f.unit) + ")</span>" : "")
        + info(f.help) + "</label>" + input + "</div>";
    }).join("") + "</form>").join("")
    + '<div class="row" style="margin-top:14px"><button onclick="saveSettings()">save settings</button>'
    + '<span class="dim">saved as you change them — the button is for all at once</span></div>';
  wireSettings();
}

async function saveSettings() {
  const payload = {};
  S.fields.forEach(f => { const el = $("set-" + f.key); if (!el) return;
    payload[f.key] = f.kind === "bool" ? (el.checked ? 1 : 0) : el.value; });
  try { const r = await post("/api/settings", payload);
    dirty.clear();
    toast(r.changed.length ? T.saved + " " + r.changed.join(", ") : "Nothing changed"); load(); }
  catch (e) { toast(e.message); }
}

function tagChips(list) {
  return (list || []).map(t =>
    '<span class="chip ' + t.verdict + '" title="' + esc(t.text) + '">'
    + esc(t.tag) + "</span>").join("");
}

function walletLink(address) {
  return '<a class="mono" target="_blank" rel="noopener" href="https://gmgn.ai/sol/address/'
    + esc(address) + '" title="' + esc(address) + '">' + short(address) + "</a>";
}

function renderWallets() {
  const m = S.mimetic || {};
  const c = m.counts || {};
  const lag = m.lag || {};

  // The head line is the mode, because every number under it means something
  // different depending on it: in manual mode this panel is a shortlist being
  // built, and nothing here is being traded.
  const live = m.mode === "mimetic";
  $("wallet-state").innerHTML =
    '<div class="note' + (live ? "" : " bad") + '">'
    + (live
       ? "<b>Mimetic mode is on.</b> Entries come from the wallets below. The "
         + "floor still refuses what it would refuse, and the exits are still "
         + "mine - a day trader's exit is a signal, not an instruction."
       : "<b>Mimetic mode is off</b>, so nothing here is being traded. The "
         + "candidate pile still fills up: collecting wallets costs nothing "
         + "and happens inside the entry check.")
    + " Candidates " + (c.candidate || 0) + ", profiled " + (c.profiled || 0)
    + ", following " + (c.following || 0) + ", rejected " + (c.rejected || 0)
    + ", dropped " + (c.dropped || 0) + "."
    + (lag.n
       ? " Signal age over 24h: median <b>" + lag.median + "s</b>, worst "
         + lag.worst + "s, over " + lag.n + " trade(s)."
       : " No copied trade has been read yet, so there is no signal age to "
         + "report - which is not the same as it being fast.")
    + (m.queue ? " " + m.queue + " buy(s) waiting to be handled." : "")
    + "</div>";

  const rows = m.following || [];
  if (!rows.length) { $("wallets").innerHTML =
    '<div class="empty">No wallet is being followed. One appears here once a '
    + 'candidate has been read off the chain and cleared the day-trade '
    + 'profile.</div>'; return; }

  $("wallets").innerHTML = '<div class="scroll"><table><thead><tr>'
    + ["Wallet", "Round trips", "Typical", "Hold", "Per hour", "Wins",
       "Copied", "Realised", "Without its best", ""]
        .map(h => "<th>" + h + "</th>").join("")
    + "</tr></thead><tbody>" + rows.map(r => {
      const realized = r.realized === undefined ? null : r.realized;
      const exBest = r.realized_ex_best === undefined ? null : r.realized_ex_best;
      return "<tr>"
        + "<td>" + walletLink(r.address)
          + (r.label ? ' <span class="dim">' + esc(r.label) + "</span>" : "")
          + " " + tagChips(r.tags) + "</td>"
        + "<td>" + (r.roundtrips || 0) + "</td>"
        + '<td class="' + sign(r.median_pct) + '">' + pct(r.median_pct, 1) + "</td>"
        + '<td class="dim">' + (r.median_hold_min || 0).toFixed(0) + " min</td>"
        + '<td class="dim">' + (r.trades_per_hour || 0).toFixed(1) + "</td>"
        + '<td class="dim">' + (r.win_rate === null || r.win_rate === undefined
            ? "-" : (r.win_rate * 100).toFixed(0) + "%") + "</td>"
        + "<td>" + (r.entries || 0)
          + (r.still_open ? ' <span class="dim">(' + r.still_open + " open)</span>" : "")
          + "</td>"
        + '<td class="' + sign(realized) + '">'
          + (r.settled ? sol(realized, 3) : '<span class="dim">-</span>') + "</td>"
        + '<td class="' + sign(exBest) + '">'
          + (r.settled ? sol(exBest, 3) : '<span class="dim">-</span>') + "</td>"
        + '<td><button class="ghost" onclick="dropWallet(\'' + esc(r.address)
          + '\')">drop</button></td>'
        + "</tr>";
    }).join("") + "</tbody></table></div>";
}

function renderShortlist() {
  const m = S.mimetic || {};
  const rows = m.shortlist || [];
  $("shortlist-rank").textContent = m.rank_by ? "ranked by " + m.rank_by : "";
  if (!rows.length) { $("shortlist").innerHTML =
    '<div class="empty">Nothing profiled and waiting. Candidates are read off '
    + 'the chain a couple at a time, on the hunt\'s own slow clock.</div>';
    return; }
  $("shortlist").innerHTML = '<div class="scroll"><table><thead><tr>'
    + ["Wallet", "Seen", "Round trips", "Typical", "Mean", "Without its best",
       "Hold", "Per hour", ""].map(h => "<th>" + h + "</th>").join("")
    + "</tr></thead><tbody>" + rows.map(r => "<tr>"
      + "<td>" + walletLink(r.address) + " " + tagChips(r.tags) + "</td>"
      + '<td class="dim">' + (r.sightings || 0) + "</td>"
      + "<td>" + (r.roundtrips || 0) + "</td>"
      + '<td class="' + sign(r.median_pct) + '">' + pct(r.median_pct, 1) + "</td>"
      + '<td class="' + sign(r.mean_pct) + '">' + pct(r.mean_pct, 1) + "</td>"
      // The pair that matters. A mean far above the median, collapsing once
      // its best round trip is removed, is a swing trader in costume.
      + '<td class="' + sign(r.mean_pct_ex_best) + '">'
        + pct(r.mean_pct_ex_best, 1) + "</td>"
      + '<td class="dim">' + (r.median_hold_min || 0).toFixed(0) + " min</td>"
      + '<td class="dim">' + (r.trades_per_hour || 0).toFixed(1) + "</td>"
      + '<td><button class="ghost" onclick="followWallet(\'' + esc(r.address)
        + '\')">follow</button></td>'
      + "</tr>").join("") + "</tbody></table></div>";
}

function renderWalletRefusals() {
  const rows = (S.mimetic || {}).rejected || [];
  if (!rows.length) { $("wallet-refusals").innerHTML =
    '<div class="empty">No wallet refused yet.</div>'; return; }
  $("wallet-refusals").innerHTML = '<div class="scroll"><table><thead><tr>'
    + ["Wallet", "Seen", "Round trips", "Hold", "Why"]
        .map(h => "<th>" + h + "</th>").join("")
    + "</tr></thead><tbody>" + rows.map(r => "<tr>"
      + "<td>" + walletLink(r.address) + "</td>"
      + '<td class="dim">' + (r.sightings || 0) + "</td>"
      + "<td>" + (r.roundtrips || 0) + "</td>"
      + '<td class="dim">' + (r.median_hold_min || 0).toFixed(0) + " min</td>"
      + '<td class="warn">' + esc(r.reject_reason || "") + "</td>"
      + "</tr>").join("") + "</tbody></table></div>";
}

async function followWallet(address) {
  await post("/api/follow", { address: address });
}

async function dropWallet(address) {
  await post("/api/drop", { address: address });
}

async function closeEntry(id) {
  // Worth being exact about what this button does, because the two modes are
  // genuinely different actions wearing one label.
  const message = S.money.live
    ? "Submit a market sell for this entry now?\n\nThis spends real money and "
      + "cannot be undone."
    : "Close this paper entry at the current price?\n\nNothing is sent to any "
      + "exchange - it settles the entry in the ladder at the last price seen.";
  if (!confirm(message)) return;
  try { await post("/api/close", { rung_id: id }); toast("Closed"); load(); }
  catch (e) { toast(e.message); }
}

async function load() {
  try {
    S = await (await fetch("/api/state?lang=" + document.documentElement.lang)).json();
    renderMoney(); renderStudy(); renderEntries(); renderLadders();
    renderTrail(); renderRules(); renderFloor(); renderNoise(); renderRefusals(); renderExits();
    renderWallets(); renderShortlist(); renderWalletRefusals();
    renderPresets(); renderSettings();
  } catch (e) { toast("Could not reach the dashboard: " + e.message); }
}
load();
setInterval(load, 6000);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "Memetic"

    def log_message(self, *args: Any) -> None:
        pass

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: dict, code: int = 200) -> None:
        self._send(code, json.dumps(payload, default=str).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _lang(self) -> str:
        return i18n.normalise(
            parse_qs(urlparse(self.path).query).get("lang", [""])[0])

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            page = i18n.translate_page(PAGE, self._lang())
            self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/state":
            with _lock:
                self._json(state(self.server.conn, self._lang()))
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "bad JSON"}, 400)
            return

        conn = self.server.conn
        try:
            with _lock:
                if path == "/api/preset":
                    changed = presets.apply(conn, str(payload.get("name", "")))
                    self._json({"ok": True, "changed": changed})
                elif path == "/api/settings":
                    self._json({"ok": True, "changed": settings.save(conn, payload)})
                elif path == "/api/close":
                    s = settings.load(conn)
                    rung_id = int(payload["rung_id"])
                    row = next((r for r in paper.open_rungs(conn)
                                if r["id"] == rung_id), None)
                    if not row:
                        self._json({"error": "that entry is not open"}, 404)
                    else:
                        tick = prices.fetch_one(row["token"])
                        price = tick.price if tick else row["last_price"]
                        paper.close_rung(conn, s, row, price, "closed by hand")
                        self._json({"ok": True})
                elif path == "/api/follow":
                    address = str(payload.get("address", ""))
                    if wallets.follow(conn, address):
                        self._json({"ok": True})
                    else:
                        # A rejected wallet is not promotable by a click, and
                        # saying so is better than silently doing nothing:
                        # only profiling it again can clear a refusal.
                        self._json({"error": "that wallet is not profiled, or "
                                             "it was refused"}, 400)
                elif path == "/api/drop":
                    wallets.drop(conn, str(payload.get("address", "")),
                                 "dropped by hand")
                    self._json({"ok": True})
                else:
                    self._json({"error": "not found"}, 404)
        except MeticError as exc:
            self._json({"error": str(exc)}, 400)
        except (KeyError, ValueError, TypeError) as exc:
            self._json({"error": f"bad request: {exc}"}, 400)


def serve(host: str | None = None, port: int | None = None) -> None:
    host = host or config.HOST
    port = port or config.PORT
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.conn = store.connect()
    print(f"Memetic dashboard on http://{host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    serve()
