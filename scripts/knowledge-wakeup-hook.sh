#!/bin/bash
# knowledge-wakeup-hook.sh — SessionStart ACTUATION WIRE of the bstack
# self-improvement loop. Injects the loop's current error (worst leverage
# setpoint gap + its named corrective actuator, plus any not-closed / unsigned-
# reference warning) into the new session, so the next context starts by knowing
# its own top failure mode.
#
# Fast path: renders the cached snapshot the Stop hook wrote (leverage-state.json);
# recomputes only on a stale/missing cache. Never blocks (always exit 0).
#
# Replaces the historical `bookkeeping wakeup` call — a subcommand that never
# existed, so the SessionStart wire emitted 0 bytes every session. See
# leverage-sensor.py (the real sensor h) + doctor.sh §23 (the closure verdict).
set -uo pipefail

SELF_DIR="$(CDPATH='' cd -P -- "$(dirname -- "$0")" && pwd -P)" || exit 0
source "$SELF_DIR/lib/broomva-paths.sh" || exit 0
SENSOR="$SELF_DIR/leverage-sensor.py"
WORKSPACE="$(broomva_workspace_for --governed && printf '.')" || exit 0
WORKSPACE=${WORKSPACE%$'\n.'}  # preserve newlines in the directory name

# python3 -I, never bare python3 (BRO-2652): no script dir, cwd, PYTHONPATH or user
# site on sys.path, so a json.py beside the sensors or in the environment cannot
# replace a stdlib module and silently rewrite the brief. The sensors re-add the
# user site at the END of sys.path for PyYAML only. Tested by
# tests/hook-python-isolation.test.sh.
if [ -f "$SENSOR" ] && command -v python3 >/dev/null 2>&1; then
    python3 -I "$SENSOR" --workspace "$WORKSPACE" --brief --cached --no-store 2>/dev/null || true
fi

# BRO-1707: refresh the exogenous ship-signal (shadow) in the BACKGROUND — never blocks
# session start; throttled to once/5h (BRO-3955: it also carries m7, and an
# outward-empty m7 is only acted on while younger than 6 h, so the refresh must
# come round first); fails silent (gh may be offline/unauth). The main
# sensor merges the resulting .control/leverage-ship-state.json as a NON-actuating shadow
# metric (m6s) for calibration until BRO-1709 (enforced CICD gates) promotes it.
SHIP_SENSOR="$SELF_DIR/leverage-ship-sensor.py"
# No `gh` requirement: without it every repo reads as unreachable, but door
# receipts can still prove m7 = 1.0, and an empty window is never certified from
# a partial read (BRO-3955).
if [ -f "$SHIP_SENSOR" ] && command -v python3 >/dev/null 2>&1; then
    ( python3 -I "$SHIP_SENSOR" --workspace "$WORKSPACE" --throttle 18000 >/dev/null 2>&1 & ) || true
fi

# BRO-3955: refresh the host-wide fleet scan in the BACKGROUND — every Claude and
# Codex transcript on the machine (m6 by repo, agent wait time w1-w3). ~1 s per
# 7-day window, so it never runs on the Stop path; throttled to once/6h; fails
# silent. The main sensor merges .control/leverage-fleet-state.json when fresh.
FLEET_SENSOR="$SELF_DIR/leverage-fleet-sensor.py"
if [ -f "$FLEET_SENSOR" ] && command -v python3 >/dev/null 2>&1; then
    ( python3 -I "$FLEET_SENSOR" --workspace "$WORKSPACE" --throttle 21600 >/dev/null 2>&1 & ) || true
fi
exit 0
