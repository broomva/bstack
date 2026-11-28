#!/usr/bin/env bash
# doctor-false-gaps.test.sh (BRO-4249)
#
# Three doctor checks reported gaps on a healthy machine, and two sensors wrote
# workspace state into whatever directory they were started in.
#
#   wave    doctor looked for bin/bstack-wave and scripts/wave.py in the
#           workspace; they ship in the bstack install.
#   rule    §9a: the naming rule may be worded "Use `Name (Pn)` when…" or
#           "…, use the `Name (Pn)` form"; a negation or a reported mention
#           ("Do not use", "asked agents to use") is not the rule.
#   pairs   §9b: every primitive must be paired with its name, by the
#           Short-name index line or by one contiguous primitive table, each
#           naming P1..P20 once.
#   sensor  leverage-sensor.py and leverage-ship-sensor.py, started outside a
#           git repo with no workspace given, created the legacy state folder
#           there (a session started in $HOME made one in $HOME). Now they
#           write nothing, exit 0 for hook-facing modes, and give
#           machine-readable callers a JSON refusal with exit 1.
#   hook    the SessionStart hook and the hook guard no longer fall back to $PWD.
#
# Hermetic: temp dirs only; git discovery is fenced off with
# GIT_CEILING_DIRECTORIES and an environment without GIT_DIR / GIT_WORK_TREE.
# The legacy folder name is read from the path registry, not spelled here.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fail=0
pass() { echo "  PASS  $1"; }
bad() { echo "  FAIL  $1"; fail=1; }
check() { if eval "$2"; then pass "$1"; else bad "$1"; fi; }

STATE_DIRS="$(python3 -I -c 'import sys, os; sys.path.insert(0, sys.argv[1]); import broomva_paths as b; print(" ".join(sorted({os.path.dirname(r) for r in b.repo_rels("policy")})))' "$ROOT/scripts")"
[ -n "$STATE_DIRS" ] || { echo "  FAIL  could not read state folder names from the registry"; exit 1; }

# ── a workspace whose primers we vary ───────────────────────────────────────
WS="$TMP/ws"
mkdir -p "$WS" && git -C "$WS" init -q
table() {  # table <numbers…>: a primitive table with one row per number
  echo "| # | Primitive | Purpose |"
  echo "|---|---|---|"
  for i in "$@"; do echo "| P$i | **Name$i** | purpose |"; done
}
ALL="$(seq 1 20 | tr '\n' ' ')"
NINETEEN="$(seq 1 19 | tr '\n' ' ')"
RULE='Use `Name (Pn)` when referencing a primitive.'
doctor() { BROOMVA_WORKSPACE="$WS" bash "${1:-$ROOT}/scripts/doctor.sh" 2>&1; }
s9() {  # s9 <file> -> the §9 lines doctor printed for that file
  printf '%s\n' "$DOC" | grep -E "^  \[(ok|gap)\] $1 (restates|missing|Short-name|primitive table|pairs)"
}

# case 1: compact rule + full table in AGENTS.md; template wording in CLAUDE.md
{ echo "$RULE"; echo; table $ALL; } > "$WS/AGENTS.md"
{ sed -n '/use the `Name (Pn)` form/p' "$ROOT/assets/templates/AGENTS.md.template"
  grep '^\*\*Short-name index\*\*' "$ROOT/assets/templates/AGENTS.md.template"; } > "$WS/CLAUDE.md"
DOC="$(doctor)"
check "wave: found in the install" "grep -q '\[ok\] P19 mechanism' <<<\"\$DOC\""
check "rule: 'Use \`Name (Pn)\` when…' passes" "s9 AGENTS.md | grep -q 'restates the Name (Pn) naming rule'"
check "rule: the template's '…, use the \`Name (Pn)\` form' passes" "s9 CLAUDE.md | grep -q 'restates the Name (Pn) naming rule'"
check "pairs: a full table passes" "s9 AGENTS.md | grep -q '\[ok\] AGENTS.md primitive table names all 20'"
check "pairs: the template's index passes" "s9 CLAUDE.md | grep -q '\[ok\] CLAUDE.md Short-name index names all 20'"

# case 2: negated rule; 19 rows plus P20 in a separate table
{ echo 'Do not use `Name (Pn)` when referencing a primitive.'; table $NINETEEN; echo; echo "## Archive"; table 20; } > "$WS/AGENTS.md"
{ echo 'The old primer asked agents to use `Name (Pn)` when referencing a primitive.'
  echo "$RULE"; table $NINETEEN; echo "| P19 | **Name P20** | x |"; } > "$WS/CLAUDE.md"
DOC="$(doctor)"
check "rule: 'Do not use…' is a gap" "s9 AGENTS.md | grep -q '\[gap\] AGENTS.md missing the Name (Pn) naming rule'"
check "pairs: P20 in another table is a gap" "s9 AGENTS.md | grep -q '\[gap\] AGENTS.md pairs no full set'"
check "pairs: P20 inside a bold name is a gap" "s9 CLAUDE.md | grep -q '\[gap\] CLAUDE.md pairs no full set'"

# case 3: a reported mention only; P1..P19 + P21; a duplicate row
{ echo 'The old primer asked agents to use `Name (Pn)` when referencing a primitive.'; table $NINETEEN 21; } > "$WS/AGENTS.md"
{ echo "$RULE"; table $ALL 7; } > "$WS/CLAUDE.md"
DOC="$(doctor)"
check "rule: a reported mention is a gap" "s9 AGENTS.md | grep -q '\[gap\] AGENTS.md missing the Name (Pn) naming rule'"
check "pairs: P21 in place of P20 is a gap" "s9 AGENTS.md | grep -q '\[gap\] AGENTS.md pairs no full set'"
check "pairs: a duplicate row is a gap" "s9 CLAUDE.md | grep -q '\[gap\] CLAUDE.md pairs no full set'"

