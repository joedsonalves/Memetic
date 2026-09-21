"""Reasons to stop trading a token that have nothing to do with its price.

The trailing stop handles a token going down. These handle a token going
*wrong*, which is a different problem and invisible to a price feed until it is
too late.

Liquidity is the one that matters most and the one a day trader feels last. A
position is only worth what somebody will pay for it, and a token whose pool
has drained does not show that on the chart - it shows it at the moment the
stop tries to execute and finds nobody on the other side. By then the loss is
not 5%, it is whatever is left.

So liquidity is checked **before every entry, not once at the start**. A token
that cleared $20k an hour ago is not a token that clears it now, and on this
chain an hour is a long time.

Two thresholds, deliberately different:

- **The entry floor** - what a token needs to be worth starting a ladder in.
- **The abandon floor**, lower - what a token has to fall *below* for the
  ladder to be given up entirely. Making them the same number means a token
  hovering at the boundary gets abandoned and re-entered repeatedly, which is
  the sort of behaviour that looks like a bug for weeks before anyone notices.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Floor:
    """What a token has to be before any of my money goes into it."""
    min_liquidity_usd: float = 8_000.0
    #: The useful half of the range is the LOW half, which took two months to
    #: believe. Above $60k a token reached +50% only 2% of the time: by then
    #: the move that was worth trading has already happened and what is left
    #: is a large, slow token. 0 = no ceiling.
    max_liquidity_usd: float = 60_000.0
    min_market_cap_usd: float = 0.0
    min_age_min: float = 0.0
    #: Below this the ladder is abandoned rather than paused. Expressed as a
    #: share of the entry floor so the two move together when one is tuned.
    abandon_at_pct: float = 50.0

    @property
    def abandon_liquidity_usd(self) -> float:
        return self.min_liquidity_usd * self.abandon_at_pct / 100


@dataclass(frozen=True)
class Verdict:
    """What to do about a token right now.

    `code` and `detail` are separate, and the reason is worth stating because
    the first version got it wrong. The detail carries the numbers - "liquidity
    $4,737 is below the abandon line" - which is what I want to read about one
    token. The code is stable - `liquidity_drained` - which is what makes "how
    many did that floor cost me" a GROUP BY rather than a hundred rows
    differing only in a dollar figure.
    """
    ok: bool
    detail: str = ""
    abandon: bool = False       # not merely "not now" but "not again"
    code: str = ""

    @property
    def reason(self) -> str:
        return self.detail

    def __bool__(self) -> bool:
        return self.ok


def check_entry(token: dict, floor: Floor) -> Verdict:
    """Is this token worth an entry at this moment?

    `token` is whatever the screener recorded: liquidity, market cap, age in
    minutes, and the safety fields. Anything missing is treated as unknown, and
    unknown never passes - a token that cannot be measured is a token whose
    exit cannot be priced either.
    """
    liquidity = token.get("liquidity")
    if liquidity is None:
        return Verdict(False, "liquidity unknown", code="liquidity_unknown")
    liquidity = float(liquidity)

    if liquidity < floor.abandon_liquidity_usd:
        return Verdict(
            False,
            f"liquidity ${liquidity:,.0f} is below the abandon line "
            f"${floor.abandon_liquidity_usd:,.0f} - the pool has drained",
            abandon=True, code="liquidity_drained")

    if floor.min_liquidity_usd and liquidity < floor.min_liquidity_usd:
        return Verdict(False, f"liquidity ${liquidity:,.0f} < "
                              f"${floor.min_liquidity_usd:,.0f}",
                       code="liquidity_thin")

    if floor.max_liquidity_usd and liquidity > floor.max_liquidity_usd:
        return Verdict(False, f"liquidity ${liquidity:,.0f} > "
                              f"${floor.max_liquidity_usd:,.0f} - the move has "
                              f"already happened", code="liquidity_deep")

    market_cap = token.get("market_cap")
    if floor.min_market_cap_usd:
        if market_cap is None:
            return Verdict(False, "market cap unknown", code="market_cap_unknown")
        if float(market_cap) < floor.min_market_cap_usd:
            return Verdict(False, f"market cap ${float(market_cap):,.0f} < "
                                  f"${floor.min_market_cap_usd:,.0f}",
                           code="market_cap_small")

    age_min = token.get("age_min")
    if floor.min_age_min:
        if age_min is None:
            return Verdict(False, "age unknown", code="age_unknown")
        if float(age_min) < floor.min_age_min:
            return Verdict(False, f"{float(age_min):.1f} min old, floor "
                                  f"{floor.min_age_min:g} min", code="too_young")

    honeypot = token.get("is_honeypot")
    if honeypot in (True, 1, "1", "true"):
        return Verdict(False, "honeypot", abandon=True, code="honeypot")

    return Verdict(True, "ok", code="ok")


def check_open_ladder(token: dict, floor: Floor) -> Verdict:
    """Should a ladder already running in this token keep running?

    Looser than the entry check on purpose. A ladder that is already going does
    not need the token to still be *attractive* - it needs the token to still
    be **sellable**. Abandoning a running ladder because the market cap slipped
    under an arbitrary line would be throwing away a position over a number
    that has nothing to do with getting out of it.
    """
    liquidity = token.get("liquidity")
    if liquidity is None:
        return Verdict(True, "liquidity unknown - holding, not abandoning",
                       code="liquidity_unknown")
    liquidity = float(liquidity)

    if liquidity < floor.abandon_liquidity_usd:
        return Verdict(
            False,
            f"liquidity fell to ${liquidity:,.0f}, below the abandon line "
            f"${floor.abandon_liquidity_usd:,.0f} - no more entries here",
            abandon=True, code="liquidity_drained")

    if floor.min_liquidity_usd and liquidity < floor.min_liquidity_usd:
        return Verdict(False, f"liquidity ${liquidity:,.0f} has slipped under "
                              f"the entry floor - pausing, not abandoning",
                       code="liquidity_thin")

    return Verdict(True, "ok", code="ok")
