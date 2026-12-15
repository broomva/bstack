#!/usr/bin/env bash
# skills-install-uses-skill-flag.test.sh — installer contract guard.
# Every roster entry now points at the broomva/skills monorepo (BRO-1584). The
# installer MUST therefore install each with `--skill <name>` — a bare
# `npx skills add broomva/skills` would pull the entire monorepo. Stub npx on PATH
# to verify the default package selector and the targeted install arguments.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PASS=0; FAIL=0
ok()   { PASS=$((PASS + 1)); echo "  [pass] $1"; }
fail() { FAIL=$((FAIL + 1)); echo "  [FAIL] $1"; }

MOCK_DIR="$(mktemp -d)"
LOG="$MOCK_DIR/default.log"
OVERRIDE_LOG="$MOCK_DIR/override.log"
MOCK="$MOCK_DIR/npx"
OVERRIDE="$MOCK_DIR/custom-installer"
trap 'rm -f "$LOG" "$OVERRIDE_LOG" "$MOCK" "$OVERRIDE"; rmdir "$MOCK_DIR"' EXIT
cat > "$MOCK" <<'M'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$NPX_LOG"
M
cp "$MOCK" "$OVERRIDE"
chmod +x "$MOCK" "$OVERRIDE"
: > "$LOG"
: > "$OVERRIDE_LOG"

if env -u BSTACK_NPX_CMD NPX_LOG="$LOG" BSTACK_DIR="$HERE" PATH="$MOCK_DIR:$PATH" \
    "$HERE/bin/bstack-skills" install --all >/dev/null 2>&1; then
  ok "default installer completes with stubbed npx"
else
  fail "default installer failed"
fi

# A nonempty log is required before checking every default invocation.
# The target flag prevents wholesale monorepo installs. The global flag
# makes installed skills visible to bstack status (BRO-1588).
if [ ! -s "$LOG" ] || grep -qvE '^--yes skills@latest add broomva/skills --skill [^ ]+ -g$' "$LOG"; then
  fail "default installer must invoke skills@latest with targeted global flags"
else
  ok "default installer invokes skills@latest with targeted global flags"
fi

# Run a different command and require the same arguments with no npx prefix.
if BSTACK_NPX_CMD="$OVERRIDE" NPX_LOG="$OVERRIDE_LOG" BSTACK_DIR="$HERE" PATH="$MOCK_DIR:$PATH" \
    "$HERE/bin/bstack-skills" install --all >/dev/null 2>&1 &&
    [ -s "$OVERRIDE_LOG" ] &&
    sed 's/^--yes skills@latest add //' "$LOG" | cmp -s - "$OVERRIDE_LOG"; then
  ok "installer override receives the same targeted global arguments"
else
  fail "installer override did not receive the default install arguments"
fi

echo ""
echo "skills-install-uses-skill-flag: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
