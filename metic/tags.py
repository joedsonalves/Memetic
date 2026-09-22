"""What GMGN's wallet tags mean **to Memetic**.

MemeSol has a table like this one and the verdicts are not the same, which is
the whole point of keeping a separate copy rather than sharing one. MemeSol
follows one or two wallets hunting a 20k -> 2M move over a sixty-hour hold.
Memetic wants the opposite animal: in and out, many times a day, small.

So three tags change sides, and they are the reason this file exists:

| tag | MemeSol | Memetic |
|---|---|---|
| `paper_hand` | neutral - "holds for very short periods" | **good** - that is the job description |
| `diamond_hand` | neutral - holds long term | **bad** - a wallet we would wait a day behind |
| `fomo` | neutral, hard to copy | **neutral, and honestly** - see below |

And two stay bad for a reason worth writing down rather than inheriting:
`sniper` and `arbitrager` are genuinely skilled and genuinely uncopyable. The
edge is being first, and by the time a trade is visible to us the edge is
already spent. Copying one is paying their slippage without their speed.

`fomo` is the hard one. Buying into something already running is not a
failing - it is most of what day trading *is*, and refusing it would refuse
the style we are looking for. But it is also the style where our own lag
hurts most, because the move being chased is further along for us than it was
for them. So it is neutral here, and `wallet_trades.lag_sec` is what settles
it rather than this table.

**A tag is never the whole answer.** These are cheap disqualifications that
save a profiling call, and nothing more. A wallet with no bad tag still has
to earn its place by being measured on the chain; a `smart_degen` that does
not day trade is refused like any other.

`source` marks where a definition came from. `docs` is GMGN's own
documentation; `inferred` is a reading from the name and from the behaviour
in the data, and is weaker.
"""

from __future__ import annotations

DOCS = "https://docs.gmgn.ai/index/featured-icon-definition"

