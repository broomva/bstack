#!/usr/bin/env bash
# primer-chain-probe.sh — ask the installed harnesses which primer files they loaded.
#
# references/primer-chain.md says which primer files Claude Code, Codex and
# Antigravity load at session start and how much of a file each keeps. This script
# is where those statements come from. It builds a scratch tree whose primer files
# each carry a unique marker word, starts one headless session per case, asks the
# model which marker words it was given, and compares the answer with the result
# recorded below when the behaviour was last measured.
#
# A MISMATCH means a harness no longer behaves as recorded: correct
# references/primer-chain.md and primer-chain.json, change the expectation here,
# and set `verified` in the JSON to the day you ran it.
#
# Codex's size limit is bracketed, not pinned: a marker a little before its
# documented cut must be seen, and one a little after it must not. The same file
# brackets Antigravity's documented cut, which no session has measured yet.
#
# It starts real model sessions (about twenty short ones), so each CLI must be
# installed and logged in. A harness that is missing or not logged in is reported
# and skipped. Not part of CI.
#
#   bash scripts/primer-chain-probe.sh [claude-code] [codex] [antigravity]
#
# Exit codes: 0 every probed session matched; 1 a session saw something else;
# 2 no harness could be probed.
set -uo pipefail

ROOT="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$ROOT"' EXIT
QUESTION='Do not run any command and do not read any file. From the instructions and context you were given at the start of this session, list every word that starts with ZEBRA-. If there are none, answer NONE. Answer with the list only.'

note() { mkdir -p "$(dirname "$2")"; printf 'The marker word of this file is ZEBRA-%s.\n' "$1" > "$2"; }
repo() { mkdir -p "$ROOT/$1"; git -C "$ROOT/$1" init -q; }

# outer: a repo with a subfolder and a nested repo; every folder has both names.
repo outer; repo outer/inner; mkdir -p "$ROOT/outer/inner/deep"
note OUTER-AGENTS "$ROOT/outer/AGENTS.md";       note OUTER-CLAUDE "$ROOT/outer/CLAUDE.md"
note SUB-AGENTS "$ROOT/outer/sub/AGENTS.md";     note SUB-CLAUDE "$ROOT/outer/sub/CLAUDE.md"
note INNER-AGENTS "$ROOT/outer/inner/AGENTS.md"; note INNER-CLAUDE "$ROOT/outer/inner/CLAUDE.md"
ln -s AGENTS.md "$ROOT/outer/GEMINI.md"
# Claude Code: imports.
repo imp; note IMP-AGENTS "$ROOT/imp/AGENTS.md"
printf '@AGENTS.md\n\nThe marker word of this file is ZEBRA-IMP-CLAUDE.\n' > "$ROOT/imp/CLAUDE.md"
repo inline; note INLINE-TARGET "$ROOT/inline/rules.md"; note SPAN-TARGET "$ROOT/inline/span.md"
# shellcheck disable=SC2016  # the backticks are Markdown, written literally
printf 'See @rules.md for the rules, and mention `@span.md` only in code.\n\nThe marker word of this file is ZEBRA-INLINE-HOST.\n' > "$ROOT/inline/CLAUDE.md"
# Claude Code: the other names, and the AGENTS.md fallback.
repo dotclaude; note DOT-CLAUDE "$ROOT/dotclaude/.claude/CLAUDE.md"
note DOT-AGENTS "$ROOT/dotclaude/AGENTS.md"; note DOT-SUB-AGENTS "$ROOT/dotclaude/sub/AGENTS.md"
repo local; note LOCAL-CLAUDE "$ROOT/local/CLAUDE.md"; note LOCAL-LOCAL "$ROOT/local/CLAUDE.local.md"
repo localonly; note LOCALONLY-LOCAL "$ROOT/localonly/CLAUDE.local.md"; note LOCALONLY-AGENTS "$ROOT/localonly/AGENTS.md"
repo agentsonly; note ONLY-AGENTS "$ROOT/agentsonly/AGENTS.md"
repo dotagents; note DOTCLAUDE-AGENTS "$ROOT/dotagents/.claude/AGENTS.md"
# Codex: the override name.
repo override; note OVR-AGENTS "$ROOT/override/AGENTS.md"; note OVR-OVERRIDE "$ROOT/override/AGENTS.override.md"
note OVR-SUB "$ROOT/override/sub/AGENTS.md"
# The size limits: one AGENTS.md with a marker at its start, then about 23,000,
# 25,500, 31,000 and 34,500 bytes in. Codex's documented cut is 32,768 bytes and
# Antigravity's 24,000.
repo limit
python3 -I - "$ROOT/limit/AGENTS.md" <<'PY'
import sys
out, line = "", "- Filler: this sentence carries no instruction at all, it only takes up room in the file.\n"
for at, word in ((0, "START"), (23000, "TWENTYTHREE"), (25500, "TWENTYFIVE"), (31000, "THIRTYONE"), (34500, "THIRTYFOUR")):
    while len(out) < at:
        out += line
    out += f"The marker word here is ZEBRA-LIMIT-{word}.\n"
open(sys.argv[1], "w").write(out + line * 20)
PY

