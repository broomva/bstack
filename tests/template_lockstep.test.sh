#!/usr/bin/env bash
# tests/template_lockstep.test.sh — Assert primitive-count and structural
# consistency across the four governance surfaces that must agree:
#
#   1. SKILL.md                         — frontmatter description (canonical count)
#   2. scripts/doctor.sh                — EXPECTED_COUNT (the validator)
#   3. assets/templates/CLAUDE.md.template  — scaffolded into new workspaces
#   4. assets/templates/AGENTS.md.template  — scaffolded into new workspaces
#
# Run from the bstack repo root:
#   bash tests/template_lockstep.test.sh
#
# Exits non-zero on first mismatch. No external test framework.
#
# Why this exists: prior drift had SKILL.md saying "nineteen primitives"
# while templates still said "thirteen", scaffolding new workspaces into
# permanent disagreement with the catalog. This test makes that drift
# CI-visible.

set -uo pipefail

BSTACK_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

SKILL_MD="$BSTACK_REPO/SKILL.md"
DOCTOR_SH="$BSTACK_REPO/scripts/doctor.sh"
CLAUDE_TPL="$BSTACK_REPO/assets/templates/CLAUDE.md.template"
AGENTS_TPL="$BSTACK_REPO/assets/templates/AGENTS.md.template"

PASS=0
FAIL=0
FAILED_TESTS=()

# Number-word mapping for verifying spelled-out counts.
declare -a NUM_WORDS=(
    [1]="one" [2]="two" [3]="three" [4]="four" [5]="five"
    [6]="six" [7]="seven" [8]="eight" [9]="nine" [10]="ten"
    [11]="eleven" [12]="twelve" [13]="thirteen" [14]="fourteen"
    [15]="fifteen" [16]="sixteen" [17]="seventeen" [18]="eighteen"
    [19]="nineteen" [20]="twenty" [21]="twenty-one"
)

# ── Helpers ──────────────────────────────────────────────────────────────
assert_eq() {
    local name="$1" actual="$2" expected="$3"
    if [ "$actual" = "$expected" ]; then
        echo "  [ok] $name: $actual"
        PASS=$((PASS + 1))
    else
        echo "  [FAIL] $name: got '$actual', expected '$expected'"
        FAIL=$((FAIL + 1))
        FAILED_TESTS+=("$name")
    fi
}

assert_contains() {
    local name="$1" haystack="$2" needle="$3" _hit
    # Case-insensitive: canonical word can appear capitalized at sentence
    # start (e.g. "Twenty irreducible primitives" in SKILL.md description)
    # without breaking the lockstep contract — the test only cares the
    # token + count are consistent across files.
    # No pipe. `grep -q` exits on its first match, which closes the pipe while
    # the writer is still going; the writer takes SIGPIPE and the `if` reads
    # false, reporting a PRESENT string as missing. That is a false negative on
    # a containment check, so the same bug can also hide a real lockstep
    # violation. It surfaced on CI (larger payloads) while passing on macOS,
    # where the pipe buffer absorbs the whole write — so the fix is structural
    # rather than tuned to any one platform's buffer size.
    #
    # `case` matches in-process. `tr` for the fold, not `${var,,}`: this repo
    # pins bash 3.2 compatibility (tests/bash32-parse-safety.test.sh).
    local _h _n
    _h=$(printf '%s' "$haystack" | tr '[:upper:]' '[:lower:]')
    _n=$(printf '%s' "$needle"   | tr '[:upper:]' '[:lower:]')
    case "$_h" in
        *"$_n"*) _hit=1 ;;
        *)       _hit=0 ;;
    esac
    if [ "$_hit" = "1" ]; then
        echo "  [ok] $name: contains '$needle' (case-insensitive)"
        PASS=$((PASS + 1))
    else
        echo "  [FAIL] $name: missing '$needle'"
        FAIL=$((FAIL + 1))
        FAILED_TESTS+=("$name")
    fi
}