#: tag -> (kind, verdict, definition, source)
#:
#: `kind` is which question the tag answers - what the wallet *does*, how it
#: is *regarded*, or which front-end it places orders through. Mixing the
#: three is most of why reading them off a screen was confusing: a terminal
#: tag says roughly as much about skill as knowing someone's broker.
TAGS: dict[str, tuple[str, str, str, str]] = {
    # --- behaviour --------------------------------------------------------
    "paper_hand": ("behaviour", "good",
                   "Holds for very short periods. In MemeSol this is a "
                   "shrug; here it is the job description, and the single "
                   "most useful tag on the list.", "docs"),
    "smart_degen": ("behaviour", "good",
                    "Smart money: GMGN's own analysis finds it consistently "
                    "profitable. Worth having, but it says nothing about "
                    "pace - plenty of them hold for days.", "docs"),
    "pump_smart": ("behaviour", "good",
                   "Consistently profitable specifically on Pump.fun tokens, "
                   "which is most of the market this bot trades.", "docs"),
    "launchpad_smart": ("behaviour", "good",
                        "Profitable on launchpad tokens - buying new launches "
                        "rather than established coins. That is the 0-2h age "
                        "band the floor already selects.", "inferred"),
    "app_smart_money": ("behaviour", "good",
                        "Smart money as identified inside GMGN's app. Same "
                        "idea as smart_degen from a different surface.",
                        "inferred"),

    "diamond_hand": ("behaviour", "bad",
                     "Holds positions long term. Copying one means holding a "
                     "memecoin for days behind somebody who meant to - which "
                     "is MemeSol's trade, not this one.", "docs"),
    "sniper": ("behaviour", "bad",
               "Buys in the earliest blocks after a pool opens. Real skill "
               "and uncopyable: the edge is being first, and by the time the "
               "trade is visible to me it is spent. Copying one is paying "
               "their slippage without their speed.", "docs"),
    "arbitrager": ("behaviour", "bad",
                   "Trades the same asset across venues for the spread. "
                   "Often genuinely profitable, and the edge is routing and "
                   "speed - exactly the part a copy cannot reproduce.",
                   "inferred"),
    "dex_bot": ("behaviour", "bad",
                "Automated, typically sandwiching other people's "
                "transactions. Its profit comes from being in front of "
                "somebody; copied, I am the somebody.", "docs"),
    "wash_trader": ("behaviour", "bad",
                    "Trades with itself to manufacture volume. Its numbers "
                    "describe activity that was never a market, so any P&L "
                    "on top of them is suspect.", "inferred"),
    "rat_trader": ("behaviour", "bad",
                   "Insider-style trading: positions taken before "
                   "information is public. I cannot copy what I cannot see, "
                   "and I arrive on the wrong side of it.", "docs"),
    "bundler": ("behaviour", "bad",
                "Bundles several wallets' buys into one block. Launch "
                "mechanics, not a trader.", "docs"),
    "scammer": ("behaviour", "bad",
                "A pattern of buying tokens that go on to rug.", "docs"),
    "dev": ("behaviour", "bad",
            "The token creator's own wallet. Profit here is the house's, and "
            "the floor already refuses tokens whose team holds too much.",
            "docs"),
    "insider": ("behaviour", "bad",
                "Acquired tokens before public availability.", "docs"),

    "fomo": ("behaviour", "neutral",
             "Buys into tokens already running. Not a failing - it is most "
             "of what day trading is - but it is the style our own lag hurts "
             "most, because the move is further along for me than it was for "
             "them. wallet_trades.lag_sec settles this, not the tag.",
             "inferred"),
    "transfer_in": ("behaviour", "neutral",
                    "Its position arrived by transfer rather than by buying. "
                    "Nothing to copy - there was no trade. The chain reader "
                    "already drops these, so the tag is a warning that a "
                    "wallet's GMGN numbers describe trades it never made.",
                    "docs"),
    "fresh_wallet": ("behaviour", "neutral",
                     "A newly created address. No history means no record - "
                     "which is not a mark against it, only a reason nothing "
                     "can be concluded yet.", "docs"),

    # --- reputation -------------------------------------------------------
    "kol": ("reputation", "neutral",
            "A Key Opinion Leader, verified on GMGN. Influence is not edge: "
            "a KOL's buy moves the price partly because they bought, which "
            "is the trade I would be arriving late to.", "docs"),
    "renowned": ("reputation", "neutral",
                 "A publicly known wallet - a fund, a figure, a named "
                 "trader.", "docs"),
    "top_followed": ("reputation", "neutral",
                     "Among the most-followed wallets on GMGN. Popularity, "
                     "not performance - and a crowded wallet is a crowded "
                     "trade, which on this size of token is the difference "
                     "between a fill and a chase.", "inferred"),
    "top_renamed": ("reputation", "neutral",
                    "Among the most-renamed wallets: many people have "
                    "nicknamed it, so many people are watching it.",
                    "inferred"),
    "bluechip_owner": ("reputation", "neutral",
                       "Holds established tokens rather than only new "
                       "launches.", "docs"),
    "whale": ("reputation", "neutral",
              "Large balance. Size is not skill, and a whale's position "
              "sizing does not reproduce on a 1 SOL stake.", "docs"),

    # --- terminal ---------------------------------------------------------
    "gmgn": ("terminal", "neutral", "Trades through GMGN itself.", "inferred"),
    "gmgn_go": ("terminal", "neutral", "Trades through the GMGN Go app.", "inferred"),
    "axiom": ("terminal", "neutral", "Trades through the Axiom terminal.", "inferred"),
    "padre": ("terminal", "neutral", "Trades through the Padre terminal.", "inferred"),
    "photon": ("terminal", "neutral", "Trades through the Photon terminal.", "inferred"),
    "bullx": ("terminal", "neutral", "Trades through the BullX terminal.", "inferred"),
    "trojan": ("terminal", "neutral", "Trades through the Trojan bot.", "inferred"),
    "bloom": ("terminal", "neutral", "Trades through the Bloom bot.", "inferred"),
    "maestro": ("terminal", "neutral", "Trades through the Maestro bot.", "inferred"),
    "nova": ("terminal", "neutral", "Trades through the Nova terminal.", "inferred"),
    "pepeboost": ("terminal", "neutral", "Trades through the Pepeboost bot.", "inferred"),
}

#: What an unknown tag looks like, rather than a blank tooltip. GMGN adds
#: these over time, and a tag nobody has a definition for must read as
#: "look this up" rather than as "fine".
UNKNOWN = ("unknown", "neutral",
           "Not a tag with a definition here yet. GMGN adds these over time - "
           "worth looking up before it decides anything.", "none")


def describe(tag: str) -> dict:
    kind, verdict, text, source = TAGS.get((tag or "").strip().lower(), UNKNOWN)
    return {"tag": tag, "kind": kind, "verdict": verdict,
            "text": text, "source": source}


def split(tags: str) -> list[str]:
    return [t.strip().lower() for t in (tags or "").split(",") if t.strip()]


def worst(tags: str) -> str:
    """The most negative verdict among a wallet's tags.

    One `bad` tag outweighs any number of flattering ones. Being called smart
    money does not undo being called a sniper, and in this project it
    especially does not: the sniper's profit is real and the copy of it is
    not.
    """
    found = [describe(t)["verdict"] for t in split(tags)]
    if "bad" in found:
        return "bad"
    if "good" in found:
        return "good"
    return "neutral"


def disqualifying(tags: str) -> list[str]:
    """The tags that would refuse this wallet before it costs a call."""
    return [t for t in split(tags) if describe(t)["verdict"] == "bad"]


def glossary() -> dict[str, dict]:
    return {tag: describe(tag) for tag in TAGS}
