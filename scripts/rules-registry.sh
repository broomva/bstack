#!/usr/bin/env bash
# rules-registry.sh — find the `correct` skill and run a command on the workspace.
#
# Usage: rules-registry.sh [init|status|check]
# The workspace is found as `bstack doctor` finds it (scripts/lib/resolve-workspace.sh:
# $BROOMVA_WORKSPACE, else the current directory when it holds .control/policy.yaml, else the
# configured workspace, else the current directory), so `bstack rules` and doctor's §34 report
# on the same workspace.
# init (the default, used by bootstrap phase 3.7) adds bstack's pack to a new
# registry and replays it. status compares the registry with the pack without
# starting hooks. check replays the registry as it is. The skill owns registry
# discovery, writes and replay.
#
# $BSTACK_CORRECT names the only correct.py to consider when set and nonempty.
# Otherwise the first usable copy under ~/.claude/skills/correct or
# ~/.agents/skills/correct is used. A usable copy mentions `--pack` in its text.
# For status it must also mention `correct.py status`.
#
# The skill's exit status is passed through. This wrapper exits 2 for invalid
# arguments and 127 when it cannot find a usable skill or python3.
set -uo pipefail
# With CDPATH set, `cd` prints the directory it chose, and the two lines below would take
# that for part of the path.
unset CDPATH

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BSTACK_REPO="$(cd "$SCRIPT_DIR/.." && pwd)"
if [ -f "$SCRIPT_DIR/lib/resolve-workspace.sh" ]; then
    # shellcheck source=scripts/lib/resolve-workspace.sh
    . "$SCRIPT_DIR/lib/resolve-workspace.sh"
    WORKSPACE="$(resolve_workspace)"
    # The resolver's last resort is the current directory itself. Run from inside a
    # repository (a subdirectory), the repository is the workspace, as the skill finds it.
    if [ -z "${BROOMVA_WORKSPACE:-}" ] && [ "$WORKSPACE" = "$PWD" ]; then
        WORKSPACE="$(git -C "$PWD" rev-parse --show-toplevel 2>/dev/null || printf '%s\n' "$PWD")"
    fi
else
    WORKSPACE="${BROOMVA_WORKSPACE:-$PWD}"
fi
PACK="$BSTACK_REPO/references/rules-pack.yaml"
INSTALL_HINT="npx skills add broomva/skills --skill correct -g"

mode="${1-init}"
if [ "$#" -gt 1 ] || [[ "$mode" != init && "$mode" != status && "$mode" != check ]]; then
    echo "rules-registry: expected [init|status|check]" >&2
    exit 2
fi

supports_mode() {
    grep -qF -- '--pack' "$1" 2>/dev/null &&
        { [ "$mode" != status ] || grep -qF -- 'correct.py status' "$1" 2>/dev/null; }
}

# Print the path of the first usable correct.py.
find_skill() {
    local candidate
    if [ -n "${BSTACK_CORRECT:-}" ]; then
        # A named copy is the only one considered: never a reason to fall back to another.
        candidate="$BSTACK_CORRECT"
        [ -f "$candidate" ] && [ -r "$candidate" ] && supports_mode "$candidate" || return 1
        printf '%s\n' "$candidate"
        return 0
    fi
    # No HOME (a bare service environment) means no installed skill to find.
    [ -n "${HOME:-}" ] || return 1
    # Two harnesses keep their own copy of the skill, and one can lag.
    for candidate in "$HOME/.claude/skills/correct/scripts/correct.py" \
                     "$HOME/.agents/skills/correct/scripts/correct.py"; do
        if [ -f "$candidate" ] && [ -r "$candidate" ] && supports_mode "$candidate"; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

if ! correct="$(find_skill)"; then
    if [ "$mode" = init ]; then
        if [ -n "${BSTACK_CORRECT:-}" ]; then
            echo "BSTACK_CORRECT names $BSTACK_CORRECT, which is not a readable copy of the correct skill with \`init --pack\`."
        else
            echo "no copy of the correct skill with \`init --pack\` was found, so no rule registry was written."
        fi
        echo "install or update it, then run bootstrap again: $INSTALL_HINT"
    else
        if [ -n "${BSTACK_CORRECT:-}" ]; then
            echo "BSTACK_CORRECT names $BSTACK_CORRECT, which is not a readable copy of the correct skill for $mode."
        else
            echo "no usable copy of the correct skill for $mode was found."
        fi
        echo "install or update it: $INSTALL_HINT"
    fi
    exit 127
fi

if ! command -v python3 >/dev/null 2>&1; then
    if [ "$mode" = init ]; then
        echo "python3 is not on PATH, so the correct skill cannot run and no rule registry was written."
    else
        echo "python3 is not on PATH, so the correct skill cannot run."
    fi
    exit 127
fi

args=("$mode" --root "$WORKSPACE")
if [ "$mode" != check ]; then
    args+=(--pack "$PACK")
fi
# -u: the skill's output is shown as it is written, whichever copy it is.
# -B: the correct skill writes no bytecode, and with -B neither does the interpreter's own startup.
exec python3 -I -B -u "$correct" "${args[@]}"
