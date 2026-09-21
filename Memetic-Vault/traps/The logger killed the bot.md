---
tags: [trap, runtime, both-projects]
date: 2026-09-20
---

# The logger killed the bot

## What happened

The runner died silently. No traceback in the log — because the log was the
thing that died.

## The cause

A memecoin ticker contained an emoji. The Windows console encodes in cp1252.
`print` raised `UnicodeEncodeError`. The cycle's `except Exception` caught it
and called `log()` to report the failure — which raised the **same error
again**, this time outside any guard, killing the process.

**The safety net was the failure.**

## The fix, applied to both projects

1. `sys.stdout` and `sys.stderr` reconfigured to UTF-8 with `errors="replace"`
   at import time — the real fix
2. `log()` guarded anyway: an unprintable line is degraded to ASCII rather
   than dropped, and any other exception is swallowed
3. the loop's own handler made non-raising

## The rule

**A logger that can take down a trading bot is worse than no logger.** Any
code path that runs inside an exception handler must itself be incapable of
raising.

## Where else this bites

Every `subprocess` call needs `encoding="utf-8", errors="replace"`. The same
emoji crashed `gmgn-cli` output parsing in MemeSol.