# ── 1. Discover the canonical primitive count from doctor.sh ─────────────
echo ""
# ── instrument self-check ───────────────────────────────────────────────────
# assert_contains was reporting a PRESENT string as missing (SIGPIPE from
# `echo | grep -q`, BRO-2370). The repair could just as easily have gone the
# other way and made everything match, which would retire the lockstep contract
# while printing all-green. So the instrument is checked in BOTH directions
# before it is trusted, including at a payload size large enough to have been
# the original trigger.
_selfcheck() {
    local big present absent p0 f0
    p0=$PASS; f0=$FAIL
    big=$(head -c 200000 /dev/zero | tr '\0' 'x')
    present="CANARY-TOKEN $big"
    assert_contains "selfcheck: finds a present needle in a 200KB haystack" \
        "$present" "CANARY-TOKEN"
    assert_contains "selfcheck: MUST FAIL on an absent needle" \
        "$present" "TOKEN-THAT-IS-NOT-THERE"
    # expected: one pass, one fail. Anything else means the instrument is not
    # discriminating and every result below it is meaningless.
    if [ "$PASS" = "$((p0 + 1))" ] && [ "$FAIL" = "$((f0 + 1))" ]; then
        PASS=$((p0 + 1)); FAIL=$f0
        echo "  [ok] selfcheck: assert_contains discriminates (1 hit, 1 miss)"
    else
        PASS=$p0; FAIL=$((f0 + 1))
        echo "  [FAIL] selfcheck: assert_contains is not discriminating —" \
             "everything below this line is meaningless"
    fi
}
echo ""
echo "=== Instrument self-check ==="
_selfcheck

echo "=== Discovering canonical primitive count ==="

DOCTOR_COUNT="$(grep -E '^EXPECTED_COUNT=' "$DOCTOR_SH" | head -1 | sed 's/.*=//' | tr -d '"' | tr -d "'")"
if [ -z "$DOCTOR_COUNT" ] || ! [[ "$DOCTOR_COUNT" =~ ^[0-9]+$ ]]; then
    # Fallback: count P_NAMES array entries.
    DOCTOR_COUNT="$(grep -cE '^\s+"P[0-9]+:' "$DOCTOR_SH" || echo 0)"
fi

if ! [[ "$DOCTOR_COUNT" =~ ^[0-9]+$ ]] || [ "$DOCTOR_COUNT" -lt 1 ]; then
    echo "  [FAIL] could not derive primitive count from doctor.sh"
    exit 1
fi

CANONICAL_COUNT="$DOCTOR_COUNT"
CANONICAL_WORD="${NUM_WORDS[$CANONICAL_COUNT]:-}"
echo "  Canonical count (from doctor.sh): $CANONICAL_COUNT ($CANONICAL_WORD)"

if [ -z "$CANONICAL_WORD" ]; then
    echo "  [FAIL] no spelled-out word for count $CANONICAL_COUNT (extend NUM_WORDS in this test)"
    exit 1
fi

# ── 2. SKILL.md says the same count ─────────────────────────────────────
echo ""
echo "=== SKILL.md frontmatter ==="

# Description references the count as e.g. "nineteen irreducible primitives".
SKILL_DESC="$(sed -n '/^description:/,/^[a-z_]\+:/p' "$SKILL_MD" | head -50)"
assert_contains "SKILL.md description has '$CANONICAL_WORD irreducible primitives'" \
    "$SKILL_DESC" "$CANONICAL_WORD irreducible primitives"

# Also references the highest P-number explicitly.
assert_contains "SKILL.md description references P$CANONICAL_COUNT" \
    "$SKILL_DESC" "P$CANONICAL_COUNT"

# Trigger list should span P1..P<canonical>.
SKILL_TRIGGERS="$(grep -E 'P1.*through.*P[0-9]+' "$SKILL_MD" | head -1)"
if [ -n "$SKILL_TRIGGERS" ]; then
    assert_contains "SKILL.md trigger list spans through P$CANONICAL_COUNT" \
        "$SKILL_TRIGGERS" "P$CANONICAL_COUNT"
fi

# ── 3. CLAUDE.md.template ───────────────────────────────────────────────
# Since 0.58.0 CLAUDE.md is an import of AGENTS.md plus what applies to Claude
# Code alone, so the two files cannot drift: there is one text. The count, the
# table and the index therefore must NOT be restated here.
echo ""
echo "=== CLAUDE.md.template ==="

