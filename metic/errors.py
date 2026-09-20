"""The errors, so nothing fails silently into a zero.

The rule: a call that did not succeed must never be indistinguishable from a
call that succeeded and found nothing. A token whose liquidity could not be
read is not a token with no liquidity, and the difference decides whether money
goes into it.
"""

from __future__ import annotations


class MeticError(Exception):
    """Base for everything this project raises on purpose."""


class NotConfigured(MeticError):
    """`gmgn-cli` is missing, or its API key was never applied."""


class CliFailed(MeticError):
    """`gmgn-cli` ran and returned a failure."""

    def __init__(self, command: str, code: int, stderr: str) -> None:
        super().__init__(f"{command} exited {code}: {stderr.strip()[:500]}")
        self.command = command
        self.code = code
        self.stderr = stderr


class BadResponse(MeticError):
    """The call succeeded but the payload was not what the caller needs."""


class RateLimited(MeticError):
    """429. `reset_at` is when it is worth trying again - not before."""

    def __init__(self, message: str, reset_at: int | None = None) -> None:
        super().__init__(message)
        self.reset_at = reset_at


class TradingRefused(MeticError):
    """A local guard stopped a trade before any call went out."""
