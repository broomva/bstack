#!/usr/bin/env bash
# The primer chain: Claude Code's import expansion, the shipped template's size,
# `bstack primitive`, and doctor on the import form and the table form.
set -euo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY \
      GIT_ALTERNATE_OBJECT_DIRECTORIES BSTACK_WORKSPACE BROOMVA_WORKSPACE CDPATH

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$TMP"' EXIT
fail=0
pass() { printf '  PASS  %s\n' "$1"; }
miss() { printf '  FAIL  %s\n' "$1"; fail=1; }
check() { if "${@:2}" > /dev/null 2>&1; then pass "$1"; else miss "$1"; fi; }

echo "=== primer_import.py and the template's size ==="
python3 -I "$ROOT/tests/test_primer_import.py" || fail=1

echo "=== bstack primitive ==="
primitive="$ROOT/bin/bstack-primitive"
listed="$("$primitive" | wc -l | tr -d ' ')"
if [ "$listed" = "20" ]; then pass "lists twenty primitives"; else miss "lists twenty primitives (saw $listed)"; fi
for n in $(seq 1 20); do
    out="$("$primitive" "P$n")"
    first="$(printf '%s\n' "$out" | sed -n '1p')"
    headings="$(printf '%s\n' "$out" | grep -cE '^### P[0-9]+ — ' || true)"
    body="$(printf '%s\n' "$out" | grep -c '\*\*Invariant\*\*' || true)"
    if [[ $first == "### P$n — "* ]] && [ "$headings" = "1" ] && [ "$body" -ge 1 ]; then :; else
        miss "P$n prints exactly its own rule (first line: $first; headings: $headings)"
    fi
done
[ "$fail" = "0" ] && pass "P1 to P20 each print exactly their own rule"
check "a bare number works" test "$("$primitive" 14 | sed -n '1p')" = "$("$primitive" P14 | sed -n '1p')"
check "a short name works, in any case" test "$("$primitive" Dep-Chain | sed -n '1p')" = "$("$primitive" P14 | sed -n '1p')"
check "loop prints the composition" grep -q 'These twenty primitives compose' <("$primitive" loop)
check "precedence prints the plugin-skill rule" grep -q 'What this keeps' <("$primitive" precedence)
if "$primitive" P21 > /dev/null 2>&1; then miss "an unknown primitive exits non-zero"; else pass "an unknown primitive exits non-zero"; fi
check "bstack dispatches the subcommand" grep -q 'Dependency-Chain' <("$ROOT/bin/bstack" primitive P14)
# The rows in the template summarise rules that exist: every index name resolves.
index="$(grep -m1 -F '**Short-name index**:' "$ROOT/assets/templates/AGENTS.md.template")"
entries="${index#*: }"
resolved=0
while IFS= read -r entry; do
    name="${entry% (P*}"
    if "$primitive" "$name" > /dev/null 2>&1; then resolved=$((resolved + 1)); else miss "the short name '$name' resolves to a rule"; fi
done <<< "${entries// · /$'\n'}"
[ "$resolved" = "20" ] || miss "twenty short names were checked (saw $resolved)"
[ "$fail" = "0" ] && pass "every short name in the template's index resolves to a rule"

echo "=== doctor on a bootstrapped workspace ==="
export GIT_CEILING_DIRECTORIES="$TMP"
export HOME="$TMP/home" BROOMVA_HOME="$TMP/home/.broomva" BROOMVA_WORKSPACE="$TMP/ws"
export BSTACK_DOCTOR_HOME="$HOME" BSTACK_DOCTOR_USER_SETTINGS="$HOME/none.json"
mkdir -p "$HOME" "$BROOMVA_WORKSPACE"
git -C "$BROOMVA_WORKSPACE" init -q
for name in AGENTS.md CLAUDE.md; do
    sed 's/{{WORKSPACE_NAME}}/demo/g' "$ROOT/assets/templates/$name.template" > "$BROOMVA_WORKSPACE/$name"
