#!/usr/bin/env bash
# doctor-false-gaps.test.sh (BRO-4249)
#
#   wave    doctor looked for bin/bstack-wave and scripts/wave.py in the
#           workspace; they ship in the bstack install. A pass when the install
#           has them, a gap when it lacks one.
#   skip    the §10 and §11 skip lines name the python3 they checked, so a skip
#           caused by another interpreter first on PATH is visible.
#
# Hermetic: temp dirs only, a temp HOME, inherited git state cleared and
# discovery fenced. Every fixture setup is asserted before it is used. The
# legacy state folder name comes from the path registry, not spelled here.
set -uo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY \
      BSTACK_WORKSPACE BROOMVA_WORKSPACE CDPATH \
      BSTACK_DOCTOR_HOME BSTACK_DOCTOR_USER_SETTINGS   # doctor reads these before $HOME

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$TMP"' EXIT
export GIT_CEILING_DIRECTORIES="$TMP"
fail=0
pass() { echo "  PASS  $1"; }
bad() { echo "  FAIL  $1"; fail=1; }
setup() { "$@" || { echo "  FAIL  setup: $*"; exit 1; }; }

LEGACY="$(python3 -I -c 'import sys, os; sys.path.insert(0, sys.argv[1]); import broomva_paths as b; print([os.path.dirname(r) for r in b.repo_rels("policy") if "broomva" not in r][0])' "$ROOT/scripts")"
setup test -n "$LEGACY"

WS="$TMP/ws"; H="$TMP/home"
setup mkdir -p "$WS" "$H"
setup git -C "$WS" init -q
setup test -d "$WS/.git"
doctor() { HOME="$H" BROOMVA_WORKSPACE="$WS" bash "$1/scripts/doctor.sh" 2>&1; }

# ── wave ────────────────────────────────────────────────────────────────────
DOC="$(doctor "$ROOT")"
if grep -q '\[ok\] P19 mechanism' <<<"$DOC"; then pass "wave: found in the install"; else bad "wave: found in the install"; fi

# each half of the check: scripts/wave.py missing, bin/bstack-wave missing, and
# bin/bstack-wave present but not executable
for case in no-py no-bin no-exec; do
  setup cp -R "$ROOT" "$TMP/install-$case"
  case "$case" in
    no-py)   setup rm "$TMP/install-$case/scripts/wave.py" ;;
    no-bin)  setup rm "$TMP/install-$case/bin/bstack-wave" ;;
    no-exec) setup chmod -x "$TMP/install-$case/bin/bstack-wave"
             setup test ! -x "$TMP/install-$case/bin/bstack-wave" ;;
  esac
  DOC="$(doctor "$TMP/install-$case")"
  if grep -q '\[gap\] P19 mechanism' <<<"$DOC"; then pass "wave: an install with $case is a gap"; else bad "wave: an install with $case is a gap"; fi
done

# ── skip lines ──────────────────────────────────────────────────────────────
# A python3 shim first on PATH that lacks jsonschema and PyYAML; §11 runs only
# when the workspace has a policy.
SHIM="$TMP/shim"
setup mkdir -p "$SHIM" "$WS/$LEGACY"
printf '#!/bin/bash\nfor a in "$@"; do case "$a" in "import jsonschema, yaml"|"import yaml") exit 1;; esac; done\nexec %q "$@"\n' "$(command -v python3)" > "$SHIM/python3"
setup chmod +x "$SHIM/python3"
setup test -x "$SHIM/python3"
printf 'gates: []\n' > "$WS/$LEGACY/policy.yaml"
setup test -s "$WS/$LEGACY/policy.yaml"
DOC="$(PATH="$SHIM:$PATH" doctor "$ROOT")"
if grep -qF "not installed in $SHIM/python3" <<<"$DOC"; then pass "doctor §10: the skip line names the python3 it checked"; else bad "doctor §10: the skip line names the python3 it checked"; fi
if grep -qF "gate-enforcement lint ($SHIM/python3)" <<<"$DOC"; then pass "doctor §11: the skip line names the python3 it checked"; else bad "doctor §11: the skip line names the python3 it checked"; fi

exit "$fail"
