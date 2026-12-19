# 4. Every fix goes through the user's approval

**Status:** Accepted  
**Date:** 2026-12-19

## Context

Most of what Dhanvantari finds has an obvious fix: prune Docker's images, trim pacman's cache, restart a failed unit. Doing it automatically would be convenient, and wrong: a pruned image may be one you need offline tomorrow, a Docker volume holds a database, a stopped unit may be stopped on purpose. The user decided: never clean or fix anything automatically.

## Decision

A finding's fix is data: why, and the exact commands, each `as` the user or root. `dhanvantari fix ID` (the CLI, a notification's Fix button, the panel's `Enter`, the MCP `fix` tool) sends them to [dvarapala](https://github.com/Theyashsawarkar/dvarapala), which shows them in its approval window; the user ticks what may run, root ones need their password, and only those run. The panel asks once more before opening dvarapala. Some findings have no fix at all and are only reported: Docker volumes (they hold data), memory pressure, a duplicate daemon.

## Consequences

- Nothing on the machine changes without the user seeing the exact command first.
- An AI agent using `dhanvantari mcp` can propose fixes but never apply them on its own.
- Without dvarapala, fixes don't run; `doctor` reports it as missing.