done
out="$(bash "$ROOT/scripts/doctor.sh" 2>&1 || true)"
expect() { if grep -Fq -- "$2" <<< "$out"; then pass "$1"; else miss "$1 (expected: $2)"; fi; }
refuse() { if grep -Eq -- "$2" <<< "$out"; then miss "$1"; else pass "$1"; fi; }
expect "doctor says it read the import" '[info] CLAUDE.md imports AGENTS.md; checking what Claude Code loads'
expect "the count header is found through the import" '[ok] primitive count header reads Twenty/20'
expect "a table row counts as the primitive entry" '[ok] row P20 present (map form)'
expect "the Trigger column counts as the rule" '[ok] P20 has a trigger in the primitives table (map form)'
expect "the index is checked once, in the file that holds it" '[ok] CLAUDE.md takes the naming rule and Short-name index from AGENTS.md through its import'
expect "AGENTS.md's own index is checked" '[ok] AGENTS.md Short-name index has 20 entries'
refuse "no primitive row, section or trigger is reported missing" "row missing in primitives table|AGENTS\.md missing '### P|missing 'Reflexive Trigger Rule'"

# An index error in AGENTS.md is reported against AGENTS.md, once.
cp "$BROOMVA_WORKSPACE/AGENTS.md" "$TMP/agents.keep"
sed 's/Dep-Chain (P14) · //' "$TMP/agents.keep" > "$BROOMVA_WORKSPACE/AGENTS.md"
cmp -s "$TMP/agents.keep" "$BROOMVA_WORKSPACE/AGENTS.md" && miss "the mutation removed an index entry"
out="$(bash "$ROOT/scripts/doctor.sh" 2>&1 || true)"
expect "a missing index entry is reported against AGENTS.md" '[gap] AGENTS.md Short-name index is missing P14'
refuse "and not against CLAUDE.md, which has no index line" 'CLAUDE\.md Short-name index is missing'
cp "$TMP/agents.keep" "$BROOMVA_WORKSPACE/AGENTS.md"

# An import that cannot be read is reported as that, not as twenty missing rows.
printf '@AGENTS.md\n@local-rules.md\n' > "$BROOMVA_WORKSPACE/CLAUDE.md"
printf 'local rules\n' > "$BROOMVA_WORKSPACE/local-rules.md"
chmod 000 "$BROOMVA_WORKSPACE/local-rules.md"
if [ -r "$BROOMVA_WORKSPACE/local-rules.md" ]; then
    pass "unreadable import: skipped, this user can read any file"
else
    out="$(bash "$ROOT/scripts/doctor.sh" 2>&1 || true)"
    expect "an unreadable import is named" '[gap] CLAUDE.md could not be read with its imports (primer_import: cannot read'
    expect "the unreadable file is the one named" 'local-rules.md'
    refuse "and no row or header is reported missing because of it" "row missing in primitives table|primitive count header off|CLAUDE\.md missing"
fi
chmod 644 "$BROOMVA_WORKSPACE/local-rules.md"
rm -f "$BROOMVA_WORKSPACE/local-rules.md"

# A reader that fails some other way (a crash, an unexpected status) is still a
# reader error: one gap, and no row reported missing.
reader_exits_70() {
    # shellcheck disable=SC2317  # called by the child shell, through the exported function
    python3() { case "$*" in *primer_import.py*) printf 'Traceback (most recent call last):\nboom: the reader broke\n' >&2; return 70 ;; esac; command python3 "$@"; }
    export -f python3
    bash "$ROOT/scripts/doctor.sh" 2>&1 || true
}
sed 's/{{WORKSPACE_NAME}}/demo/g' "$ROOT/assets/templates/CLAUDE.md.template" > "$BROOMVA_WORKSPACE/CLAUDE.md"
out="$(reader_exits_70)"
expect "a reader that exits with an unexpected status is a reader error" '[gap] CLAUDE.md could not be read with its imports (boom: the reader broke)'
refuse "and no row is reported missing because of it" "row missing in primitives table|primitive count header off"

# A governance file that exists but cannot be read: one gap that names it, and no
# section reports its content as missing.
false_gaps="row missing in primitives table|primitive count header off|AGENTS\.md missing|CLAUDE\.md missing|missing 'Reflexive Trigger Rule'|could not be read with its imports|block missing from policy\.yaml|no Dogfood Plan anchor|has no Development Philosophy|has no P6 retrieval|Permission denied"
plain_doctor() { bash "$ROOT/scripts/doctor.sh" 2>&1 || true; }
locked() {  # file, label
    chmod 000 "$BROOMVA_WORKSPACE/$1"
    if [ -r "$BROOMVA_WORKSPACE/$1" ]; then
        pass "$2: skipped, this user can read any file"
    else
        out="$("${@:3}")"
        expect "$2: one gap names the file" "[gap] $1 exists but cannot be read"
        refuse "$2: nothing it holds is reported missing" "$false_gaps"
        named="$(grep -cF "[gap] $1 " <<< "$out" || true)"
        if [ "$named" = "1" ]; then pass "$2: the file is named in exactly one gap"; else miss "$2: the file is named in exactly one gap (saw $named)"; fi
    fi
    chmod 644 "$BROOMVA_WORKSPACE/$1"
}
# The policy file goes where doctor itself says it is missing, so this test names
# no folder of its own.
out="$(plain_doctor)"
policy_rel="$(sed -n 's/^  \[gap\] \(.*policy\.yaml\) missing$/\1/p' <<< "$out")"
case "$policy_rel" in
    */policy.yaml) pass "doctor names the policy file it looks for" ;;
    *) miss "doctor names the policy file it looks for (saw '$policy_rel')" ;;
