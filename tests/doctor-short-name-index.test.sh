#!/usr/bin/env bash
# BRO-4254: doctor §9 validates each entry in the primer's Short-name index.
set -euo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY \
      GIT_ALTERNATE_OBJECT_DIRECTORIES BSTACK_WORKSPACE BROOMVA_WORKSPACE CDPATH

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$TMP"' EXIT
export GIT_CEILING_DIRECTORIES="$TMP"
export HOME="$TMP/home" BROOMVA_HOME="$TMP/home/.broomva" BROOMVA_WORKSPACE="$TMP/ws"
export BSTACK_DOCTOR_HOME="$HOME" BSTACK_DOCTOR_USER_SETTINGS="$HOME/none.json"
mkdir -p "$HOME" "$BROOMVA_WORKSPACE"
git -C "$BROOMVA_WORKSPACE" init -q
test -d "$BROOMVA_WORKSPACE/.git"

index="$(grep -m1 -F '**Short-name index**:' "$ROOT/assets/templates/AGENTS.md.template")"
test "${index##* · }" = 'Cross-Review (P20).'
cp "$ROOT/assets/templates/CLAUDE.md.template" "$BROOMVA_WORKSPACE/CLAUDE.md"
fail=0

check_index() {
  local label="$1" line="$2" expected out report
  shift 2
  printf 'When referencing a primitive, use the `Name (Pn)` form.\n%s\n' "$line" > "$BROOMVA_WORKSPACE/AGENTS.md"
  out="$(bash "$ROOT/scripts/doctor.sh" 2>&1)"
  report="$(sed -n '/^9\. Naming convention propagation/,/^$/p' <<< "$out")"
  for expected in "$@"; do
    if ! grep -Fxq -- "$expected" <<< "$report"; then
      printf '  FAIL  %s (expected %s)\n%s\n' "$label" "$expected" "$report"
      fail=1
      return
    fi
  done
  if { [ "$label" = 'canonical index' ] && grep -Fq '  [gap]' <<< "$report"; } ||
     { [ "$label" != 'canonical index' ] && grep -Fq '  [ok] AGENTS.md Short-name index' <<< "$report"; } ||
     grep -Fq '] CLAUDE.md Short-name index' <<< "$report"; then   # the importing CLAUDE.md has no index of its own to fault
    printf '  FAIL  %s (unexpected result)\n%s\n' "$label" "$report"
    fail=1
    return
  fi
  printf '  PASS  %s\n' "$label"
}

check_index 'canonical index' "$index" \
  '  [ok] CLAUDE.md takes the naming rule and Short-name index from AGENTS.md through its import' \
  '  [ok] AGENTS.md Short-name index has 20 entries'
check_index 'duplicate replacing a missing entry' "${index/Cross-Review (P20)/Orchestrate (P19)}" \
  '  [gap] AGENTS.md Short-name index duplicates P19' \
  '        → fix: keep one Orchestrate (P19) entry' \
  '  [gap] AGENTS.md Short-name index is missing P20' \
  '        → fix: add Cross-Review (P20)'
check_index 'misnamed entry' "${index/Cross-Review/Review}" \
  "  [gap] AGENTS.md Short-name index names P20 'Review'" \
  '        → fix: use Cross-Review (P20)'
check_index 'missing entry' "${index% · *}." \
  '  [gap] AGENTS.md Short-name index is missing P20' \
  '        → fix: add Cross-Review (P20)'
check_index '21 entries' "${index%.} · Unexpected (P21)." \
  '  [gap] AGENTS.md Short-name index includes unexpected P21' \
  '        → fix: remove Unexpected (P21) and list only P1–P20'

exit "$fail"
