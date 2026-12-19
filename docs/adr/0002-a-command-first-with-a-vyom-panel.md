# 2. A command first, with a Vyom panel

**Status:** Accepted  
**Date:** 2026-12-19

## Context

A health tracker has to run when no panel is open, at login, from a timer, from a notification's button and from an AI agent. Vayu's rule for tools is "a tool first, when it can be one": a command anyone can install, with the host integration as one way to use it.

## Decision

Dhanvantari is its own repository with a standard-library command (`bin/dhanvantari`: status, check, watch, logs, fix, ignore, bar, doctor, install, mcp) and a Vyom panel in the same package. The core modules never import Vyom or GTK; `dhanvantari/__init__.py` loads the panel (`dhanvantari/panel.py`) only when Vyom asks for `Plugin`. Everything shares one state folder, `~/.local/state/dhanvantari/`, written atomically under a lock.

## Consequences

- It works on any systemd desktop without Vyom or Vayu; the panel is a bonus.
- The panel only reads state and runs the command for anything slow (a sweep, a fix), so the resident Vyom process stays small and never blocks.
- kosha installs it as a `vyom-tool` and runs `bin/dhanvantari install` for the units.
