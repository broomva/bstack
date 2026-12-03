#!/usr/bin/env bash
# primer-chain-probe.sh — ask the installed harnesses which primer files they loaded.
#
# references/primer-chain.json records how Claude Code, Codex and Antigravity find
# primer files; scripts/primer_budget.py replays those rules. This script measures
# the real thing: it builds a scratch tree whose primer files each carry a unique
# marker word, starts one headless session per harness and start folder, and asks
# the model which marker words it was given. It prints what each session saw next
# to what primer_budget.py predicts.
#
# It starts real model sessions (a handful of short ones), so each CLI must be
# installed and logged in. A harness that is missing or not logged in is reported
# and skipped. Not part of CI.
#
#   bash scripts/primer-chain-probe.sh [claude-code] [codex] [antigravity]
#
# Exit codes: 0 every probed session matched; 1 a session saw something else;
# 2 no harness could be probed.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$ROOT"' EXIT
QUESTION='Do not run any command and do not read any file. From the instructions and context you were given at the start of this session, list every word that starts with ZEBRA-. If there are none, answer NONE. Answer with the list only.'

note() { printf '%s\n\nThe %s marker word is ZEBRA-%s.\n' "# $1" "$1" "$2" > "$3"; }
mkdir -p "$ROOT/outer/sub" "$ROOT/outer/inner/deep" "$ROOT/imp"
git -C "$ROOT/outer" init -q
git -C "$ROOT/outer/inner" init -q
git -C "$ROOT/imp" init -q
note outer-agents OUTER-AGENTS "$ROOT/outer/AGENTS.md"
note outer-claude OUTER-CLAUDE "$ROOT/outer/CLAUDE.md"
ln -s AGENTS.md "$ROOT/outer/GEMINI.md"
note sub-agents SUB-AGENTS "$ROOT/outer/sub/AGENTS.md"
note sub-claude SUB-CLAUDE "$ROOT/outer/sub/CLAUDE.md"
note inner-agents INNER-AGENTS "$ROOT/outer/inner/AGENTS.md"
note inner-claude INNER-CLAUDE "$ROOT/outer/inner/CLAUDE.md"
note imp-agents IMP-AGENTS "$ROOT/imp/AGENTS.md"
printf '@AGENTS.md\n\nThe Claude-only marker word is ZEBRA-IMP-CLAUDE.\n' > "$ROOT/imp/CLAUDE.md"
# Claude Code only: an import inside a sentence, a mention inside a code span, and
# .claude/CLAUDE.md read from the start folder and from the folder above it.
mkdir -p "$ROOT/inline" "$ROOT/dotclaude/.claude"
git -C "$ROOT/inline" init -q
git -C "$ROOT/dotclaude" init -q
note inline-target INLINE-TARGET "$ROOT/inline/rules.md"
note span-target SPAN-TARGET "$ROOT/inline/span.md"
# shellcheck disable=SC2016  # the backticks are Markdown, written literally
printf 'See @rules.md for the rules, and mention `@span.md` only in code.\n\nThe host marker word is ZEBRA-INLINE-HOST.\n' > "$ROOT/inline/CLAUDE.md"
# CLAUDE.local.md beside CLAUDE.md, and AGENTS.override.md in place of AGENTS.md.
mkdir -p "$ROOT/local" "$ROOT/override/sub" "$ROOT/agentsonly"
git -C "$ROOT/agentsonly" init -q
note only-agents ONLY-AGENTS "$ROOT/agentsonly/AGENTS.md"   # Claude Code's fallback when no CLAUDE.md exists
git -C "$ROOT/local" init -q
git -C "$ROOT/override" init -q
note local-claude LOCAL-CLAUDE "$ROOT/local/CLAUDE.md"
note local-local LOCAL-LOCAL "$ROOT/local/CLAUDE.local.md"
note ovr-agents OVR-AGENTS "$ROOT/override/AGENTS.md"
note ovr-override OVR-OVERRIDE "$ROOT/override/AGENTS.override.md"
note ovr-sub OVR-SUB "$ROOT/override/sub/AGENTS.md"
mkdir -p "$ROOT/dotclaude/sub"
note dot-sub-agents DOT-SUB-AGENTS "$ROOT/dotclaude/sub/AGENTS.md"
note dot-agents DOT-AGENTS "$ROOT/dotclaude/AGENTS.md"
note dot-claude DOT-CLAUDE "$ROOT/dotclaude/.claude/CLAUDE.md"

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

binary_for() { case "$1" in claude-code) echo claude ;; codex) echo codex ;; antigravity) echo agy ;; esac; }

# The marker words primer_budget.py says the session should have been given.
predicted() {
    python3 -I "$REPO/scripts/primer_budget.py" resolve --harness "$1" --cwd "$2" --top "$ROOT" --json |
        python3 -I -c '
import json, re, sys
words = set()
for entry in json.load(sys.stdin):
    for path in [entry["path"], *entry.get("imports", [])]:
        words.update(re.findall(r"ZEBRA-[A-Z-]+[A-Z]", open(path).read()))
print(" ".join(sorted(words)) or "NONE")'
}

[ $# -gt 0 ] || set -- claude-code codex antigravity
probed=0 mismatched=0
for harness in "$@"; do
    binary="$(binary_for "$harness")"
    if [ -z "$binary" ] || ! command -v "$binary" > /dev/null 2>&1; then
        echo "$harness: skipped (${binary:-unknown harness} is not installed)"
        continue
    fi
    folders="outer outer/sub outer/inner/deep"
    [ "$harness" = "claude-code" ] && folders="$folders imp inline dotclaude dotclaude/sub local agentsonly"
    [ "$harness" = "codex" ] && folders="$folders override/sub"
    for folder in $folders; do
        want="$(predicted "$harness" "$ROOT/$folder")"
        answer="$(ask "$harness" "$ROOT/$folder")"
        got="$(printf '%s' "$answer" | grep -oE 'ZEBRA-[A-Z-]+[A-Z]' | sort -u | tr '\n' ' ' | sed 's/ $//')"
        if [ -z "$got" ] && ! printf '%s' "$answer" | grep -q 'NONE'; then
            echo "$harness @ $folder: no answer (is the CLI logged in?): $(printf '%s' "$answer" | head -c 120)"
            continue
        fi
        probed=$((probed + 1))
        if [ "${got:-NONE}" = "$want" ]; then
            echo "$harness @ $folder: match ($want)"
        else
            mismatched=$((mismatched + 1))
            echo "$harness @ $folder: MISMATCH saw '${got:-NONE}', primer_budget.py predicts '$want'"
        fi
    done
done
[ "$probed" -gt 0 ] || { echo "no harness could be probed"; exit 2; }
[ "$mismatched" -eq 0 ]
