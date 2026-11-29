#!/usr/bin/env bash
# bstack/scripts/conversation-bridge-hook.sh — P1 Conversation Bridge (Stop hook).
#
# Captures the session to the workspace knowledge graph. SHIPPED by bstack and
# DEPLOYED into each workspace by `bstack bootstrap`. Self-contained + graceful:
#   - if a richer bridge (scripts/conversation-history.py) is present, run it;
#   - otherwise write a minimal session stamp to docs/conversations/ so a fresh
#     workspace still captures something.
# Non-blocking, cooldown-throttled, always exit 0.
#
# P6 CATALOG REFRESH is part of this chain (0.37.2, BRO-2021). It used to be a
# second Stop hook, scripts/knowledge-catalog-refresh-hook.sh — retired because
# it resolved bookkeeping.py WORKSPACE-relative while bookkeeping installs
# GLOBALLY (npx skills add -g → ~/.claude/skills, ~/.agents/skills), making it a
# silent no-op by construction on every workspace that did not vendor bookkeeping
# in-tree. Two Stop hooks with two cooldowns for one dependency chain was also
# one too many: the catalog must be regenerated AFTER the session is captured, so
# it belongs in this background chain, sequenced, not racing it.
#
# Claude Code Stop protocol: stdin { "transcript_path", "session_id", ... }.

set -uo pipefail

SELF_DIR="$(CDPATH='' cd -P -- "$(dirname -- "$0")" && pwd -P)" || exit 0
REPO_ROOT="$(python3 -I "$SELF_DIR/broomva_paths.py" workspace-for -- "${CLAUDE_PROJECT_DIR:-}" && printf '.')" || exit 0
REPO_ROOT=${REPO_ROOT%$'\n.'}
COOLDOWN="${BSTACK_BRIDGE_COOLDOWN:-120}"

# Read the payload BEFORE the cooldown, because the stamp is keyed on the event
# and stdin can only be consumed once.
INPUT="$(cat 2>/dev/null || echo '{}')"

# ONE STAMP PER EVENT. A single shared stamp made the throttle first-come across
# DIFFERENT events: Stop, SubagentStop and PreCompact all fire within seconds of
# each other, so whichever arrived first silently suppressed the rest. Measured
# on a workspace that wired SubagentStop -- a subagent finishing displaced the
# session's own Stop receipt, which is P1's primary artifact and the record
# doctor reads to decide the loop is live. The event that mattered least won on
# timing alone, and because the hook exits 0 at the throttle it left no trace,
# which reads exactly like "the hook never fired".
#
# Keyed per event the throttle keeps its actual purpose -- one record per event
# type per window, which is what it was protecting against -- while letting a
# session record both its subagent completions and its own stop. sed rather than
# python3 so the throttle stays a couple of syscalls; the character class is
# POSIX because BSD sed has no \s.
EVENT="$(printf '%s' "$INPUT" | sed -n 's/.*"hook_event_name"[[:space:]]*:[[:space:]]*"\([A-Za-z]*\)".*/\1/p' | head -1)"
case "$EVENT" in ''|*[!A-Za-z]*) EVENT="Stop" ;; esac
STAMP="${HOME}/.cache/bstack-bridge-stamp-${EVENT}"

# cooldown
now=$(date +%s)
if [ -f "$STAMP" ]; then
  if [ "$(uname)" = "Darwin" ]; then last=$(stat -f %m "$STAMP" 2>/dev/null || echo 0); else last=$(stat -c %Y "$STAMP" 2>/dev/null || echo 0); fi
  [ $((now - last)) -lt "$COOLDOWN" ] && exit 0
fi
mkdir -p "$(dirname "$STAMP")"; touch "$STAMP"

# P6 catalog generator, from the GLOBAL install dirs `npx skills add -g` writes
# to. Empty when bookkeeping is not installed: the chain then simply skips the
# step (never an error). NOT from "$REPO_ROOT/skills/...": that is the session's
# own repo, where a NEW file matches no merge-gate rule, so resolving a script
# there would run whatever a merged PR added (BRO-2652 P20 r1).
BOOKKEEPING=""
for _bk in "$HOME/.claude/skills/bookkeeping/scripts/bookkeeping.py" \
           "$HOME/.agents/skills/bookkeeping/scripts/bookkeeping.py"; do
  [ -f "$_bk" ] && { BOOKKEEPING="$_bk"; break; }
done

# Prefer a richer bridge if the workspace ships one. The catalog refresh runs
# AFTER it in the same background subshell — the index must see the session the
# bridge just wrote, so this is a sequence, not two racing hooks.
BRIDGE="$REPO_ROOT/scripts/conversation-history.py"
if [ -f "$BRIDGE" ] && command -v python3 >/dev/null 2>&1; then
  (
    CDPATH='' cd -- "$REPO_ROOT" || exit 0
    # -I (BRO-2652): $BRIDGE's own directory is the workspace's scripts/, where a
    # NEW json.py matches no merge-gate rule even though editing the script would.
    # bookkeeping below stays unisolated: see tests/hook_python_sites.py.
    python3 -I "$BRIDGE" >/dev/null 2>&1
    [ -n "$BOOKKEEPING" ] && python3 "$BOOKKEEPING" index >/dev/null 2>&1
    exit 0
  ) &
  disown 2>/dev/null || true
  exit 0
fi

# Minimal fallback: append a session stamp to docs/conversations/Conversations.md
# (INPUT was already read above -- stdin cannot be consumed twice.)
CONV_DIR="$REPO_ROOT/docs/conversations"
mkdir -p "$CONV_DIR" 2>/dev/null || exit 0
# python3 -I (BRO-2652): cwd is the session's repo; a bare python3 - would put it
# first on sys.path, so a committed json.py or time.py would run here.
if command -v python3 >/dev/null 2>&1; then
  python3 -I - "$INPUT" "$CONV_DIR/Conversations.md" <<'PYEOF' 2>/dev/null || true
import sys, json, time
raw = sys.argv[1] if len(sys.argv) > 1 else "{}"
out = sys.argv[2]
try:
    data = json.loads(raw)
except Exception:
    data = {}
sid = data.get("session_id", "unknown")
ts = time.strftime("%Y-%m-%d %H:%M:%S")
with open(out, "a") as f:
    f.write(f"- {ts} — session {sid} (bstack minimal bridge; install knowledge-graph-memory for full capture)\n")
PYEOF
fi

# Same catalog refresh on the minimal-bridge path — the capability must not
# depend on which bridge the workspace happens to ship.
if [ -n "$BOOKKEEPING" ] && command -v python3 >/dev/null 2>&1; then
  ( cd "$REPO_ROOT" && python3 "$BOOKKEEPING" index >/dev/null 2>&1 ) &
  disown 2>/dev/null || true
fi
exit 0
