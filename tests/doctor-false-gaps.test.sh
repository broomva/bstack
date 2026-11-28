#!/usr/bin/env bash
# doctor-false-gaps.test.sh (BRO-4249)
#
# Three checks reported gaps on a healthy machine:
#
#   T1-T2  doctor looked for bin/bstack-wave and scripts/wave.py in the
#          workspace. They ship in the bstack install. A pass when the install
#          has them; a gap when the install lacks one.
#   T3-T6  a compacted primer keeps the 20-row primitive table and says
#          "Use `Name (Pn)` when referencing a primitive." instead of the
#          Short-name index line. The table counts when it names all 20; a
#          table missing a row, or a primer without the rule, is still a gap.
#   T7-T8  leverage-sensor.py and leverage-ship-sensor.py, started outside a
#          git repo with no workspace set, wrote to <cwd>/.control. A session
#          started in $HOME created ~/.control. Now they write nothing there.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fail=0
pass() { echo "  PASS  $1"; }
bad() { echo "  FAIL  $1"; fail=1; }

WS="$TMP/ws"
mkdir -p "$WS/.control"
{
  echo "# Primer"
  echo
  echo 'Use `Name (Pn)` when referencing a primitive. The table is the index.'
  echo
  echo "| # | Primitive | Purpose |"
  echo "|---|---|---|"
  for i in $(seq 1 20); do echo "| P$i | **Name$i** | purpose |"; done
} > "$WS/AGENTS.md"
cp "$WS/AGENTS.md" "$WS/CLAUDE.md"

doctor() { BROOMVA_WORKSPACE="$WS" bash "${1:-$ROOT}/scripts/doctor.sh" 2>&1; }

out="$(doctor)"
grep -q '\[ok\] P19 mechanism: bin/bstack-wave + scripts/wave.py present' <<<"$out" \
  && pass "T1 wave found in the install, not the workspace" || bad "T1 wave check"

cp -R "$ROOT" "$TMP/install"
rm -f "$TMP/install/scripts/wave.py"
out2="$(doctor "$TMP/install")"
grep -q '\[gap\] P19 mechanism' <<<"$out2" \
  && pass "T2 install without wave.py is a gap" || bad "T2 missing wave.py not reported"

grep -q '\[ok\] AGENTS.md restates the Name (Pn) naming rule' <<<"$out" \
  && pass "T3 compact naming rule accepted" || bad "T3 compact naming rule"
grep -q '\[ok\] AGENTS.md primitive table names all 20 primitives' <<<"$out" \
  && pass "T4 20-row table accepted" || bad "T4 table"

sed -i.bak '/^| P7 |/d' "$WS/CLAUDE.md"
sed -i.bak 's/Use `Name (Pn)` when referencing a primitive.//' "$WS/AGENTS.md"
out="$(doctor)"
grep -q '\[gap\] CLAUDE.md missing \*\*Short-name index\*\* line (and no primitive table names all 20)' <<<"$out" \
  && pass "T5 a 19-row table is a gap" || bad "T5 19-row table not reported"
grep -q '\[gap\] AGENTS.md missing the Name (Pn) naming rule in prose' <<<"$out" \
  && pass "T6 a primer without the rule is a gap" || bad "T6 missing rule not reported"

NOGIT="$TMP/home"
mkdir -p "$NOGIT"
for s in leverage-sensor.py leverage-ship-sensor.py; do
  (cd "$NOGIT" && env -u BSTACK_WORKSPACE -u BROOMVA_WORKSPACE GIT_CEILING_DIRECTORIES="$TMP" \
     python3 -I "$ROOT/scripts/$s" >/dev/null 2>&1)
  if [ -e "$NOGIT/.control" ]; then bad "T7/T8 $s created .control outside a workspace"
  else pass "T7/T8 $s writes nothing outside a workspace"; fi
done

exit "$fail"