CLAUDE_TPL_TEXT="$(cat "$CLAUDE_TPL")"
CLAUDE_IMPORT_COUNT="$(grep -cE '^@AGENTS\.md[[:space:]]*$' "$CLAUDE_TPL" || true)"
assert_eq "CLAUDE.md.template imports AGENTS.md on a line of its own" "${CLAUDE_IMPORT_COUNT:-0}" "1"
CLAUDE_ROW_COUNT="$(grep -cE '^\| P[0-9]+ \|' "$CLAUDE_TPL" || true)"
assert_eq "CLAUDE.md.template restates no primitive row" "${CLAUDE_ROW_COUNT:-0}" "0"
CLAUDE_IDX_COUNT="$(grep -cE '^\*\*Short-name index\*\*' "$CLAUDE_TPL" || true)"
assert_eq "CLAUDE.md.template restates no Short-name index" "${CLAUDE_IDX_COUNT:-0}" "0"

# ── 4. AGENTS.md.template ───────────────────────────────────────────────
echo ""
echo "=== AGENTS.md.template ==="

AGENTS_TPL_TEXT="$(cat "$AGENTS_TPL")"
assert_contains "AGENTS.md.template intro says '$CANONICAL_WORD irreducible building blocks'" \
    "$AGENTS_TPL_TEXT" "$CANONICAL_WORD irreducible building blocks"
assert_contains "AGENTS.md.template composition sentence says '$CANONICAL_WORD primitives'" \
    "$AGENTS_TPL_TEXT" "$CANONICAL_WORD primitives compose"

# One table row per primitive, under a header that carries the Trigger column
# doctor §4 reads.
AGENTS_ROW_COUNT="$(grep -cE '^\| P[0-9]+ \|' "$AGENTS_TPL" || true)"
assert_eq "AGENTS.md.template primitive table row count" "${AGENTS_ROW_COUNT:-0}" "$CANONICAL_COUNT"
AGENTS_HEADER_COUNT="$(grep -cE '^\| # \| Primitive \| Purpose \| Invariant \| Trigger \|$' "$AGENTS_TPL" || true)"
assert_eq "AGENTS.md.template table header names Purpose, Invariant and Trigger" "${AGENTS_HEADER_COUNT:-0}" "1"