esac
mkdir -p "$BROOMVA_WORKSPACE/${policy_rel%/*}"
printf 'ci_watch:\n  enabled: true\nci_heal:\n  enabled: true\nauto_merge:\n  enabled: false\n' > "$BROOMVA_WORKSPACE/$policy_rel"
locked AGENTS.md "unreadable AGENTS.md" plain_doctor
expect "unreadable AGENTS.md: CLAUDE.md is marked unchecked, not faulted" '[skip] AGENTS.md cannot be read, so what CLAUDE.md imports is unknown'
locked CLAUDE.md "unreadable CLAUDE.md" plain_doctor
locked "$policy_rel" "unreadable policy.yaml" plain_doctor
out="$(plain_doctor)"
expect "readable again: the policy blocks are checked" '[ok] auto_merge: block present'
expect "readable again: the import is read" '[info] CLAUDE.md imports AGENTS.md; checking what Claude Code loads'
refuse "readable again: no gap in the primer sections" "$false_gaps"
rm -f "$BROOMVA_WORKSPACE/$policy_rel"
rmdir "$BROOMVA_WORKSPACE/${policy_rel%/*}"

# Without python3 doctor cannot tell an import from a mention of one. It says so
# and checks nothing in CLAUDE.md, whichever of the two the file holds.
without_python() {
    # shellcheck disable=SC2317  # called by the child shell, through the exported function
    command() { if [ "${1:-}" = "-v" ] && [ "${2:-}" = "python3" ]; then return 1; fi; builtin command "$@"; }
    export -f command
    bash "$ROOT/scripts/doctor.sh" 2>&1 || true
}
unchecked='[skip] python3 is needed to tell whether CLAUDE.md imports AGENTS.md; the primitives table in CLAUDE.md was not checked'
sed 's/{{WORKSPACE_NAME}}/demo/g' "$ROOT/assets/templates/CLAUDE.md.template" > "$BROOMVA_WORKSPACE/CLAUDE.md"
out="$(without_python)"
expect "no python3, a real import: reported as not checked" "$unchecked"
refuse "no python3, a real import: nothing certified or reported missing" "CLAUDE\.md imports AGENTS\.md; checking|\[ok\] P20 row present|row missing in primitives table|CLAUDE\.md Short-name index|CLAUDE\.md missing|CLAUDE\.md restates"
printf '# demo\n\n```\n@AGENTS.md\n```\n' > "$BROOMVA_WORKSPACE/CLAUDE.md"
out="$(without_python)"
expect "no python3, a fenced example: reported as not checked" "$unchecked"
refuse "no python3, a fenced example: not certified as an import" "CLAUDE\.md imports AGENTS\.md; checking|\[ok\] P20 row present"
# shellcheck disable=SC2016  # the backticks are Markdown, written literally
printf '# demo\n\nSee @./AGENTS.md for the rules.\n' > "$BROOMVA_WORKSPACE/CLAUDE.md"
out="$(without_python)"
expect "no python3, an import inside a sentence: reported as not checked" "$unchecked"
locked CLAUDE.md "no python3, unreadable CLAUDE.md" without_python
printf '# demo\n\nSee the primer.\n' > "$BROOMVA_WORKSPACE/CLAUDE.md"
out="$(without_python)"
expect "no python3, no mention of an import: checked as written" '[gap] P20 row missing in primitives table'
sed 's/{{WORKSPACE_NAME}}/demo/g' "$ROOT/assets/templates/CLAUDE.md.template" > "$BROOMVA_WORKSPACE/CLAUDE.md"

# A table without a Trigger column must not satisfy the trigger check.
sed -E 's/^\| # \| Primitive \| Purpose \| Invariant \| Trigger \|$/| # | Primitive | Purpose | Invariant | When |/' \
    "$BROOMVA_WORKSPACE/AGENTS.md" > "$TMP/no-trigger.md"
