#!/usr/bin/env bash
# rules-registry.sh — find the `correct` skill and run a command on the workspace.
#
# Usage: rules-registry.sh [init|status|check]
# The workspace is found as `bstack doctor` finds it (scripts/lib/resolve-workspace.sh:
# $BROOMVA_WORKSPACE, else the current directory when it holds a policy file, else the
# configured workspace, else the current directory), so `bstack rules` and doctor's §34
# report on the same workspace.
# init writes. Unless $BROOMVA_WORKSPACE names the workspace (bootstrap names it), init
# runs only from the top level of a git repository, and only when that top level is the
# workspace found (it then gets that checked path); otherwise it refuses before the skill starts and writes nothing. A configured
# workspace is a default for reading, not leave to write into it from another checkout.
# init (the default, used by bootstrap phase 3.7) adds bstack's pack to a new
# registry and replays it. status compares the registry with the pack without
# starting hooks. check replays the registry as it is. The skill owns registry
# discovery, writes and replay.
#
# $BSTACK_CORRECT names the only correct.py to consider when set and nonempty.
# Otherwise the first usable copy under ~/.claude/skills/correct or
# ~/.agents/skills/correct is used. A usable copy mentions `--pack` in its text.
# For status it must also mention `correct.py status`. That text check tells an old copy
# from a new one; it is not a trust check. The copy found runs as the user's own code, with
# the user's environment, under the first python3 on PATH.
#
# The skill's exit status is passed through. This wrapper exits 2 for invalid
# arguments and 127 when it cannot find a usable skill or python3.
set -uo pipefail
# With CDPATH set, `cd` prints the directory it chose, and the two lines below would take
# that for part of the path.
unset CDPATH
# The caller's GIT_DIR / GIT_WORK_TREE (set inside git hooks and rebase --exec) would make git
# here, and in the skill, describe another repository than the one named or stood in.
unset GIT_DIR GIT_WORK_TREE

# A name passed on to the skill must mean one place. A newline cannot cross a command
# substitution intact (the skill's own git reads drop it), and the skill expands a leading ~.
case "${BROOMVA_WORKSPACE:-}" in
    *$'\n'*|'~'*)
        echo "bstack rules: BROOMVA_WORKSPACE must not begin with ~ or hold a newline; name the workspace by its absolute path. Nothing was run." >&2
        exit 2 ;;
esac
case "${BSTACK_CORRECT:-}" in
    *$'\n'*)
        echo "bstack rules: BSTACK_CORRECT must not hold a newline. Nothing was run." >&2
        exit 2 ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BSTACK_REPO="$(cd "$SCRIPT_DIR/.." && pwd)"
if [ -n "${BROOMVA_WORKSPACE:-}" ]; then
    # Named: used as given, never through a command substitution.
    WORKSPACE="$BROOMVA_WORKSPACE"
elif [ -f "$SCRIPT_DIR/lib/resolve-workspace.sh" ]; then
    # shellcheck source=scripts/lib/resolve-workspace.sh
    . "$SCRIPT_DIR/lib/resolve-workspace.sh"
    WORKSPACE="$(resolve_workspace)"
else
    WORKSPACE="$PWD"
fi
PACK="$BSTACK_REPO/references/rules-pack.yaml"
INSTALL_HINT="npx skills add broomva/skills --skill correct -g"

mode="${1-init}"
if [ "$#" -gt 1 ] || [[ "$mode" != init && "$mode" != status && "$mode" != check ]]; then
    echo "rules-registry: expected [init|status|check]" >&2
    exit 2
fi

if [ "$mode" = init ] && [ -z "${BROOMVA_WORKSPACE:-}" ]; then
    # The caller's own repository and the caller's own directory. A name holding a newline cannot cross a command substitution
    # intact, so it is not compared.
    top="$(command git -C "$PWD" rev-parse --show-toplevel 2>/dev/null && printf .)" || top=""
    top="${top%.}"; top="${top%$'\n'}"
    cwd="$(pwd -P && printf .)" || cwd=""
    cwd="${cwd%.}"; cwd="${cwd%$'\n'}"
    here=""
    case "$top$cwd" in
        *$'\n'*) ;;
        *) [ -n "$top" ] && here="$(cd -P -- "$top" 2>/dev/null && pwd -P)" || here="" ;;
    esac
    there="$(cd -P -- "$WORKSPACE" 2>/dev/null && pwd -P)" || there=""
    if [ -z "$here" ] || [ "$here" != "$cwd" ] || [ "$here" != "$there" ]; then
        echo "bstack rules init: writes only into the git repository it is run in, from that repository's top level, or into the workspace BROOMVA_WORKSPACE names. Nothing was written." >&2
        if [ -n "$here" ] && [ "$here" = "$cwd" ]; then
            echo "  This is the top level of $here, but the workspace found is $WORKSPACE (this repository holds no policy file, so the configured workspace was taken)." >&2
            echo "  To set up this repository: BROOMVA_WORKSPACE=\"\$PWD\" bstack rules init" >&2
        else
            echo "  The repository here is ${top:-none}; the workspace found is $WORKSPACE." >&2
            echo "  Run it from the top level of the repository to set up, or name it: BROOMVA_WORKSPACE=<path> bstack rules init" >&2
        fi
        exit 2
    fi
    WORKSPACE="$here"
fi

supports_mode() {
    grep -qF -- '--pack' "$1" 2>/dev/null &&
        { [ "$mode" != status ] || grep -qF -- 'correct.py status' "$1" 2>/dev/null; }
}

# Set correct to the first usable correct.py (in this shell: the path checked is the path run).
correct=""
find_skill() {
    local candidate
    if [ -n "${BSTACK_CORRECT:-}" ]; then
        # A named copy is the only one considered: never a reason to fall back to another.
        candidate="$BSTACK_CORRECT"
        [ -f "$candidate" ] && [ -r "$candidate" ] && supports_mode "$candidate" || return 1
        correct="$candidate"
        return 0
    fi
    # No HOME (a bare service environment) means no installed skill to find.
    [ -n "${HOME:-}" ] || return 1
    # Two harnesses keep their own copy of the skill, and one can lag.
    for candidate in "$HOME/.claude/skills/correct/scripts/correct.py" \
                     "$HOME/.agents/skills/correct/scripts/correct.py"; do
        if [ -f "$candidate" ] && [ -r "$candidate" ] && supports_mode "$candidate"; then
            correct="$candidate"
            return 0
        fi
    done
    return 1
}

if ! find_skill; then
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
exec python3 -I -B -u -- "$correct" "${args[@]}"