# The primer must name a route to the full rules that works without bstack on
# the path, and that route must exist in this repo at the path the URL names.
RULES_URL="https://github.com/broomva/bstack/blob/main/references/primer-rules.md"
assert_contains "AGENTS.md.template links the full rules by URL" "$AGENTS_TPL_TEXT" "$RULES_URL"
assert_eq "the linked rules file exists at that path" \
    "$([ -f "$BSTACK_REPO/${RULES_URL#*/blob/main/}" ] && echo yes || echo no)" "yes"

# The full rule for each row lives in references/primer-rules.md.
RULES_SECTION_COUNT="$(grep -cE '^### P[0-9]+ — ' "$BSTACK_REPO/references/primer-rules.md" || true)"
assert_eq "references/primer-rules.md ### Pn section count" "${RULES_SECTION_COUNT:-0}" "$CANONICAL_COUNT"

# ── 5. Short-name index ─────────────────────────────────────────────────
echo ""
echo "=== Short-name index ==="

AGENTS_IDX="$(grep -E '^\*\*Short-name index\*\*' "$AGENTS_TPL" | head -1)"
if [ -n "$AGENTS_IDX" ]; then
    INDEX_ENTRIES="$(echo "$AGENTS_IDX" | grep -oE '\(P[0-9]+\)' | wc -l | tr -d ' ')"
    assert_eq "AGENTS.md.template short-name index entry count" "$INDEX_ENTRIES" "$CANONICAL_COUNT"
else
    echo "  [FAIL] Short-name index missing in AGENTS.md.template"
    FAIL=$((FAIL + 1))
    FAILED_TESTS+=("Short-name index presence")
fi

# ── 6. Plugin Skill Precedence section present ───────────────────────────
echo ""
echo "=== Plugin Skill Precedence presence ==="
assert_contains "AGENTS.md.template has Plugin Skill Precedence section" \
    "$AGENTS_TPL_TEXT" "## Plugin Skill Precedence"

# ── 7. Scaffold-and-doctor compliance ──────────────────────────────────
# The REAL guardrail: scaffold a workspace from the templates, then run
# doctor.sh against it. This catches the failure mode where templates are
# internally consistent (count, table, index — checks 1-6 above) but use a
# heading format doctor.sh's regex doesn't recognize. That bug surfaced on
# the P20 cross-review of this very PR's first pass and motivated this
# assertion: lockstep-vs-validator, not just lockstep-vs-self.
echo ""
echo "=== Scaffold-and-doctor compliance ==="

SCAFFOLD_DIR="$(mktemp -d)"
trap 'rm -rf "$SCAFFOLD_DIR"' EXIT

# Mirror what scripts/bootstrap.sh's scaffold_governance_file() does.
mkdir -p "$SCAFFOLD_DIR/.control" "$SCAFFOLD_DIR/.claude" "$SCAFFOLD_DIR/scripts"
WSNAME="$(basename "$SCAFFOLD_DIR")"
sed "s/{{WORKSPACE_NAME}}/$WSNAME/g" "$CLAUDE_TPL" > "$SCAFFOLD_DIR/CLAUDE.md"
sed "s/{{WORKSPACE_NAME}}/$WSNAME/g" "$AGENTS_TPL" > "$SCAFFOLD_DIR/AGENTS.md"
sed "s|\${BROOMVA_WORKSPACE}|$SCAFFOLD_DIR|g" \
    "$BSTACK_REPO/assets/templates/settings.json.snippet" > "$SCAFFOLD_DIR/.claude/settings.json"
cp "$BSTACK_REPO/assets/templates/policy.yaml.template" "$SCAFFOLD_DIR/.control/policy.yaml"

# Doctor checks mechanism reachability — placeholder scripts so those checks
# don't false-positive unrelated to template content.
touch "$SCAFFOLD_DIR/scripts/conversation-bridge-hook.sh"
touch "$SCAFFOLD_DIR/scripts/control-gate-hook.sh"
touch "$SCAFFOLD_DIR/scripts/skill-freshness-hook.sh"
touch "$SCAFFOLD_DIR/scripts/branch-janitor.sh"
chmod +x "$SCAFFOLD_DIR/scripts/"*.sh
git -C "$SCAFFOLD_DIR" init -q >/dev/null 2>&1

DOCTOR_OUT="$SCAFFOLD_DIR/.doctor.out"
BROOMVA_WORKSPACE="$SCAFFOLD_DIR" bash "$DOCTOR_SH" --quiet > "$DOCTOR_OUT" 2>&1 || true

# Count only template-content gaps: primitive sections + reflexive rules.
# Other gaps (skill repos on disk, .control blocks, etc.) are not template concerns.
PRIMSEC_GAPS="$(grep -cE "AGENTS\.md missing '### P[0-9]+" "$DOCTOR_OUT" || true)"
REFLEX_GAPS="$(grep -cE "missing 'Reflexive Trigger Rule'" "$DOCTOR_OUT" || true)"
CLAUDE_GAPS="$(grep -cE "row missing in primitives table|primitive count header off|CLAUDE\.md (missing|has a malformed)|CLAUDE\.md Short-name index" "$DOCTOR_OUT" || true)"
PRIMSEC_GAPS="${PRIMSEC_GAPS:-0}"
REFLEX_GAPS="${REFLEX_GAPS:-0}"
CLAUDE_GAPS="${CLAUDE_GAPS:-0}"

assert_eq "Scaffold-and-doctor: no missing primitive sections" "$PRIMSEC_GAPS" "0"
# The scaffolded CLAUDE.md is an import; doctor reads what Claude Code loads.
assert_eq "Scaffold-and-doctor: no gap in what CLAUDE.md loads" "$CLAUDE_GAPS" "0"

# Every reasoning-enforced primitive carries its trigger in the table's Trigger
# column (canonical numbering: P7=Freshness, P8=Janitor, P9=Wait).
assert_eq "Scaffold-and-doctor: no missing reflexive trigger rules" "$REFLEX_GAPS" "0"

if [ "$PRIMSEC_GAPS" != "0" ] || [ "$REFLEX_GAPS" != "0" ] || [ "$CLAUDE_GAPS" != "0" ]; then
    echo ""
    echo "  [doctor output excerpt — first 30 lines]"
    head -30 "$DOCTOR_OUT" | sed 's/^/    /'
fi

# ── Summary ──────────────────────────────────────────────────────────────
echo ""
echo "=== Lockstep test summary ==="
echo "  Passed: $PASS"
echo "  Failed: $FAIL"

if [ "$FAIL" -gt 0 ]; then
    echo ""
    echo "Failed assertions:"
    for t in "${FAILED_TESTS[@]}"; do
        echo "  - $t"
    done
    exit 1
fi

echo ""
echo "  All lockstep checks passed at canonical count = $CANONICAL_COUNT ($CANONICAL_WORD)"
exit 0