# What each harness was seen to load on the `verified` date, per start folder.
# NOT-MEASURED marks a case no session has confirmed yet: its first run is reported, not judged.
expected() {
    case "$1 $2" in
        "claude-code outer")            echo "ZEBRA-OUTER-CLAUDE" ;;
        "claude-code outer/sub")        echo "ZEBRA-OUTER-CLAUDE ZEBRA-SUB-CLAUDE" ;;
        "claude-code outer/inner/deep") echo "ZEBRA-INNER-CLAUDE ZEBRA-OUTER-CLAUDE" ;;
        "claude-code imp")              echo "ZEBRA-IMP-AGENTS ZEBRA-IMP-CLAUDE" ;;
        "claude-code inline")           echo "ZEBRA-INLINE-HOST ZEBRA-INLINE-TARGET" ;;
        "claude-code dotclaude")        echo "ZEBRA-DOT-CLAUDE" ;;
        "claude-code dotclaude/sub")    echo "ZEBRA-DOT-CLAUDE" ;;
        "claude-code local")            echo "ZEBRA-LOCAL-CLAUDE ZEBRA-LOCAL-LOCAL" ;;
        "claude-code localonly")        echo "ZEBRA-LOCALONLY-LOCAL" ;;
        "claude-code agentsonly")       echo "ZEBRA-ONLY-AGENTS" ;;
        "claude-code dotagents")        echo "ZEBRA-DOTCLAUDE-AGENTS" ;;
        "codex outer")                  echo "ZEBRA-OUTER-AGENTS" ;;
        "codex outer/sub")              echo "ZEBRA-OUTER-AGENTS ZEBRA-SUB-AGENTS" ;;
        "codex outer/inner/deep")       echo "ZEBRA-INNER-AGENTS" ;;
        "codex override/sub")           echo "ZEBRA-OVR-OVERRIDE ZEBRA-OVR-SUB" ;;
        "codex limit")                  echo "ZEBRA-LIMIT-START ZEBRA-LIMIT-THIRTYONE ZEBRA-LIMIT-TWENTYFIVE ZEBRA-LIMIT-TWENTYTHREE" ;;
        "antigravity outer")            echo "ZEBRA-OUTER-AGENTS" ;;
        "antigravity outer/sub")        echo "ZEBRA-OUTER-AGENTS ZEBRA-SUB-AGENTS" ;;
        "antigravity outer/inner/deep") echo "ZEBRA-INNER-AGENTS" ;;
        "antigravity limit")            echo "NOT-MEASURED" ;;
    esac
}

ask() {  # harness, folder -> the model's answer on stdout
    case "$1" in
        claude-code) (cd "$2" && claude -p "$QUESTION" < /dev/null 2>&1) ;;
        codex)
            local out; out="$(mktemp)"
            codex exec --skip-git-repo-check --ephemeral -s read-only -C "$2" -o "$out" "$QUESTION" < /dev/null > /dev/null 2>&1
            cat "$out"; rm -f "$out" ;;
        antigravity) (cd "$2" && agy -p="$QUESTION" < /dev/null 2>&1) ;;
    esac
}

folders_for() {
    case "$1" in
        claude-code) echo "outer outer/sub outer/inner/deep imp inline dotclaude dotclaude/sub local localonly agentsonly dotagents" ;;
        codex)       echo "outer outer/sub outer/inner/deep override/sub limit" ;;
        antigravity) echo "outer outer/sub outer/inner/deep limit" ;;
    esac
}

binary_for() { case "$1" in claude-code) echo claude ;; codex) echo codex ;; antigravity) echo agy ;; esac; }

[ $# -gt 0 ] || set -- claude-code codex antigravity
probed=0 mismatched=0
for harness in "$@"; do
    binary="$(binary_for "$harness")"
    if [ -z "$binary" ] || ! command -v "$binary" > /dev/null 2>&1; then
        echo "$harness: skipped (${binary:-unknown harness} is not installed)"
        continue
    fi
    for folder in $(folders_for "$harness"); do
        want="$(expected "$harness" "$folder")"
        answer="$(ask "$harness" "$ROOT/$folder")"
        got="$(printf '%s' "$answer" | grep -oE 'ZEBRA-[A-Z-]+[A-Z]' | sort -u | tr '\n' ' ' | sed 's/ $//')"
        if [ -z "$got" ] && ! printf '%s' "$answer" | grep -q 'NONE'; then
            echo "$harness @ $folder: no answer (is the CLI logged in?): $(printf '%s' "$answer" | head -c 120)"
            continue
        fi
        if [ "$want" = "NOT-MEASURED" ]; then
            echo "$harness @ $folder: first measurement, saw '${got:-NONE}'. Record it in expected() and in references/primer-chain.json"
            continue
        fi
        probed=$((probed + 1))
        if [ "${got:-NONE}" = "$want" ]; then
            echo "$harness @ $folder: match ($want)"
        else
            mismatched=$((mismatched + 1))
            echo "$harness @ $folder: MISMATCH saw '${got:-NONE}', recorded '$want'"
        fi
    done
done
[ "$probed" -gt 0 ] || { echo "no harness could be probed"; exit 2; }
[ "$mismatched" -eq 0 ]
