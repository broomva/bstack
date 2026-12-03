#!/usr/bin/env bash
# tests/no-private-names.test.sh — the shipped plugin names no private client (BRO-4316).
#
# The marketplace entry installs this whole repository, and bstack is listed on a
# public catalog. Private names exist here only as SHA-256 hashes, in no reversible
# form:
#   - names: every window of each line's letters and digits (lower-cased, all else
#     dropped) whose length matches a banned name is hashed, so a name inside a
#     longer identifier is found;
#   - ticket keys: every "<2-5 letters>-<digits>" or "<letters>_<digits>" is found and
#     its prefix hashed.
# File paths are checked as well as contents. Release history (CHANGELOG.md) and dated
# design specs (specs/) are records of what happened and are not scanned. The self-test
# plants a synthetic name and prefix and passes their hashes in NPN_EXTRA.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PASS=0; FAIL=0
pass() { echo "  [ok] $1"; PASS=$((PASS + 1)); }
fail() { echo "  [FAIL] $1"; FAIL=$((FAIL + 1)); }

echo "── no-private-names (BRO-4316) ─────────────────────────────────────"

scan() {  # scan ROOT — print "file:line" (line 0 = the path) for every private token
    python3 -I - "$1" <<'EOF'
import hashlib, os, re, subprocess, sys
root = sys.argv[1]
NAMES = {
    "8adb0ce65bdb70c8e4b2b10c6c555e065fe0331397c401c1289d8de01dd2dcc5",
    "8706ff9b22db1ac592bc517f713f04db7a63e9e63d816de90fb8dff26a8e9a3b",
    "6dab176d10b528909aa53504c15fb0640bfe4cbc2e48f940fc795cf733a8467d",
}
PREFIXES = {"06ba2682508e23472748ecb0eb30e48bd75544cff944139f1267829622757612"}
for item in filter(None, os.environ.get("NPN_EXTRA", "").split(",")):
    kind, digest = item.split(":")
    (NAMES if kind == "name" else PREFIXES).add(digest)
LENGTHS = range(3, 17)
TICKET = re.compile(r"([a-z]{2,5})[-_][0-9]+", re.I)
h = lambda s: hashlib.sha256(s.encode()).hexdigest()


def private(line):
    flat = re.sub(r"[^a-z0-9]", "", line.lower())
    if any(h(flat[i:i + n]) in NAMES for n in LENGTHS for i in range(len(flat) - n + 1)):
        return True
    return any(h(m.group(1).lower()[-k:]) in PREFIXES
               for m in TICKET.finditer(line) for k in range(2, len(m.group(1)) + 1))


files = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, check=True).stdout.split(b"\0")
for rel in files:
    rel = rel.decode()
    if not rel or rel == "CHANGELOG.md" or rel.startswith("specs/"):
        continue
    if private(rel):
        print(f"{rel}:0")
    try:
        text = open(f"{root}/{rel}", encoding="utf-8", errors="replace").read()
    except OSError:
        continue
    for n, line in enumerate(text.splitlines(), 1):
        if private(line):
            print(f"{rel}:{n}")
EOF
}

hits="$(scan "$REPO")"; rc=$?
if [ "$rc" -ne 0 ]; then fail "the scan itself failed (exit $rc)"
elif [ -z "$hits" ]; then pass "no private client name or ticket key in the shipped tree"
else fail "private names found:"; echo "$hits" | sed 's/^/      /'; fi

# The check must be able to fail, on each rule separately, with synthetic tokens:
# a name inside a camelCase identifier, a ticket key with '_' and a prefix glued on,
# a name in a file path, and a name inside a file that is not valid UTF-8.
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
git -C "$T" init -q
echo "see myExampleClientRepo here" > "$T/name.md"
echo "branch myEXA_42 here" > "$T/ticket.md"
echo "clean contents" > "$T/notes-exampleclient.md"
echo "nothing to see" > "$T/clean.md"
printf '\377 blob with exampleclient inside\n' > "$T/blob.dat"   # not valid UTF-8
git -C "$T" add -A
export NPN_EXTRA="name:1d27fdce5f127c274f224a7fd3ce96fb3bd25d2eb71cb1d346f836827cfea43e,prefix:4968d0cf3b24d26d1d37f6f9a34aa0aa8ce76a5ca80fe9b63d7e7ca51c884417"
found="$(scan "$T" | sort | tr '\n' ' ')"; rc=$?
unset NPN_EXTRA
if [ "$rc" -eq 0 ] && [ "$found" = "blob.dat:1 name.md:1 notes-exampleclient.md:0 ticket.md:1 " ]; then
    pass "a planted name, ticket key, file path and non-UTF-8 file are each found; a clean file is not"
else fail "planted: expected 'blob.dat:1 name.md:1 notes-exampleclient.md:0 ticket.md:1', got '$found' (exit $rc)"; fi

echo "no-private-names: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
