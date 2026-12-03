#!/usr/bin/env bash
# tests/no-private-names.test.sh — the shipped plugin names no private client (BRO-4316).
#
# The marketplace entry installs this whole repository, and bstack is listed on a
# public catalog. Client names are checked by SHA-256 of each lower-cased word, so
# this file does not spell the names it keeps out. Release history (CHANGELOG.md)
# and dated design specs (specs/) are records of what happened and are not scanned.
# Ticket keys of the client's tracker (a fixed prefix and a number) are refused too.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PASS=0; FAIL=0
pass() { echo "  [ok] $1"; PASS=$((PASS + 1)); }
fail() { echo "  [FAIL] $1"; FAIL=$((FAIL + 1)); }

echo "── no-private-names (BRO-4316) ─────────────────────────────────────"

scan() {  # scan ROOT — print "file:line" for every private token in tracked files
    python3 -I - "$1" <<'EOF'
import hashlib, re, subprocess, sys
root = sys.argv[1]
BANNED = {
    "8adb0ce65bdb70c8e4b2b10c6c555e065fe0331397c401c1289d8de01dd2dcc5",
    "8706ff9b22db1ac592bc517f713f04db7a63e9e63d816de90fb8dff26a8e9a3b",
}
TICKET = re.compile(r"(?<![a-z0-9])s" r"ti-[0-9]+", re.I)
files = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, check=True).stdout.split(b"\0")
for rel in files:
    rel = rel.decode()
    if not rel or rel == "CHANGELOG.md" or rel.startswith("specs/"):
        continue
    try:
        text = open(f"{root}/{rel}", encoding="utf-8").read()
    except (OSError, UnicodeDecodeError):
        continue
    for n, line in enumerate(text.splitlines(), 1):
        words = re.findall(r"[a-z0-9]+", line.lower())
        if any(hashlib.sha256(w.encode()).hexdigest() in BANNED for w in words) or TICKET.search(line):
            print(f"{rel}:{n}")
EOF
}

hits="$(scan "$REPO")"
if [ -z "$hits" ]; then pass "no private client name or ticket key in the shipped tree"
else fail "private names found:"; echo "$hits" | sed 's/^/      /'; fi

# The check must be able to fail: a planted name in a scratch repo is found.
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
git -C "$T" init -q && printf 'see %s and %s\n' "$(printf '\x67etstimulus')" "$(printf 's\x74i-42')" > "$T/x.md" && git -C "$T" add x.md
if [ "$(scan "$T" | wc -l | tr -d ' ')" = 1 ]; then pass "a planted name and ticket key are found (the check can fail)"
else fail "a planted name was not found"; fi

echo "no-private-names: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
