#!/usr/bin/env bash
# skill-selfwarn-banner.test.sh — BRO-1633.
#
# Explain the supported bootstrap path and distinguish it from file copying
# even with the remote root-directory copy fix in current skills releases.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILL="$HERE/SKILL.md"

PASS=0; FAIL=0; FAILED=()
ok()   { PASS=$((PASS + 1)); echo "  [pass] $1"; }
fail() { FAIL=$((FAIL + 1)); FAILED+=("$1"); echo "  [FAIL] $1"; }

[ -f "$SKILL" ] || { echo "no SKILL.md at $SKILL"; exit 2; }

# The banner must appear near the TOP (first ~15 lines) so it's the first thing an
# agent reads when the lone SKILL.md loads.
HEAD="$(head -20 "$SKILL")"

if printf '%s' "$HEAD" | grep -q 'SELF-WARNING BANNER'; then
  ok "self-warning banner marker present near top of SKILL.md"
else
  fail "self-warning banner marker missing from the top of SKILL.md"
fi

if printf '%s' "$HEAD" | grep -Fq 'skills add broomva/bstack` is unsupported for workspace setup'; then
  ok "banner draws the workspace setup boundary even when supporting files are present"
else
  fail "banner must explain that installing the repository as a skill leaves workspace setup incomplete"
fi

if printf '%s' "$HEAD" | grep -q 'Skills 1.5.18'; then
  ok "banner acknowledges the upstream copy fix"
else
  fail "banner should identify the upstream copy fix"
fi

# The supported bootstrap command must be present.
if printf '%s' "$HEAD" | grep -qE 'git clone https://github.com/broomva/bstack.*\./bin/bstack bootstrap'; then
  ok "banner gives the clone-install fix command"
else
  fail "banner missing the 'git clone …/bstack' fix command"
fi

echo ""
echo "skill-selfwarn-banner: $PASS passed, $FAIL failed"
if [ "$FAIL" -ne 0 ]; then
  printf '  - %s\n' "${FAILED[@]}"
  exit 1
fi