# case 4: a stale index beside a full table; an index with a duplicate in place of P20
{ echo "$RULE"; echo '**Short-name index**: Bridge (P1).'; table $ALL; } > "$WS/AGENTS.md"
{ echo "$RULE"; printf '**Short-name index**:'; for i in $NINETEEN 7; do printf ' N (P%s) ·' "$i"; done; echo; } > "$WS/CLAUDE.md"
DOC="$(doctor)"
check "pairs: a full table passes beside a stale index" "s9 AGENTS.md | grep -q '\[ok\] AGENTS.md primitive table names all 20'"
check "pairs: an index with a duplicate in place of P20 is a gap" "s9 CLAUDE.md | grep -q '\[gap\] CLAUDE.md pairs no full set'"

# wave missing from the install
cp -R "$ROOT" "$TMP/install"
rm -f "$TMP/install/scripts/wave.py"
DOC="$(doctor "$TMP/install")"
check "wave: an install without wave.py is a gap" "grep -q '\[gap\] P19 mechanism' <<<\"\$DOC\""

# ── sensors and hooks outside a workspace ───────────────────────────────────
noenv() { env -u BSTACK_WORKSPACE -u BROOMVA_WORKSPACE -u GIT_DIR -u GIT_WORK_TREE \
          GIT_CEILING_DIRECTORIES="$TMP" "$@"; }
empty() { [ -z "$(ls -A "$1")" ]; }
unchanged() { [ "$(find "$1" -type f | wc -l | tr -d ' ')" = 0 ]; }

for s in leverage-sensor.py leverage-ship-sensor.py; do
  d="$TMP/home-${s%.py}"; mkdir -p "$d"
  (cd "$d" && noenv python3 -I "$ROOT/scripts/$s" >"$TMP/out" 2>"$TMP/err"); rc=$?
  check "$s: exit 0 outside a workspace" "[ $rc = 0 ]"
  check "$s: says why on stderr" "grep -q 'no workspace' '$TMP/err'"
  check "$s: writes nothing outside a workspace" "empty '$d'"
  (cd "$d" && noenv python3 -I "$ROOT/scripts/$s" --json >"$TMP/out" 2>/dev/null); rc=$?
  check "$s --json: exit 1 with a JSON refusal" "[ $rc = 1 ] && python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d[\"workspace\"] is None and d[\"error\"] else 1)' '$TMP/out'"
  # $HOME holding the machine root and a stale legacy folder is still not a workspace
  for sd in $STATE_DIRS; do mkdir -p "$d/$sd"; done
  (cd "$d" && HOME="$d" noenv python3 -I "$ROOT/scripts/$s" >/dev/null 2>&1)
  check "$s: writes nothing into \$HOME's state folders" "unchanged '$d'"
done

d="$TMP/home-closure"; mkdir -p "$d"
(cd "$d" && noenv python3 -I "$ROOT/scripts/leverage-sensor.py" --closure >"$TMP/out" 2>/dev/null); rc=$?
check "leverage-sensor.py --closure: exit 1 with closed=false" "[ $rc = 1 ] && python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))[\"closed\"] is False else 1)' '$TMP/out'"

d="$TMP/home-fixture"; mkdir -p "$d"; echo '[]' > "$TMP/prs.json"
(cd "$d" && noenv python3 -I "$ROOT/scripts/leverage-ship-sensor.py" --fixture "$TMP/prs.json" --config-json '{"repos":[]}' --json >"$TMP/out" 2>/dev/null); rc=$?
check "ship --fixture --config-json: still runs without a workspace" "[ $rc = 0 ] && python3 -c 'import json,sys; json.load(open(sys.argv[1]))' '$TMP/out' && empty '$d'"

# positive control: a governed directory that is not $HOME is still measured
g="$TMP/governed"; mkdir -p "$g"; for sd in $STATE_DIRS; do mkdir -p "$g/$sd"; done
(cd "$g" && noenv python3 -I "$ROOT/scripts/leverage-sensor.py" --json >"$TMP/out" 2>/dev/null)
check "leverage-sensor.py: a governed non-git directory is still measured" "python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get(\"workspace\") == sys.argv[2] else 1)' '$TMP/out' \"\$(cd '$g' && pwd -P)\" || python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get(\"workspace\") == sys.argv[2] else 1)' '$TMP/out' '$g'"

d="$TMP/home-hooks"; mkdir -p "$d"
for sd in $STATE_DIRS; do mkdir -p "$d/$sd"; done
# The hook runs the sensors beside it; stubs record whether it called them at all
# (the first call is synchronous, so the check does not race the background one).
H="$TMP/hookcopy"; mkdir -p "$H"
cp "$ROOT/scripts/knowledge-wakeup-hook.sh" "$H/"
for s in leverage-sensor.py leverage-ship-sensor.py; do
  printf 'import sys\nopen(%s, "a").write(" ".join(sys.argv) + "\\n")\n' "'$TMP/called'" > "$H/$s"
done
(cd "$d" && HOME="$d" noenv bash "$H/knowledge-wakeup-hook.sh" >/dev/null 2>&1); rc=$?
check "wakeup hook: in \$HOME, exit 0 and runs no sensor" "[ $rc = 0 ] && [ ! -e '$TMP/called' ] && unchanged '$d'"
(cd "$d" && HOME="$d" noenv bash "$ROOT/hooks/bstack-hook-guard.sh" touch "$d/ran" >/dev/null 2>&1)
check "hook guard: in \$HOME, runs nothing" "[ ! -e '$d/ran' ]"

exit "$fail"
