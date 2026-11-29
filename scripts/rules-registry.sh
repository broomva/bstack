#!/usr/bin/env bash
# rules-registry.sh — find the `correct` skill and run a command on the workspace.
#
# Usage: rules-registry.sh [init|status|check]
# The workspace is chosen by select_workspace below (doctor's resolver, scripts/lib/resolve-workspace.sh:
# $BROOMVA_WORKSPACE, else the current directory when it holds a policy file, else the
# configured workspace, else the current directory), so `bstack rules` reads the workspace
# doctor audits.
# init writes, and only into the workspace $BROOMVA_WORKSPACE names: bootstrap (phase 3.7)
# names it, and `bstack rules` has no init.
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

case "${BSTACK_CORRECT:-}" in
    *$'\n'*)
        echo "bstack rules: BSTACK_CORRECT must not hold a newline. Nothing was run." >&2
        exit 2 ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BSTACK_REPO="$(cd "$SCRIPT_DIR/.." && pwd)"

refuse() { echo "bstack rules: $1 Nothing was run." >&2; exit 2; }

# select_workspace: set WORKSPACE to the one directory that was meant, or refuse.
# Meant: $BROOMVA_WORKSPACE as given; else what doctor's resolver finds (the current directory
# when it holds a policy file, else the configured workspace, else the current directory). A
# configured workspace is taken only when the config file's line reads back whole (the config
# reader keeps its first word). A spelling that cannot mean one place (a newline, a leading ~)
# is refused. The skill gets the physical path of the directory meant, captured exactly.
select_workspace() {
    local meant how cfg raw
    if [ -n "${BROOMVA_WORKSPACE:-}" ]; then
        meant="$BROOMVA_WORKSPACE"; how="BROOMVA_WORKSPACE"
    elif [ -f "$SCRIPT_DIR/lib/resolve-workspace.sh" ]; then
        # shellcheck source=scripts/lib/resolve-workspace.sh
        . "$SCRIPT_DIR/lib/resolve-workspace.sh"
        meant="$(resolve_workspace; printf .)"; meant="${meant%.}"; meant="${meant%$'\n'}"
        how="the workspace found here"
        if [ "$meant" != "$PWD" ]; then
            how="the configured workspace"
            cfg="${BSTACK_STATE_DIR:-${HOME:-}/.bstack}/config.yaml"
            raw="$(sed -n 's/^workspace:[[:space:]]*//p' "$cfg" 2>/dev/null | tail -n 1; printf .)"
            raw="${raw%.}"; raw="${raw%$'\n'}"
            [ "$raw" = "$meant" ] || refuse "the configured workspace in $cfg does not read back whole (the config reader keeps its first word); name it in BROOMVA_WORKSPACE."
        fi
    else
        meant="$PWD"; how="the current directory"
    fi
    case "$meant" in
        *$'\n'*|'~'*) refuse "$how holds a newline or begins with ~; name the workspace by its absolute path." ;;
    esac
    WORKSPACE="$(cd -P -- "$meant" 2>/dev/null && pwd -P && printf .)" || WORKSPACE=""
    WORKSPACE="${WORKSPACE%.}"; WORKSPACE="${WORKSPACE%$'\n'}"
    case "$WORKSPACE" in
        ""|*$'\n'*) refuse "$how ($meant) is not a directory that can be named exactly." ;;
    esac
}
select_workspace
PACK="$BSTACK_REPO/references/rules-pack.yaml"
INSTALL_HINT="npx skills add broomva/skills --skill correct -g"

mode="${1-init}"
if [ "$#" -gt 1 ] || [[ "$mode" != init && "$mode" != status && "$mode" != check ]]; then
    echo "rules-registry: expected [init|status|check]" >&2
    exit 2
fi

if [ "$mode" = init ] && [ -z "${BROOMVA_WORKSPACE:-}" ]; then
    echo "rules-registry: init writes only into the workspace BROOMVA_WORKSPACE names (bootstrap names it). Nothing was run." >&2
    exit 2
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
rc=0
python3 -I -B -u -- "$correct" "${args[@]}" || rc=$?
case "$rc" in
    0|1|3) ;;  # the skill's own report says what happened
    2) [ "$mode" = init ] || echo "bstack rules: a registry is written by bstack bootstrap <workspace>." >&2 ;;
    *) echo "rules-registry: the correct skill exited $rc." >&2 ;;
esac
exit "$rc"
