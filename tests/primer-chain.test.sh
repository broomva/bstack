#!/usr/bin/env bash
# The primer chain: which primer files each harness loads, whether the shipped
# template fits every limit, `bstack primitive`, and doctor on the import form.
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

echo "=== primer_budget.py ==="
python3 -I "$ROOT/tests/test_primer_budget.py" || fail=1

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
expect "the index is found through the import" '[ok] CLAUDE.md Short-name index has 20 entries'
refuse "no primitive row, section or trigger is reported missing" "row missing in primitives table|AGENTS\.md missing '### P|missing 'Reflexive Trigger Rule'"
expect "the budget names AGENTS.md and the limits it is under" "[info] primer budget: AGENTS.md is "
expect "the budget measures CLAUDE.md with its import" "[info] primer budget: CLAUDE.md is "
expect "the budget says what it did not examine" "[info] primer budget: Checked: the primer files in this folder only."
refuse "the budget is information, never a pass" '\[ok\] primer budget'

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

# A primer the check cannot read: doctor shows the check's own message, not silence.
sed 's/{{WORKSPACE_NAME}}/demo/g' "$ROOT/assets/templates/AGENTS.md.template" > "$BROOMVA_WORKSPACE/AGENTS.md"
chmod 000 "$BROOMVA_WORKSPACE/AGENTS.md"
if [ -r "$BROOMVA_WORKSPACE/AGENTS.md" ]; then
    pass "unreadable primer: skipped (this user can read any file)"
else
    out="$(bash "$ROOT/scripts/doctor.sh" 2>&1 || true)"
    expect "an unreadable primer is named as the reason nothing was checked" '[info] primer budget: not checked (primer_budget: cannot read '
    refuse "an unreadable primer is never reported as fitting" '\[ok\] primer budget'
fi
chmod 644 "$BROOMVA_WORKSPACE/AGENTS.md"

# An oversized primer is reported, and never as a gap.
sed 's/{{WORKSPACE_NAME}}/demo/g' "$ROOT/assets/templates/AGENTS.md.template" > "$BROOMVA_WORKSPACE/AGENTS.md"
before="$(bash "$ROOT/scripts/doctor.sh" 2>&1 | sed -n 's/.* \([0-9]*\) gap(s).*/\1/p')"
python3 -I -c 'import sys; sys.stdout.write("- padding line that says nothing.\n" * 1400)' >> "$BROOMVA_WORKSPACE/AGENTS.md"
out="$(bash "$ROOT/scripts/doctor.sh" 2>&1 || true)"
after="$(sed -n 's/.* \([0-9]*\) gap(s).*/\1/p' <<< "$out")"
expect "an oversized primer is reported with the limit it passed" '[info] primer budget (over-limit): AGENTS.md is '
expect "the report names Codex's cut" 'Codex cuts the AGENTS.md chain at 32,768 bytes'
expect "the report names Antigravity's cut" 'Antigravity documents a cut per file at 24,000 bytes'
quiet="$(bash "$ROOT/scripts/doctor.sh" --quiet 2>&1 || true)"
if grep -Fq '[info] primer budget (over-limit): AGENTS.md is ' <<< "$quiet"; then pass "an oversized primer is still reported with --quiet"; else miss "an oversized primer is still reported with --quiet"; fi
if grep -Fq '[info] primer budget: Checked: the primer files in this folder only.' <<< "$quiet"; then pass "--quiet keeps the line that says what was not read"; else miss "--quiet keeps the line that says what was not read"; fi
if [ -n "$before" ] && [ "$before" = "$after" ]; then pass "the budget report adds no gap ($before before and after)"; else miss "the budget report adds no gap (before: $before, after: $after)"; fi

echo ""
if [ "$fail" = "0" ]; then echo "primer-chain: all passed"; else echo "primer-chain: FAILED"; fi
exit "$fail"