cmp -s "$TMP/no-trigger.md" "$BROOMVA_WORKSPACE/AGENTS.md" && miss "the mutation renamed the Trigger column"
cp "$TMP/no-trigger.md" "$BROOMVA_WORKSPACE/AGENTS.md"
out="$(bash "$ROOT/scripts/doctor.sh" 2>&1 || true)"
expect "without a Trigger column the rule is reported missing" "[gap] P20 section in AGENTS.md missing 'Reflexive Trigger Rule' subsection"

# An AGENTS.md written by an earlier template (a `### Pn` section per primitive,
# no table) beside the new importing CLAUDE.md: what `bstack repair` leaves when
# only CLAUDE.md was missing. Claude Code loads the sections through the import,
# so doctor must not report twenty missing rows.
{
    printf '# old — Agent Guidelines\n\n## Bstack Core Automation Primitives\n\n'
    printf 'This workspace is governed by the **bstack** primitive contract — twenty irreducible building blocks.\n\n'
    # shellcheck disable=SC2016  # the backticks are Markdown, written literally
    printf 'When referencing a primitive, use the `Name (Pn)` form.\n\n%s\n\n' "$index"
    sed -n '/^### P1 — /,/^## How the primitives compose$/p' "$ROOT/references/primer-rules.md" | sed '$d'
} > "$BROOMVA_WORKSPACE/AGENTS.md"
sed 's/{{WORKSPACE_NAME}}/demo/g' "$ROOT/assets/templates/CLAUDE.md.template" > "$BROOMVA_WORKSPACE/CLAUDE.md"
check "the old-form fixture has twenty sections and no table" test \
    "$(grep -cE '^### P[0-9]+ — ' "$BROOMVA_WORKSPACE/AGENTS.md"):$(grep -cE '^\| P[0-9]+ \|' "$BROOMVA_WORKSPACE/AGENTS.md" || true)" = "20:0"
out="$(bash "$ROOT/scripts/doctor.sh" 2>&1 || true)"
expect "old-form AGENTS.md, importing CLAUDE.md: the section counts as the entry" '[ok] P20 section present through the import'
expect "old-form AGENTS.md, importing CLAUDE.md: the count sentence is found mid-line" '[ok] primitive count header reads Twenty/20'
refuse "old-form AGENTS.md, importing CLAUDE.md: no row or header gap" "row missing in primitives table|primitive count header off"
# Without the import there is nothing to read the sections through.
printf '# demo\n\nSee AGENTS.md.\n' > "$BROOMVA_WORKSPACE/CLAUDE.md"
out="$(bash "$ROOT/scripts/doctor.sh" 2>&1 || true)"
expect "a CLAUDE.md that does not import still reports its missing rows" '[gap] P20 row missing in primitives table'

# An import mentioned inside a code span is not an import.
# shellcheck disable=SC2016  # the backticks are Markdown, written literally
printf '# demo\n\nWrite `@AGENTS.md` on a line of its own to import the primer.\n' > "$BROOMVA_WORKSPACE/CLAUDE.md"
out="$(bash "$ROOT/scripts/doctor.sh" 2>&1 || true)"
refuse "an import named inside a code span is not read as an import" 'CLAUDE.md imports AGENTS.md'

# A second table after the primitives table cannot supply a trigger.
{
    sed 's/{{WORKSPACE_NAME}}/demo/g' "$ROOT/assets/templates/AGENTS.md.template" |
        sed -E 's/^(\| P20 \| .*\|)[^|]*\|$/\1  |/'
    # P20 sits in the first cell, where the primitives table keeps its ids, and
    # the fifth cell is filled: without the reset this row would pass for P20.
    printf '\n## Other\n\n| a | b | c | d | e |\n|---|---|---|---|---|\n| P20 | w | x | y | not a trigger |\n'
} > "$BROOMVA_WORKSPACE/AGENTS.md"
sed 's/{{WORKSPACE_NAME}}/demo/g' "$ROOT/assets/templates/CLAUDE.md.template" > "$BROOMVA_WORKSPACE/CLAUDE.md"
out="$(bash "$ROOT/scripts/doctor.sh" 2>&1 || true)"
expect "an empty Trigger cell is a gap, whatever a later table holds" "[gap] P20 section in AGENTS.md missing 'Reflexive Trigger Rule' subsection"

echo ""
if [ "$fail" = "0" ]; then echo "primer-chain: all passed"; else echo "primer-chain: FAILED"; fi
exit "$fail"
