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
    #: What one press of a spinner arrow should change. Without it the browser
    #: steps every number field by 1, which for a priority fee means jumping
    #: in whole SOL - about $110 a click.
    step: float = 0


FIELDS: tuple[Field, ...] = (
    # --- capital ----------------------------------------------------------
    Field("BANKROLL_SOL", "Capital", "float", 100.0, "Bankroll",
          "The whole account, in SOL. Every stake is measured against it.",
          "SOL", step=1),
    Field("STAKE_PCT", "Capital", "float", 1.0, "Stake",
          "What a token's FIRST entry commits, as a share of the bankroll. "
          "1% of 100 SOL is 1 SOL. Every entry after that stakes what the "
          "previous one returned - that is where the compounding happens.", "%", step=0.1),
    Field("COMPOUND_BANKROLL", "Capital", "bool", True, "Compound the bankroll",
          "Size a new token's first entry against the starting bankroll plus "
          "everything realised since, rather than against the day-one figure "
          "forever. A ladder already compounds within its own token; this is "
          "the same idea one level up. Losses lower it exactly as wins raise "
          "it - a percentage that only ever grows is a ratchet."),
    Field("STAKE_MAX_SOL", "Capital", "float", 0.0, "Stake ceiling",
          "No single entry exceeds this, however far a ladder has compounded. "
          "0 = no ceiling.", "SOL", step=0.1),
    Field("MAX_OPEN_TOKENS", "Capital", "int", 0, "Max tokens at once",
          "How many ladders may run together. 0 = no limit, which is the "
          "point in the paper phase: a narrow filter produces a small sample, "
          "and a small sample is what this project cannot afford yet.", step=1),
    Field("MAX_DAILY_LOSS_SOL", "Capital", "float", 0.0, "Daily loss limit",
          "Stop everything for the day at this much realised loss. Many small "
          "losses is this strategy's failure mode, and no per-trade stop can "
          "see it. 0 = no limit.", "SOL", step=0.1),

    # --- the ladder -------------------------------------------------------
    Field("MAX_ENTRIES_PER_TOKEN", "Ladder", "int", 15, "Max entries",
          "Every entry counts, losses included. A budget that losses spend. "
          "0 = off.", step=1),
    Field("MAX_WINS_PER_TOKEN", "Ladder", "int", 0, "Max wins",
          "Only winning entries count. A target rather than a budget - and it "
          "keeps you in a token roughly twice as long at a 50% hit rate. "
          "0 = off.", step=1),
    Field("MAX_LOSSES_PER_TOKEN", "Ladder", "int", 0, "Max losses",
          "Give up on a token after this many losing entries, whatever the "
          "entry or win budget says. 1 means one red and the ladder is done "
          "- a window of 15 entries ends at the first loss rather than "
          "running to 15. This is a different kind of limit from the two "
          "above it: those are budgets a ladder spends, this one ends it on "
          "evidence. Whether it helps is genuinely open - a losing entry may "
          "be the token telling you something, or it may be the 5% trail "
          "firing on ordinary noise, and this database cannot yet tell those "
          "apart. Ships OFF; turn it on and the control group will answer. "
          "0 = off, and losses only ever cost a rung.", "losses", step=1),
    Field("LADDER_FLOOR_PCT", "Ladder", "float", 25.0, "Ladder floor",
          "Stop a ladder that has compounded down to this share of its "
          "opening stake. Compounding downward forever is how a bankroll dies "
          "without any single trade looking like the problem. 0 = off.", "%", step=1),
    Field("RUG_RETURN_PCT", "Ladder", "float", 50.0, "Rug threshold",
          "An entry returning less than this share of its stake did not lose - "
          "the stop never executed, which means the token could not be sold. "
          "Abandons the token. With a 5% trail an ordinary loss returns ~95%, "
          "so there is a wide gap between the two. 0 = off.", "%", step=1),
    Field("FEE_PCT", "Ladder", "float", 1.0, "Assumed fee per entry",
          "Gas plus slippage, charged against every paper entry. At a 5% "
          "target this is a large share of the result, and a model that "
          "ignores it is a model that always works.", "%", step=0.1),

    # --- the exit ---------------------------------------------------------
    Field("TRAIL_PCT", "Exit", "float", 5.0, "Trailing stop",
          "One order doing two jobs: the peak starts at entry, so a position "
          "that never rises stops at -5%, and one that peaks at +15% exits at "
          "+9.25% - the 5% comes off the peak, not the entry. Configurable "
          "from day one because whether 5% survives memecoin noise is exactly "
          "what the paper phase has to answer.", "%", step=0.5),
    Field("TAKE_PROFIT_PCT", "Exit", "float", 20.0, "Take profit",
          "Close the whole entry the moment it is up this much. Replayed over "
          "756 recorded paths it is the best settled performer at +17.15%, "
          "against +4.51% for the 5% trail - but read the honest version "
          "before believing it: the rules that look worse have settled on far "
          "fewer entries, and a wide trail only ever closes the collapses, so "
          "its average is selected against it. What this rule definitely does "
          "is cap the runner. 49 tokens passed +50% after our stop fired, and "
          "a +20% target gives up every one of those. 0 = off.", "%", step=5),
    Field("STOP_PCT", "Exit", "float", 10.0, "Hard stop",
          "Close the entry if it falls this far below the ENTRY price - not "
          "below the peak, which is the trail's job. It exists because the "
          "trail's promise is not kept: a 5% trail delivers -6.28% at the "
          "median and fills more than 5% below its own stop on 21% of exits, "
          "because the price gaps between readings. A stop measured from the "
          "entry cannot drift. 0 = off.", "%", step=1),

    Field("MAX_HOLD_MIN", "Exit", "float", 0.0, "Time stop",
          "Close an entry after this many minutes whatever the price. A day "
          "trade that has become a hold is no longer the strategy. 0 = off.",
          "min", step=1),

    # --- the floor --------------------------------------------------------
    Field("MAX_BUY_SHARE", "Floor", "float", 0.85, "Max buy share",
          "Refuse a token where this share or more of the recent trades were "
          "buys. A token that only goes up is being walked up with no organic "
          "sell side, and every one of those measured here gave the whole move "
          "back - REK kept 2% of its peak, POKEMON 15%, NVIDIA 2%. It is close "
          "to free: the ceiling costs 17 samples out of 2,560 and does not "
          "move the measured lift at all, so it is here for the mechanism, not "
          "for a number. 94% of one-sided tapes are quiet tokens the activity "
          "gate already refuses. 0 = off.", "", step=0.05),
    Field("MIN_BUY_SHARE", "Floor", "float", 0.0, "Min buy share",
          "Refuse a token where fewer than this share of recent trades were "
          "buys - nobody is buying, so there is no move to trade. Measured at "
          "+2.3% median peak below 0.45 against +45% in the 0.55-0.65 band, "
          "but that separation does NOT survive once the activity gate is in "
          "place, so this ships off. 0 = off.", "", step=0.05),
    Field("BLOWOFF_RATIO", "Floor", "float", 1.10, "Blow-off: fast MA over slow MA",
          "Refuse an entry when the 60s average sits this far above the 300s "
          "average AND the trend below is steeper than the slope setting. "
          "That combination is a blow-off top, and it is the clearest thing "
          "the moving averages found: those moments reach +50% as often as "
          "any other, and then END at -46.7% with half of them collapsing "
          "below -50%. Same upside, ruinous downside. Needs price history, so "
          "it only speaks on a token already being priced - which is most "
          "entries, since a ladder takes several. 0 = off.", "x", step=0.01),
    Field("BLOWOFF_SLOPE_PCT", "Floor", "float", 8.0, "Blow-off: slope",
          "The second half of the blow-off test, in percent per minute over "
          "the slow window. Both conditions have to hold: a high ratio alone "
          "is a token that has simply risen, and a steep slope alone is a "
          "token that is moving. Together they are a vertical move with "
          "nothing under it. 0 = off.", "%/min", step=1),
    Field("DEAD_ZONE_VOL_PCT", "Floor", "float", 0.0, "Dead zone: 1-min volatility under",
          "Refuse an entry when the two averages are within 3% of each other "
          "AND the last minute ranged less than this. Nothing is happening - "
          "measured, those moments reach a median peak of 4.6% against 11.6% "
          "for everything else, and collapse only 8% of the time. They are "
          "harmless, not dangerous, which is why this ships OFF: it frees a "
          "slot rather than avoiding a loss, and there is no slot limit yet. "
          "Turn it on with a cap on open tokens. 0 = off.", "%", step=0.5),
    Field("MAX_SAME_TICKER", "Floor", "float", 1.0, "Other contracts on the same ticker",
          "Refuse a token whose ticker has already been seen on this many "
          "OTHER contracts inside the window below. MCAT wore seventeen "
          "contracts in one afternoon, sixteen of them inside twenty minutes, "
          "each from a different creator wallet - a farm cloning whatever "
          "ticker is trending, with a fresh wallet per launch so nothing "
          "links them. SI wore thirteen. Read the honest version before "
          "trusting it: the copies are NOT less likely to run - measured, "
          "they reach +50% as often as anything else, because they ride the "
          "attention the original earned. What they do is end worse: median "
          "end -13.9% against -9.4%, collapses 21% against 17%. It costs 14% "
          "of the book to buy that. 0 = off.", "contracts", step=1),
    Field("SAME_TICKER_WINDOW_MIN", "Floor", "float", 30.0, "Ticker window",
          "How far back to look for other contracts wearing the ticker. A "
          "ticker reused six hours apart is a coincidence; ten inside twenty "
          "minutes is a swarm. 0 = look over the whole run, which will "
          "eventually refuse every common word.", "min", step=5),
    Field("MIN_LIQUIDITY_USD", "Floor", "float", 8_000.0, "Min liquidity",
          "HYPOTHESIS, to be replaced by data. Under ~$4k is nearly always a "
          "scam; $20k is a wide margin above that. Thin liquidity means the "
          "exit costs more than the edge - and liquidity is the one thing a "
          "day trader feels last, at the moment the stop finds nobody there.",
          "$", step=1000),
    Field("ABANDON_LIQUIDITY_PCT", "Floor", "float", 50.0, "Abandon below",
          "As a share of the entry floor. Deliberately a different number: one "
          "line for both would abandon and re-enter a token hovering at the "
          "boundary, over and over.", "%", step=5),
    Field("MAX_LIQUIDITY_USD", "Floor", "float", 60_000.0, "Max liquidity",
          "Refuse a token with MORE liquidity than this. The useful half of "
          "the range is the low half, which took a long time to believe: "
          "above $60k a token reached +50% only 2% of the time. By then the "
          "move worth trading has happened and what is left is a large, slow "
          "token. 0 = no ceiling.", "$", step=5000),
    Field("MIN_SWAPS_RATE", "Floor", "float", 50.0, "Min trades per minute",
          "Measured between two looks, from the screener, and free - which is "
          "the point. The chain depth check measures the same thing far more "
          "exactly, but it costs two RPC calls per candidate and the public "
          "node throttles it. This thins the list first, so the expensive "
          "check only runs on tokens that could pass it. 50/min is where the "
          "measurement turns: under 20/min the median 30-minute peak is +10%, "
          "in the 50-120 band it is +39%. 0 = off.", "/min", step=10),
    Field("MIN_MARKET_CAP_USD", "Floor", "float", 0.0, "Min market cap",
          "HYPOTHESIS. Below this the book cannot absorb a ladder.", "$", step=5000),
    Field("MIN_AGE_MIN", "Floor", "float", 0.0, "Min age",
          "HYPOTHESIS. A token younger than this has no price history to "
          "trail against, and its first minutes are the sniper's game rather "
          "than a day trader's.", "min", step=1),
    Field("MAX_AGE_HOURS", "Floor", "float", 2.0, "Max age",
          "0 = off. Here for when the data says freshness matters.", "h", step=1),
    Field("MAX_RUG_RATIO", "Floor", "float", 0.5, "Max rug ratio",
          "GMGN's own rug ratio ceiling. 0 = do not check.", step=0.05),
    Field("MAX_TOP10_RATE", "Floor", "float", 0.85, "Max top-10 concentration",
          "On these launchpads concentration is the norm, so this is not a "
          "line to draw tightly - between 0 and 0.5 the measurement is flat, "
          "which is why it shipped off for a long time. The EXTREME is a "
          "different thing: at 0.85 or more the disaster rate measured 28.6% "
          "against 2.8% across the book. COSTCO and SpaceX both read 0.91 "
          "while rug_ratio read 0 and is_honeypot read 0, and this was the "
          "only parsed field that described them. It is cheap - 7 of 2,262 "
          "entries, 0.3% of the book. Not a profit driver; one failure mode "
          "removed. 0 = off.", "", step=0.05),
    Field("MAX_DEV_HOLD_RATE", "Floor", "float", 0.85, "Max held by the launch team",
          "GMGN's dev_team_hold_rate: the share of supply the people who "
          "launched it still hold. At 0.9 one wallet can sell the entire "
          "float into your position, and no stop reaches that - it is a gap, "
          "not a fall. COSTCO read 0.9136 and SpaceX 0.9280 at the moment "
          "each was entered, while rug_ratio read 0 for both. rug_ratio is "
          "reported AFTER the rug; this is reported before it. 0 = off.",
          "", step=0.05),
    Field("MIN_LOOKS", "Floor", "int", 2, "Looks before entering",
          "How many times a token must have been seen before any money goes "
          "into it. On the FIRST look there is no previous observation to "
          "measure a rate between, so swaps_rate and buy_share are both "
          "unknown and every gate reading them passes by default - at "
          "precisely the moment a token is most dangerous. Measured: entries "
          "made on a first look cost 3.5x more per entry than the rest "
          "(-0.087 SOL against -0.025), being 12% of the book and 32% of the "
          "loss. The cost is one screen interval of delay. 0 = off, and the "
          "rate gates go blind on every new token.", "looks", step=1),
    Field("SKIP_WASH_TRADING", "Floor", "bool", True, "Skip wash trading",
          "GMGN flags tokens whose volume it believes is manufactured. That "
          "volume is the thing a day trader is trying to trade."),

    # --- execution --------------------------------------------------------
    Field("DEPTH_CHECK", "Depth", "bool", True, "Check how busy the token is",
          "Before entering, read the token's recent swaps straight from the "
          "chain instead of inferring a rate from the screener's running "
          "totals. Two calls, about a second. Measured over 696 entries by "
          "the peak the token reached in the 30 minutes after entry: no "
          "filter gave a median peak of +21.2%, and requiring 10 trades in 10 "
          "seconds gave +34.4%."),
    Field("DEPTH_WINDOW_SEC", "Depth", "int", 10, "Trade window",
          "How far back to count trades. Short enough to describe the token "
          "right now rather than an hour ago.", "s", step=5),
    Field("MIN_TRADES_IN_WINDOW", "Depth", "int", 10, "Trades in the window",
          "How many swaps must have happened in that window. This is the "
          "filter that works: 10 in 10 seconds nearly doubled the median "
          "peak. Note that RAISING it hurts - 30 in 10 seconds dropped back "
          "to +30.7% and only 25% reached +50%, because it selects tokens "
          "already past their move. 0 = off.", "trades", step=5),
    Field("MIN_MEDIAN_TRADE_USD", "Depth", "float", 20.0, "Typical trade at least",
          "The MEDIAN size of the swaps in the window, read from the pool's "
          "own token balance. A count alone cannot tell ten trades of fifty "
          "cents from ten trades of a thousand dollars, and they are not the "
          "same token. Measured on a real one: swaps ran $45 to $1,102 with "
          "$0.58 trades sitting beside them. The median is used rather than "
          "the average because one whale should not vouch for a dead book. "
          "0 = off.", "$", step=5),
    Field("MAX_TINY_SHARE_PCT", "Depth", "float", 60.0, "Most trades under $5",
          "How much of the window may be made of swaps under $5 before the "
          "activity is read as bot noise rather than trading. A token can "
          "show a hundred trades in ten seconds and all of them be dust. "
          "0 = off.", "%", step=10),
    Field("MIN_AVG_TRADE_USD", "Depth", "float", 0.0, "Smallest average trade",
          "The average size of the swaps in that window. The median trade in "
          "this database is $43.84, so this is a floor just above typical - "
          "combined with the trade count it gave the best measured group: a "
          "+42.1% median peak and 41% reaching +50%. OFF BY DEFAULT until the "
          "size measurement is trustworthy - see the ceiling below. 0 = off.",
          "$", step=25),
    Field("MAX_AVG_TRADE_USD", "Depth", "float", 0.0, "Largest average trade",
          "A high average means FEW LARGE trades, which is a token being "
          "moved rather than traded. Measured: above a $100 average the "
          "median peak fell to +11.8%, and above $300 not one token reached "
          "+50%. This ceiling matters more than the floor. OFF BY DEFAULT: "
          "the size measurement is not trustworthy yet - read live it returned "
          "$0.42 and $0.00 per trade on tokens that plainly trade for more, "
          "because a pool account carries transactions that are not swaps. "
          "The trade count does not depend on it. 0 = off.",
          "$", step=50),
    Field("DEPTH_REQUIRED", "Depth", "bool", False, "Refuse when unreadable",
          "What to do when the chain cannot be read - no pool found, or the "
          "node did not answer. Off means enter anyway on the other rules; "
          "on means a token nobody can measure is a token nobody should buy."),

    Field("CONTROL_PCT", "Floor", "float", 20.0, "Control group",
          "Share of REFUSED tokens to trade anyway, on purpose, as a control. "
          "Without it the floor cannot be judged: there is no trade on any "
          "token it rejected, so 'was $20k of liquidity the right line' has no "
          "evidence either way. These entries are tagged, so the study can "
          "compare the two groups instead of assuming the filter helped. "
          "0 = no control group, and no way to find out.", "%", step=5),
    Field("WATCH_MAX", "Research", "int", 60, "Watch refused tokens",
          "How many REFUSED tokens to price without trading them. Every entry "
          "filter here is trained on a censored sample: we record prices only "
          "for tokens we bought, so the region the floor rejects has no price "
          "history and cannot be scored. Watching costs nothing - Jupiter "
          "takes 50 mints a call and does not care whether we own any - and it "
          "produces the same 30-minute label for a refused token as for a "
          "bought one. 0 = off, and the training set stays censored.",
          "tokens", step=10),
    Field("WATCH_MIN", "Research", "float", 30.0, "Watch for",
          "How long a watched token keeps being priced. 30 minutes because "
          "that is the window every entry measurement in the vault scores "
          "against; changing it makes new data incomparable with old. "
          "0 = off.", "min", step=5),
    Field("WATCH_SEC", "Research", "float", 10.0, "Watch pricing interval",
          "How often the watchlist is priced. It does not need the cadence a "
          "held position gets: the feed advances about every 9 seconds, so "
          "asking faster than that only writes rows that get dropped by the "
          "block-id check. Held positions are unaffected - they are priced on "
          "the Execution clock, always, and a watch is never allowed to delay "
          "one.", "s", step=1),

    Field("CONTROL_SAFETY", "Floor", "bool", True, "Control still obeys safety",
          "A control entry skips the *judgement* floors - liquidity, market "
          "cap, age - but never the safety ones. Buying a known honeypot for "
          "science is not science, it is a donation."),

    # --- mimetic ----------------------------------------------------------
    Field("HUNT_FROM_POOLS", "Mimetic", "bool", True, "Collect wallets while trading",
          "Every entry check already fetches the transactions on a token's "
          "pool, to size the swaps. Those transactions say who made each one, "
          "and whoever is trading a token that cleared our own floor is "
          "trading our market. So the candidate wallets for mimetic mode "
          "arrive for nothing - no extra call, no extra wait - and this is "
          "the only source of them that scales with how much the bot is "
          "already doing rather than with how many calls it can afford. Off "
          "stops collecting; it does not stop following anyone already "
          "followed."),

    Field("DT_WINDOW_HOURS", "Mimetic", "float", 24.0, "Judge a wallet over",
          "How far back a wallet's chain history is read when deciding what "
          "kind of trader it is. Shorter reacts faster to a wallet that has "
          "gone cold and has less to go on; longer is steadier and can "
          "recommend somebody who stopped trading yesterday. The measured "
          "figures are reported against the span the wallet was ACTUALLY "
          "seen over, not against this number - a wallet whose whole visible "
          "history is twenty minutes long has not been trading slowly for a "
          "day.", "h", step=1),
    Field("DT_PROFILE_TRADES", "Mimetic", "int", 60, "Transactions read per wallet",
          "How many of a wallet's recent transactions to read when profiling "
          "it. This is the cost: one call for the list plus one per twelve "
          "transactions, so 60 is about six calls and a few seconds on the "
          "public node. More is a better measurement and a slower hunt.",
          step=12),
    Field("DT_MAX_UNREAD_SHARE", "Mimetic", "float", 20.0,
          "Judge a read missing at most",
          "Refuse to DECIDE about a wallet when this share of its "
          "transactions could not be read, and leave it a candidate for "
          "another pass. The public node answers a throttled batch with HTTP "
          "200 and a per-item 429 inside it, so a busy wallet comes back "
          "looking quiet - and judging that read marks it 'not trading' "
          "permanently, on the strength of somebody else's rate limit. "
          "0 = judge whatever came back, which is how this got it wrong.",
          "%", step=5),
    Field("DT_MIN_ROUNDTRIPS", "Mimetic", "int", 6, "Complete round trips at least",
          "A buy into nothing, followed by selling it all again. The PRD's "
          "definition of a day trader starts here, and it is the gate that "
          "does the most work: somebody who bought three things and is still "
          "holding them has not shown a single completed decision. It is "
          "also a guess - 6 is a number nobody has measured yet, and this "
          "project's own history is that guessed floors turn out wrong in "
          "both directions. 0 = off.", step=1),
    Field("DT_MAX_HOLD_MIN", "Mimetic", "float", 60.0, "Typical hold under",
          "The median time between opening a position and closing it. This "
          "is the setting that separates Memetic from MemeSol: MemeSol's "
          "targets hold for about sixty HOURS and its finder calls anything "
          "under twenty-four hours a day trader. At 60 minutes this refuses "
          "almost everything MemeSol shortlisted, which is the intent. "
          "0 = off.", "min", step=5),
    Field("DT_MAX_TRANSFER_SHARE", "Mimetic", "float", 50.0,
          "Sells with no buy under them, at most",
          "MemeSol's candidate list is full of wallets showing 5 buys "
          "against 131 sells at 700% ROI, and they look magnificent to any "
          "screening gate. They are not traders: they received tokens - an "
          "airdrop, a fee share, a distribution - and sold them, so the "
          "profit has no cost under it and there is nothing to copy, because "
          "there was never a buy. The chain shows it plainly as a sell out "
          "of a balance the wallet was never seen paying for. 0 = off, and "
          "this is the one here I would leave on.", "%", step=5),
    Field("DT_MIN_MEDIAN_PCT", "Mimetic", "float", 0.0, "Typical round trip at least",
          "The median return of a completed round trip, in SOL, on what it "
          "actually staked. A median rather than an average on purpose: one "
          "enormous trade can carry a mean entirely, and the wallets that "
          "look best on a mean are exactly the ones this project is not "
          "hunting. Ships OFF - a wallet has to be measured before a floor "
          "on it means anything, and this database has measured none yet. "
          "0 = off.", "%", step=0.5),
    Field("DT_MIN_WIN_RATE", "Mimetic", "float", 0.0, "Wins at least",
          "What share of its completed round trips ended up. Ships OFF, and "
          "for a reason worth knowing: a high win rate is what a wallet "
          "taking tiny profits and holding its losers looks like, and that "
          "is the most common way to look good and lose money. Read it "
          "beside the typical round trip, never alone. 0 = off.", "%", step=5),
    Field("DT_MIN_MEDIAN_SOL", "Mimetic", "float", 0.0, "Typical entry at least",
          "How much the wallet usually puts into a position. A wallet "
          "trading a tenth of a SOL is either testing or is not somebody "
          "whose decisions carry information. Ships OFF because the right "
          "number here depends on the bankroll being copied with, and "
          "guessing it would exclude the smaller, faster wallets this "
          "project actually wants. 0 = off.", "SOL", step=0.1),
    Field("HUNT_PROFILE_PER_CYCLE", "Mimetic", "int", 2, "Wallets profiled per pass",
          "How many candidates are read off the chain each time the hunt "
          "runs. Deliberately small: copying a trade is always more urgent "
          "than finding a new wallet to copy, and each wallet is about six "
          "RPC calls. 0 = stop profiling, which leaves collection running "
          "and the candidate pile growing.", step=1),
    Field("HUNT_INTERVAL_SEC", "Mimetic", "float", 120.0, "Hunt every",
          "The hunt's own clock. It is background work that should take "
          "hours and cost nothing, so it is bounded by the wall clock rather "
          "than by the cycle - a cycle is a few seconds long, and running "
          "this on that clock would spend the whole RPC budget on research.",
          "s", step=30),

    Field("MIMIC_MAX_TARGETS", "Mimetic", "int", 5, "Wallets followed at once",
          "How many day traders to poll and copy. Each one costs one RPC call "
          "per pass when it is quiet, so this is cheap to raise - what it "
          "really governs is how many different opinions the bankroll is "
          "spread across. MemeSol follows one or two and picks them by hand "
          "because it is about to spend real money; this is paper mode and "
          "its problem is sample size, so five is a starting point rather "
          "than a considered number.", step=1),
    Field("MIMIC_AUTO_FOLLOW", "Mimetic", "bool", True, "Follow the best automatically",
          "Promote profiled wallets into the roster without being asked. This "
          "is a departure from MemeSol, where adopting a target is always a "
          "click, and the difference is what is at stake: a roster of five "
          "wallets I chose by hand is a sample of five. Turn it OFF before "
          "this ever trades live - then the dashboard's button is the only "
          "way in."),
    Field("MIMIC_RANK_BY", "Mimetic", "choice", "edge", "Pick wallets by",
          "edge = how often it goes round times how well the typical round "
          "goes. consistency = win rate. speed = round trips per hour. "
          "roundtrips = raw count. realized = total dollars made, which is "
          "MemeSol's ranking and is here to be compared against, not used: "
          "a wallet that made $50,000 on one token and lost on ninety others "
          "tops it.",
          choices=("edge", "consistency", "speed", "roundtrips", "realized")),
    Field("MIMIC_DROP_QUIET_MIN", "Mimetic", "float", 90.0, "Drop a wallet silent for",
          "Stop following a wallet that has not traded in this long. A roster "
          "full of wallets that were day traders last week produces nothing "
          "while looking perfectly healthy, and the room it takes up is room "
          "a working wallet cannot have. 0 = follow forever.", "min", step=15),

    Field("MIMIC_POLL_SEC", "Mimetic", "float", 5.0, "Check the wallets every",
          "How often each followed wallet is read. This is the copy's "
          "reaction time and it is bounded by the public RPC at roughly 570ms "
          "a call, so five wallets at 5s is comfortable and twenty at 1s is "
          "not. The PRD leaves polling-versus-WebSocket to be decided on a "
          "measured number rather than an argument - the number is the signal "
          "age on the dashboard, and it is measured whatever this is set to.",
          "s", step=1),
    Field("MIMIC_POLL_TRADES", "Mimetic", "int", 20, "Transactions read per check",
          "How far back to read when a wallet has been busy since the last "
          "look. The newest trades are the only ones still worth copying, and "
          "the cursor moves regardless, so a backlog is never re-read.",
          step=5),
    Field("MIMIC_MIN_TARGET_SOL", "Mimetic", "float", 0.0, "Ignore trades under",
          "A target's transaction moving less than this much SOL is not "
          "treated as a decision. Below the floor in chain.py it is not even "
          "a trade - a claim, a receipt, a token it signed for without paying "
          "- and above it this is a judgement about whether a wallet putting "
          "0.02 SOL somewhere is telling me anything. 0 = use the floor that "
          "separates a trade from a transfer, and nothing more.", "SOL",
          step=0.01),

    Field("MIMIC_MAX_SIGNAL_AGE_SEC", "Mimetic", "float", 60.0, "Signal usable for",
          "Refuse a copied buy that has already got this old. A copy that is "
          "consistently ninety seconds late is not a copy of anything - it is "
          "buying whatever the wallet's own buy did to the price, which is "
          "the one trade guaranteed to be on the wrong side. The age is "
          "recorded on every trade whether or not this refuses it, so what "
          "this setting costs is measurable. 0 = off.", "s", step=5),
    Field("MIMIC_MAX_OBSERVATION_AGE_SEC", "Mimetic", "float", 180.0,
          "Judge against a look no older than",
          "A copied buy is judged against what the screener already recorded "
          "about the token, and refused when that record is stale. Asking "
          "GMGN fresh would cost two calls rather than one - `token info` "
          "carries liquidity and age but NOT is_honeypot and NOT rug_ratio, "
          "which are a second call with a third set of field names - and it "
          "would put a different payload under a floor measured on trending "
          "rows, which is two rulers inside one rule. This is a real limit: "
          "watch `no_recent_look` in the refusals, and if it dominates, the "
          "answer is a wider screener and that count is the evidence for "
          "paying for one. 0 = accept a look of any age, which is worse than "
          "it sounds.", "s", step=30),
    Field("MIMIC_QUEUE_LIMIT", "Mimetic", "int", 50, "Copied buys handled per pass",
          "How many queued buys to work through at once. The backlog drains "
          "oldest first and everything in it ends up handled either way, so "
          "this only bounds how much work one pass does.", step=10),

    Field("MODE", "Execution", "choice", "manual", "Mode",
          "manual = trade anything that clears the floor. mimetic = copy the "
          "entries of a day trader found on-chain, with my own exits still "
          "running underneath.",
          choices=("manual", "mimetic")),
    Field("LIVE_TRADING", "Execution", "bool", False, "Live trading",
          "Off = paper. Every decision still runs and is recorded; only the "
          "submission is skipped. Also needs METIC_ALLOW_LIVE=1."),
    Field("SCREEN_SEC", "Execution", "int", 60, "Hunt for tokens every",
          "How often the bot asks GMGN for the trending list and re-screens "
          "it. One call returns up to 100 tokens fully described - liquidity, "
          "market cap, age, holders, safety - so this is where new candidates "
          "come from AND where every token already being traded gets its "
          "liquidity re-checked. It is the only GMGN call in the loop, which "
          "is why it is the slow one.", "s", step=5),
    Field("PRICE_SEC", "Execution", "int", 3, "Re-price positions every",
          "How often open entries are re-priced, which is exactly how tightly "
          "the trailing stop can hold. Jupiter prices 50 tokens in one free "
          "call, so lowering this costs nothing - the limit is how fast the "
          "market actually moves, not the API.", "s", step=1),
    Field("TICK_KEEP_DAYS", "Execution", "int", 7, "Keep ticks for",
          "A hundred tokens priced every few seconds is millions of rows a "
          "day. A week is long enough for any moving average here and short "
          "enough that the file stays openable. 0 = keep everything.", "d", step=1),
    Field("STALE_PRICE_SEC", "Execution", "float", 45.0, "Not traded for",
          "How long a token can go without a single trade before the "
          "dashboard says so. This is NOT a broken feed - ticks are recorded "
          "once per block, so an old tick means nothing has happened in that "
          "token, and the price shown is the last one anyone really paid. "
          "The feed's own health is measured separately and shown as 'feed "
          "down' when it is actually the problem.", "s", step=5),
    Field("MAX_QUIET_MIN", "Execution", "float", 1.0, "Give up after silence of",
          "Close a position whose token has not traded for this long. A token "
          "that stopped trading is a position with no exit: the trailing stop "
          "cannot fire because firing needs a new price and none is coming. "
          "One position sat 2h53m on a single block while the feed answered "
          "instantly every time. It settles at the last price anyone actually "
          "paid. 0 = hold forever.", "min", step=5),
    Field("ABANDON_WHEN_QUIET", "Execution", "bool", True, "Never re-enter a token that went quiet",
          "When a position is closed for silence, blacklist the token for the "
          "rest of the run rather than just closing the entry. A token that "
          "stopped trading once is a token whose exit was not available, and "
          "the ladder would otherwise re-enter it the moment it clears the "
          "floor again - which it does, because the floor reads the "
          "screener's daily totals and those do not go quiet. Be aware of "
          "what it costs: this is permanent for the run, and a token that "
          "went quiet for a minute and came back is never traded again. Off "
          "closes the entry and leaves the token eligible."),
    Field("SCREEN_LIMIT", "Execution", "int", 100, "Tokens per screen",
          "How many trending tokens to pull per call. 100 is the maximum and "
          "costs the same as 10.", step=1),
    Field("SLIPPAGE_PCT", "Execution", "int", 20, "Slippage", "Price "
          "tolerance on a swap, 0-100.", "%", step=1),
    Field("PRIORITY_FEE", "Execution", "float", 0.0, "Priority fee",
          "Extra SOL paid per transaction to be included sooner. Typical "
          "values are thousandths of a SOL - 0.001 is already generous. "
          "0 = let GMGN decide, which is the right default until there is a "
          "measured reason not to.", "SOL", step=0.0001),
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
             "unit": f.unit, "choices": list(f.choices),
             "step": f.step or "any"} for f in FIELDS]
