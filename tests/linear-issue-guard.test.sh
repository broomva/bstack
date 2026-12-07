#!/usr/bin/env bash
# tests/linear-issue-guard.test.sh — Verify bstack ticket CLI + scripts/linear_issue_guard.py (P3).
set -euo pipefail
unset CDPATH

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PASS=0; FAIL=0
ok() { echo "  [ok] $1"; PASS=$((PASS + 1)); }
bad() { echo "  [FAIL] $1"; FAIL=$((FAIL + 1)); }

echo "── linear-issue-guard (P3) ────────────────────────────"
if py_out="$(python3 -I "$REPO/tests/test_linear_issue_guard.py" 2>&1)"; then
  ok "python unit & mock-transport suite passes"
else
  printf '%s\n' "$py_out" >&2
  bad "python unit & mock-transport suite failed"
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

cat >"$TMP/good.json" <<'JSON'
{
  "title": "Add guarded issue creation validator for workspace",
  "brief": "Enforce actionable content, active project binding, human ownership or Triage routing, and duplicate detection before creating any ticket.",
  "verify": "Run bash tests/linear-issue-guard.test.sh and confirm all assertions pass with exit code 0.",
  "project": "Workspace Governance",
  "owner": "owner@example.com",
  "labels": ["governance"],
  "estimate": 2
}
JSON

cat >"$TMP/bad.json" <<'JSON'
{
  "title": "Add guarded issue creation validator for workspace",
  "brief": "Enforce actionable content, active project binding, human ownership or Triage routing, and duplicate detection before creating any ticket.",
  "verify": "Run bash tests/linear-issue-guard.test.sh and confirm all assertions pass with exit code 0.",
  "project": "Workspace Governance",
  "owner": "",
  "labels": ["governance"],
  "estimate": 2
}
JSON

if "$REPO/bin/bstack" ticket validate "$TMP/good.json" >/dev/null 2>&1; then
  ok "bstack ticket validate accepts compliant draft"
else
  bad "bstack ticket validate rejected compliant draft"
fi

if ! "$REPO/bin/bstack" ticket validate "$TMP/bad.json" >/dev/null 2>&1; then
  ok "bstack ticket validate rejects draft missing owner/Triage"
else
  bad "bstack ticket validate allowed draft missing owner/Triage"
fi

echo "linear-issue-guard: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
