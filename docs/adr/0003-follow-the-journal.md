# 3. Follow the journal, instead of polling or OnFailure hooks

**Status:** Accepted  
**Date:** 2026-12-19

## Context

Dhanvantari has to notice a unit failing, a crash loop, a coredump and a new error in any tool's log, as they happen, on a laptop where the rule is "fast, and zero waste: no polling, no idle wakeups". Three ways were weighed:

- **Polling** (`systemctl --failed`, `journalctl --since` every minute): wakes the CPU all day for nothing, and misses a unit that fails and restarts between two polls. That is how one of our services failed 118 times in two hours unnoticed: `Restart=` brought it back each time, so it was never "failed" when anyone looked.
- **`OnFailure=` on every unit**: needs a drop-in on every unit (user and system, the system ones as root), starts a process per failure, and sees nothing that isn't a unit failure (a new error line, a coredump of a process outside a unit).
- **Following the journal**: every one of these already goes to the journal. Tested on systemd 262: systemd logs `Failed with result` (and fires `OnFailure`) on every failed run, even when `Restart=` restarts it at once, so counting those lines finds crash loops reliably.

## Decision

`dhanvantari watch` runs one `journalctl --follow --output=json` over every journal the user may read (without `--user`, it merges the system and user journals), matching `PRIORITY=0..3` or systemd's unit-failure (`d9b373ed…`) and coredump (`fc2e22bc…`) message ids, which are warnings. It reads with a blocking `select()`: the only timeout is a pending batch's 30 seconds. On restart it resumes after the last cursor it read if that's at most 15 minutes old.

A crash loop is 3 failures of one unit within 10 minutes. An error is keyed on (tool, signature), the signature being the first line with numbers, hex, ids and paths taken out; the tool is the user unit, else the unit, else `SYSLOG_IDENTIFIER`. Each is told once and then quiet for 6 hours; a crash loop escalates once.

The periodic sweep (a oneshot on a timer, every 6 hours) covers what the journal doesn't say: disk, Docker, caches, memory, drift. It counts each tool's errors and warnings incrementally with `journalctl --cursor-file`.

## Consequences

- Zero wakeups while nothing happens; a failure is seen within milliseconds of being logged.
- Reading system units' lines needs the `systemd-journal` (or `wheel`) group; without it Dhanvantari sees only the user's own units, and `doctor` says so.
- Findings from the watcher expire by time when they're read (an hour after a unit's last failure, a day for a new error), so nothing has to wake up to clear them; the bar is refreshed by the next change.
