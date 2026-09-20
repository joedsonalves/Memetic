"""The ladder: many entries in one token, each staking what the last returned.

This is the arithmetic the whole project rests on, so it is a module of its own
with nothing else in it and no I/O at all.

A ladder is a token's entries for one day. The first one stakes a percentage of
the bankroll; every one after it stakes **what the previous entry gave back**.
With 100 SOL and a 1% stake, ten entries that each gain 5% run 1.000 → 1.628,
and the same ten at −5% run 1.000 → 0.599. That asymmetry is the point: the
same percentage compounds harder upward than it destroys downward, which is
only worth anything if the losses actually stay small. The trailing stop is
what makes that true, and the fees are what threaten it.

**Fees are charged inside the ladder, not around it.** At a 5% target, gas and
slippage are a large fraction of the result, and a compounding model that
leaves them out is a model that always works. Every rung records what it paid.

**A ladder can stop itself.** Falling below `floor_pct` of its starting stake
ends it. Compounding downward forever is how a bankroll dies without any single
trade looking like the problem.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: A rung's outcome, as a multiple of what it staked. 1.05 is +5%.
Multiple = float


@dataclass
class Rung:
    """One entry and its result."""
    index: int
    stake: float
    result: float | None = None      # what came back, after fees
    fees: float = 0.0
    reason: str = ""                 # why it closed

    @property
    def closed(self) -> bool:
        return self.result is not None

    @property
    def pnl(self) -> float:
        return (self.result - self.stake) if self.result is not None else 0.0

    @property
    def multiple(self) -> float | None:
        if self.result is None or not self.stake:
            return None
        return self.result / self.stake


@dataclass
class Ladder:
    """A token's entries for one day.

    `stake` is what the *next* entry would commit - the whole state of the
    compounding is that one number, which is why it is worth keeping explicit
    rather than deriving it from the history every time.
    """
    token: str
    opening_stake: float
    max_rungs: int = 15
    floor_pct: float = 25.0          # stop if the ladder falls this far
    max_stake: float = 0.0           # 0 = no ceiling on a single rung
    rungs: list[Rung] = field(default_factory=list)
    stopped: str = ""                # why the ladder ended, '' while it runs

    # --- state ----------------------------------------------------------

    @property
    def next_stake(self) -> float:
        """What the next entry commits.

        The opening stake for the first rung; after that, whatever the last
        closed rung returned. An open rung means there is nothing to compound
        yet - the ladder waits rather than guessing.
        """
        closed = [r for r in self.rungs if r.closed]
        base = closed[-1].result if closed else self.opening_stake
        if self.max_stake:
            base = min(base, self.max_stake)
        return round(base, 9)

    @property
    def open_rung(self) -> Rung | None:
        for rung in self.rungs:
            if not rung.closed:
                return rung
        return None

    @property
    def realized(self) -> float:
        return sum(r.pnl for r in self.rungs if r.closed)

    @property
    def fees_paid(self) -> float:
        return sum(r.fees for r in self.rungs)

    @property
    def rungs_closed(self) -> int:
        return sum(1 for r in self.rungs if r.closed)

    @property
    def running(self) -> bool:
        return not self.stopped

    def why_not(self) -> str:
        """Why another entry cannot be opened. '' means it can."""
        if self.stopped:
            return self.stopped
        if self.open_rung:
            return "a rung is still open"
        if self.max_rungs and self.rungs_closed >= self.max_rungs:
            return f"all {self.max_rungs} rungs used"
        if self.next_stake <= 0:
            return "nothing left to stake"
        if self.floor_pct and self.opening_stake:
            floor = self.opening_stake * self.floor_pct / 100
            if self.next_stake < floor:
                return (f"the ladder fell to {self.next_stake:.6g} of "
                        f"{self.opening_stake:.6g} - below the "
                        f"{self.floor_pct:g}% floor")
        return ""

    # --- moving it ------------------------------------------------------

    def open(self) -> Rung:
        """Commit the next entry. Raises if the ladder says it cannot."""
        blocked = self.why_not()
        if blocked:
            raise ValueError(blocked)
        rung = Rung(index=len(self.rungs) + 1, stake=self.next_stake)
        self.rungs.append(rung)
        return rung

    def close(self, *, returned: float, fees: float = 0.0,
              reason: str = "") -> Rung:
        """Settle the open rung with what actually came back.

        `returned` is net of what was sold for; `fees` is subtracted from it,
        because the next rung stakes what is genuinely in hand and not what the
        price implied.
        """
        rung = self.open_rung
        if rung is None:
            raise ValueError("no open rung to close")
        rung.result = max(0.0, round(returned - fees, 9))
        rung.fees = fees
        rung.reason = reason
        blocked = self.why_not()
        if blocked and blocked != "a rung is still open":
            self.stopped = blocked
        return rung

    def close_at(self, multiple: Multiple, fee_pct: float = 0.0,
                 reason: str = "") -> Rung:
        """Settle the open rung at a multiple of its stake.

        The convenience the rest of the bot uses: a trailing stop that fired at
        +5% is `close_at(1.05)`. `fee_pct` is charged on the stake, which is
        where gas and slippage actually land.
        """
        rung = self.open_rung
        if rung is None:
            raise ValueError("no open rung to close")
        return self.close(returned=rung.stake * multiple,
                          fees=rung.stake * fee_pct / 100, reason=reason)


def project(opening: float, rungs: int, multiple: Multiple,
            fee_pct: float = 0.0) -> list[float]:
    """What a ladder would become, rung by rung. For the dashboard and for me.

    No trading, no state - just the compounding made visible, so the difference
    between a 5% gain ten times and a 50% gain once is on screen rather than in
    my head.
    """
    values = [opening]
    stake = opening
    for _ in range(max(0, rungs)):
        stake = stake * multiple - stake * fee_pct / 100
        values.append(round(stake, 9))
    return values
