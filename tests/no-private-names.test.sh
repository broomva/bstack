#!/usr/bin/env bash
# tests/no-private-names.test.sh — the shipped plugin names no private client (BRO-4316).
#
# The marketplace entry installs this whole repository, and bstack is listed on a
# public catalog. Client names are checked by SHA-256, so this file does not spell
# the names it keeps out: every window of each line's letters and digits (lower-cased,
# everything else dropped) whose length matches a banned name is hashed, so a name
# inside a longer identifier is found too. The client tracker's ticket keys (a fixed
# prefix, '-' or '_', a number) are refused anywhere in a line. Release history
# (CHANGELOG.md) and dated design specs (specs/) are records of what happened and
# are not scanned.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PASS=0; FAIL=0
pass() { echo "  [ok] $1"; PASS=$((PASS + 1)); }
fail() { echo "  [FAIL] $1"; FAIL=$((FAIL + 1)); }

echo "── no-private-names (BRO-4316) ─────────────────────────────────────"

scan() {  # scan ROOT — print "file:line" for every line holding a private token
    python3 -I - "$1" <<'EOF'
import hashlib, re, subprocess, sys
root = sys.argv[1]
BANNED = {  # length -> sha256 of the lower-cased name
    8: {"8adb0ce65bdb70c8e4b2b10c6c555e065fe0331397c401c1289d8de01dd2dcc5",
        "6dab176d10b528909aa53504c15fb0640bfe4cbc2e48f940fc795cf733a8467d"},
    11: {"8706ff9b22db1ac592bc517f713f04db7a63e9e63d816de90fb8dff26a8e9a3b"},
}
TICKET = re.compile("s" "ti[-_][0-9]+", re.I)


def banned(line):
    flat = re.sub(r"[^a-z0-9]", "", line.lower())
    return any(hashlib.sha256(flat[i:i + n].encode()).hexdigest() in hashes
               for n, hashes in BANNED.items() for i in range(len(flat) - n + 1))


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
        if banned(line) or TICKET.search(line):
            print(f"{rel}:{n}")
EOF
}

hits="$(scan "$REPO")"
if [ -z "$hits" ]; then pass "no private client name or ticket key in the shipped tree"
else fail "private names found:"; echo "$hits" | sed 's/^/      /'; fi

# The check must be able to fail, on each rule separately. The planted lines are
# stored base64-encoded so this file stays clean: a banned name inside a camelCase
# identifier, and a ticket key with an underscore and a prefix glued on.
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
git -C "$T" init -q
printf '%s' 'c2VlIG15R2V0U3RpbXVsdXNSZXBvIGhlcmU=' | base64 -d > "$T/name.md"
printf '%s' 'YnJhbmNoIG15U1RJXzQyIGhlcmU=' | base64 -d > "$T/ticket.md"
echo "nothing to see" > "$T/clean.md"
git -C "$T" add name.md ticket.md clean.md
found="$(scan "$T" | sort | tr '\n' ' ')"
if [ "$found" = "name.md:1 ticket.md:1 " ]; then pass "a planted name and a planted ticket key are each found, a clean file is not"
else fail "planted lines: expected 'name.md:1 ticket.md:1', got '$found'"; fi

echo "no-private-names: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
