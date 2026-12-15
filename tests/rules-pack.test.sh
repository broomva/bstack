#!/usr/bin/env bash
# tests/rules-pack.test.sh — BRO-4147. `bstack bootstrap` ends with a rule registry that
# replays the control gate it wired, and each row bstack ships (references/rules-pack.yaml)
# fails when the gate stops refusing what the row replays.
#
# The replay and read-only status are done by the `correct` skill (broomva/skills).
# $BSTACK_TEST_CORRECT (CI) or $BSTACK_CORRECT names its correct.py. Otherwise the
# installed skill is used. The test requires a copy with `init --pack` and `status`.
#
# Every case bootstraps an empty scratch repository under a scratch HOME, so the machine's
# installed plugin and skills do not decide the result, and the workspaces, homes and
# logs are all in the test's own directory. That is all the test promises about where it
# writes: Python writes a bytecode cache beside any module it imports (this checkout's
# scripts, the skill's, PyYAML's), `-I` leaves no variable that turns that off, and the test
# does not try to.
# bootstrap wires hooks two ways (BRO-1929): by hand, or six of
# them through the bstack plugin when one is installed. Both are run here: an earlier
# version of this test ran only the way the author's machine took and passed while the
# other failed.
set -uo pipefail
unset CDPATH   # with it set, `cd` prints the directory it chose

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EXPECTED_ASSERTIONS=178
PASS=0; FAIL=0; FAILED=()
pass() { echo "  [ok] $1"; PASS=$((PASS + 1)); }
fail() { echo "  [FAIL] $1"; FAIL=$((FAIL + 1)); FAILED+=("$1"); }
# is <label> <command...>: one assertion, passed when the command succeeds.
is() { local label="$1"; shift; if "$@"; then pass "$label"; else fail "$label"; fi; }
has() { grep -qF -- "$2" "$1"; }
lacks() { [ -f "$1" ] && ! grep -qF -- "$2" "$1"; }   # a file that is not there lacks nothing
# row <file> <status> <id>: the replay printed that status for that row.
row() { grep -qE "^ *$2 +[a-z]+ +$3( |\$)" "$1"; }

echo "── rules-pack (BRO-4147) ──────────────────────────────"

# Git reads no configuration from outside the test: a global hooksPath or template on the
# machine must not decide whether a scratch repository gets its first commit.
# Nor may a git variable of the caller redirect one: GIT_INDEX_FILE or GIT_DIR set outside
# would make the fixtures write there. Every GIT_* variable is dropped first.
for name in $(compgen -v | grep -E '^GIT_' || true); do unset "$name"; done
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
# Nor does a bstack switch the caller happens to have set (BSTACK_NO_PLUGIN=1 turned the
# plugin case into the other one): save the named skill, then drop every BSTACK_* and
# BROOMVA_* variable. Each case sets what it needs.
CORRECT="${BSTACK_TEST_CORRECT:-${BSTACK_CORRECT:-}}"
for name in $(compgen -v | grep -E '^(BSTACK_|BROOMVA_)' || true); do
    unset "$name"
done
REAL_SETTINGS="${HOME:-/nonexistent}/.claude/settings.json"
real_settings_sum() { if [ -f "$REAL_SETTINGS" ]; then cksum <"$REAL_SETTINGS"; else echo none; fi; }
REAL_SETTINGS_BEFORE="$(real_settings_sum)"

if [ -z "$CORRECT" ]; then
    for candidate in "${HOME:-/nonexistent}/.claude/skills/correct/scripts/correct.py" \
                     "${HOME:-/nonexistent}/.agents/skills/correct/scripts/correct.py"; do
        if [ -f "$candidate" ] && grep -qF -- '--pack' "$candidate" &&
            grep -qF -- 'correct.py status' "$candidate"; then
            CORRECT="$candidate"
            break
        fi
    done
fi
if [ ! -f "$CORRECT" ] || ! grep -qF -- '--pack' "$CORRECT" || ! grep -qF -- 'correct.py status' "$CORRECT"; then
    echo "  [FAIL] no copy of the correct skill with init --pack and status (path: '$CORRECT')" >&2
    echo "         install it: npx skills add broomva/skills --skill correct -g" >&2
    exit 1
fi
echo "  using $CORRECT"

# Named by its physical path: a TMPDIR spelled with `..` or a link would make the paths the
# test compares differ from the ones the scripts print.
TMP="$(cd "$(mktemp -d)" && pwd -P)" || exit 1
trap 'rm -rf "$TMP"' EXIT
# The rule runner makes its scratch directories under TMPDIR. Kept inside this test's own
# directory, they go with it even when a run is stopped half way.
export TMPDIR="$TMP/tmp"
mkdir -p "$TMPDIR"
OUT="$TMP/out"
PACK="$REPO/references/rules-pack.yaml"
SCRIPT="$REPO/scripts/rules-registry.sh"
CLI="$REPO/bin/bstack"

# shellcheck source=scripts/lib/broomva-paths.sh
. "$REPO/scripts/lib/broomva-paths.sh"
policy_of() { broomva_repo_path policy "$1"; }
registry_of() { echo "$(dirname "$(policy_of "$1")")/rules.yaml"; }

new_ws() {
    local ws="$TMP/$1"
    mkdir -p "$ws"
    (
        cd "$ws" && git init -q
        git -c user.email=t@t -c user.name=t commit -q --allow-empty -m init
        git checkout -q -b work
    ) >/dev/null 2>&1
    # A fixture without a first commit on a work branch is not the case under test.
    if [ "$(git -C "$ws" symbolic-ref --short HEAD 2>/dev/null)" != work ] || ! git -C "$ws" rev-parse --verify -q HEAD >/dev/null; then
        echo "  [FAIL] could not build the scratch repository $ws" >&2
        exit 1
    fi
    echo "$ws"
}
# new_home <name>: an empty HOME. The skill's runner imports PyYAML and looks for it in the
# user site, which moves with HOME; when that is where this machine keeps PyYAML, the new
# home's user site gets a copy of the package (-L: one that is a link is copied as files).
# No settings, skills or plugins of the real home are visible.
new_home() {
    local home="$TMP/$1" real_yaml new_site
    mkdir -p "$home"
    if ! HOME="$home" python3 -I -c 'import site, sys; sys.path.append(site.getusersitepackages()); import yaml' 2>/dev/null; then
        real_yaml="$(python3 -c 'import os, yaml; print(os.path.dirname(yaml.__file__))' 2>/dev/null)"
        new_site="$(HOME="$home" python3 -I -c 'import site; print(site.getusersitepackages())')"
        if [ -n "$real_yaml" ] && [ "${new_site#"$home"/}" != "$new_site" ]; then
            mkdir -p "$new_site" && cp -RL "$real_yaml/" "$new_site/yaml"
        fi
    fi
    echo "$home"
}
# The home every case runs under unless it names another: no plugin, no skills.
HOME_PLAIN="$(new_home home)"
if ! HOME="$HOME_PLAIN" python3 -I -c 'import site, sys; sys.path.append(site.getusersitepackages()); import yaml' 2>/dev/null; then
    echo "  [FAIL] PyYAML is not importable under a scratch HOME, so the replay cannot run" >&2
    exit 1
fi
# scratch <path>: stop the whole test unless the path is a scratch repository of this run.
# bootstrap given an empty workspace falls back to the current directory, which is the
# checkout under test: a fixture that failed must never lead there.
scratch() {
    case "$1" in
        "$TMP"/?*) [ -d "$1/.git" ] && return 0 ;;
    esac
    echo "  [FAIL] not a scratch repository of this test: '$1'" >&2
    exit 1
}
# Copy the bootstrapped repository exactly as another checkout would receive it.
copy_ws() {
    local to="$TMP/$2"
    cp -R "$1" "$to" || exit 1
    echo "$to"
}
# boot <workspace> [VAR=value ...]: bootstrap it in full (hooks and the control loop; only
# the skill downloads are skipped); the log is <workspace>.log.
boot() {
    local ws="$1"; shift
    scratch "$ws"
    env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$ws" BSTACK_SKIP_SKILLS=1 "$@" \
        bash "$REPO/scripts/bootstrap.sh" >"$ws.log" 2>&1
}
# replay <workspace>: call the skill's `check` directly; output in $OUT, status in $RC.
replay() {
    scratch "$1"
    RC=0
    env HOME="$HOME_PLAIN" python3 -I "$CORRECT" check --root "$1" >"$OUT" 2>&1 || RC=$?
}
# run_in <workspace> <command...>: run with the scratch HOME and skill; capture OUT and RC.
run_in() {
    local ws="$1"; shift
    scratch "$ws"
    RC=0
    env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$ws" "$@" >"$OUT" 2>&1 || RC=$?
}
# run_script <workspace> [VAR=value ...]: run the wrapper with its default command.
run_script() {
    local ws="$1"; shift
    run_in "$ws" env "$@" bash "$SCRIPT"
}
# tree_of <dir>: every path outside .git, and a checksum of every file's content.
tree_of() { (cd "$1" && find . -path ./.git -prune -o -print | sort && find . -path ./.git -prune -o -type f -exec cksum {} + | sort); }
commit_all() {
    git -C "$1" add -A
    git -C "$1" -c user.email=t@t -c user.name=t commit -q -m "$2" >/dev/null 2>&1
}
wired() { grep -qF -- "$2" "$1/.claude/settings.json"; }
# gate_matchers <workspace>: the matchers of the blocks that run the control gate, sorted.
gate_matchers() {
    python3 - "$1/.claude/settings.json" <<'PY'
import json, sys
blocks = json.load(open(sys.argv[1])).get("hooks", {}).get("PreToolUse", [])
print(" ".join(sorted(b.get("matcher", "") for b in blocks
                      if any("control-gate-hook.sh" in h.get("command", "") for h in b.get("hooks", [])))))
PY
}
# The ids of the pack's rows at a level ("hook" or "gap"), read from the pack itself, so a
# row added to the pack is asserted here without an edit.
pack_ids() {
    python3 - "$PACK" "$1" <<'PY'
import sys, yaml
for rule in yaml.safe_load(open(sys.argv[1]))["rules"]:
    if rule["level"] == sys.argv[2]:
        print(rule["id"])
PY
}
HOOK_ROWS="$(pack_ids hook)"
GAP_ROWS="$(pack_ids gap)"

# ── 0. Each rule quotes the pattern the gate enforces, character for character ──
# A rule that says more than its pattern does is the defect two review rounds found in
# this pack. The rules now quote the patterns; this holds the quotes to the gate's source.
echo "0. the rules quote the gate's patterns"
# quotes_match <gate script> <pack> <expected number of gate patterns>: 0 when every
# pattern of the gate is quoted by a hook rule of the pack and every quote is a pattern of
# the gate; else 1 with the differences on stdout.
quotes_match() {
    python3 - "$1" "$2" "$3" <<'PY'
import re, sys, yaml
gate, pack, expected = open(sys.argv[1], encoding="utf-8").read(), yaml.safe_load(open(sys.argv[2], encoding="utf-8")), int(sys.argv[3])
patterns = re.findall(r'^\s+\(r"(.+)",\s+"G\d: [^"]+"\),?\s*$', gate, re.M)
quoted = [q for rule in pack["rules"] if rule["level"] == "hook" for q in re.findall(r"`([^`]+)`", rule["rule"])]
problems = []
if len(patterns) != expected:
    problems.append(f"the gate has {len(patterns)} pattern(s) this test can read, {expected} expected")
problems += [f"the gate enforces {p!r} and no rule quotes it" for p in patterns if p not in quoted]
problems += [f"a rule quotes {q!r}, which is not a pattern of the gate" for q in quoted if q not in patterns]
print("\n".join(problems))
sys.exit(1 if problems else 0)
PY
}
quotes_match "$REPO/scripts/control-gate-hook.sh" "$PACK" 9 >"$OUT" 2>&1; RC=$?
[ "$RC" -eq 0 ] || cat "$OUT"
is "all nine patterns of the gate are quoted by the rules, and nothing else is" test "$RC" -eq 0
# The check can fail: a gate whose pattern changed, and a pack that quotes a pattern the gate lacks.
python3 - "$REPO/scripts/control-gate-hook.sh" "$TMP/gate-changed.sh" "$PACK" "$TMP/pack-changed.yaml" <<'PY'
import sys
gate = open(sys.argv[1], encoding="utf-8").read()
assert gate.count(r'r"\.pem$"') == 1
open(sys.argv[2], "w", encoding="utf-8").write(gate.replace(r'r"\.pem$"', r'r"\.pem"'))
pack = open(sys.argv[3], encoding="utf-8").read()
assert pack.count("`credentials`, `(^|/)id_rsa") == 1
open(sys.argv[4], "w", encoding="utf-8").write(pack.replace("`credentials`, `(^|/)id_rsa", "`credentials\\.json$`, `(^|/)id_rsa"))
PY
quotes_match "$TMP/gate-changed.sh" "$PACK" 9 >"$OUT" 2>&1; RC=$?
is "a pattern changed in the gate and not in the pack fails this check" test "$RC" -eq 1 -a "$(grep -c 'no rule quotes it' "$OUT")" = 1
quotes_match "$REPO/scripts/control-gate-hook.sh" "$TMP/pack-changed.yaml" 9 >"$OUT" 2>&1; RC=$?
is "a rule that quotes a pattern the gate does not have fails this check" test "$RC" -eq 1 -a "$(grep -c 'is not a pattern of the gate' "$OUT")" = 1

# ── 1. A fresh bootstrap ends with a registry whose every row replays ────────
echo "1. fresh bootstrap, every hook wired by hand (no plugin)"
WS="$(new_ws fresh)" || exit 1
is "bootstrap exits 0" boot "$WS"
unwired=""
for hook in control-gate-hook.sh role-x-intake-hook.sh conversation-bridge-hook.sh autonomous-posture-hook.sh \
            arc-continuation-hook.sh leverage-sensor.py l3-stability-pretool-hook.sh; do
    wired "$WS" "$hook" || unwired="$unwired $hook"
done
is "all seven of bstack's blocking-event hooks are in the settings file (missing:${unwired:- none})" test -z "$unwired"
is "the git pre-commit hook file is written" test -f "$WS/.githooks/pre-commit"
is "bootstrap says the registry replays" has "$WS.log" "rule registry: replayed, and no row failed."
is "bootstrap shows the skill's notice that edits on main and master are refused" has "$WS.log" "an edit on main or master in this repository is refused"
is "without the plugin, bootstrap adds no note about hooks the replay could not see" lacks "$WS.log" "BRO-3811"
is "the registry was written beside the policy" test -f "$(registry_of "$WS")"
replay "$WS"
is "the skill's own check of that workspace exits 0" test "$RC" -eq 0
is "feature map proof and control replay" row "$OUT" PASS feature-map-coverage
is "suppression proof and control replay" row "$OUT" PASS no-unbounded-suppressions
is "five hook rows and two gap rows come from the pack" test "$(echo "$HOOK_ROWS" | wc -l | tr -d ' ')/$(echo "$GAP_ROWS" | wc -l | tr -d ' ')" = "5/2"
missing=""
for id in $HOOK_ROWS; do row "$OUT" PASS "$id" || missing="$missing $id"; done
is "every hook row of the pack is replayed and passes (missing:${missing:- none})" test -z "$missing"
missing=""
for id in $GAP_ROWS; do row "$OUT" GAP "$id" || missing="$missing $id"; done
is "each gap row is reported as a gap, not as a pass (missing:${missing:- none})" test -z "$missing"
is "the starter row replays too" row "$OUT" PASS branch-first
is "every blocking hook and git hook is accounted for" row "$OUT" PASS registry-completeness
is "nothing failed" lacks "$OUT" "FAIL"
is "the control gate is registered for Bash, Edit, MultiEdit and Write" test "$(gate_matchers "$WS")" = "Bash Edit MultiEdit Write"
is "the policy carries gates.hard" grep -q '^  hard: \[\]$' "$(policy_of "$WS")"
is "the replay prints a count of known misses for a row that has them" grep -qE 'no-catastrophic-delete +5 known miss' "$OUT"
is "and a count of two for the force-push row" grep -qE 'no-force-push +2 known miss' "$OUT"

# Everything below removes something and expects a row to fail. That means nothing unless
# the starting point is green.
if [ "$FAIL" -gt 0 ]; then
    echo ""
    echo "rules-pack: the fresh bootstrap is not green ($FAIL failed), so the cases that break it were not run" >&2
    printf '  failed: %s\n' "${FAILED[@]}" >&2
    exit 1
fi

# ── 2. A second bootstrap writes nothing new ─────────────────────────────────
# The tree committed here already holds scripts/__pycache__, which the skill's starter hook
# leaves when it is replayed (BRO-4185); "unchanged" is measured against that tree.
echo "2. second bootstrap"
commit_all "$WS" bootstrapped
# Relocate the committed tree. Hide the original while the hook replays so an
# old absolute command cannot accidentally pass against a still-live script.
git clone -q "$WS" "$TMP/moved checkout" || exit 1
mv "$WS" "$WS.hidden" || exit 1
replay "$TMP/moved checkout"
is "the relocated control gate refuses the force-push proof" row "$OUT" PASS no-force-push
is "the relocated registry replays" test "$RC" -eq 0
git -C "$TMP/moved checkout" grep -alF -- "$TMP" HEAD >"$TMP/path-leaks"
is "no committed file embeds the scratch path" test "$?" -eq 1
mv "$WS.hidden" "$WS" || exit 1
# Simulate an upgrade from a bootstrap that embedded an obsolete checkout.
python3 - "$WS/.claude/settings.json" <<'PYFIX'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
settings = json.loads(path.read_text())
for blocks in settings["hooks"].values():
    for block in blocks:
        for hook in list(block["hooks"]):
            if hook.get("_bstack_primitive") == "P2":
                hook["command"] = "/old checkout/scripts/control-gate-hook.sh"
                block["hooks"].append(dict(hook, _bstack_primitive="legacy"))
                del hook["_bstack_primitive"]
path.write_text(json.dumps(settings))
PYFIX
is "bootstrap migrates duplicate dead gate entries to the committed portable settings" \
    test "$(boot "$WS"; echo $?; git -C "$WS" diff -- .claude/settings.json)" = "0"
# Registries written by the previous release name these hooks by basename.
is "upgrade retains the hook names an existing registry classifies" python3 - "$WS/.claude/settings.json" <<'PYHOOK'
import json, sys
settings = json.load(open(sys.argv[1]))
names = {h["command"].split(" --")[0].split("/")[-1]
         for blocks in settings["hooks"].values() for block in blocks for h in block["hooks"]}
assert {"role-x-intake-hook.sh", "autonomous-posture-hook.sh", "arc-continuation-hook.sh",
        "leverage-sensor.py", "l3-stability-pretool-hook.sh"} <= names
PYHOOK
# manifest <dir>: every file under it, ignored ones too, with its content hash; .git and
# scripts/__pycache__ (above) aside.
manifest() {
    python3 -I - "$1" <<'PY'
import hashlib, os, sys
root, lines = sys.argv[1], []
def fail(err):  # a folder that cannot be listed stops the manifest
    raise err
for top, dirs, files in os.walk(root, onerror=fail):
    rel = os.path.relpath(top, root)
    dirs[:] = [d for d in dirs if not (rel == "." and d == ".git") and not (rel == "scripts" and d == "__pycache__")]
    for name in files:
        path = os.path.join(top, name)
        with open(path, "rb") as fh:  # an unreadable file stops the manifest
            lines.append(repr(os.path.relpath(path, root)) + " " + hashlib.sha256(fh.read()).hexdigest())
print("\n".join(sorted(lines)))
PY
}
# An ignored file whose name holds a newline: the manifest must see it, and a change to it.
odd="$WS/ignored
name"
printf 'ignored?name\n' >>"$WS/.git/info/exclude"
printf old >"$odd"
ws_before="$(manifest "$WS")" || exit 1
is "bootstrap exits 0 again" boot "$WS"
is "git sees no change in the tree" test -z "$(git -C "$WS" status --porcelain)"
ws_after="$(manifest "$WS")" || ws_after="manifest failed"
is "no file changed or appeared, files git ignores included" test -n "$ws_before" -a "$ws_after" = "$ws_before"
printf new >"$odd"
ws_changed="$(manifest "$WS")" || ws_changed="manifest failed"
rm -f "$odd"
is "the manifest sees a change to an ignored file whose name holds a newline" test "$ws_changed" != "manifest failed" -a "$ws_changed" != "$ws_before"
mkdir -p "$TMP/locked-tree/locked" && : >"$TMP/locked-tree/locked/file" && chmod 000 "$TMP/locked-tree/locked"
locked_rc=0; manifest "$TMP/locked-tree" >/dev/null 2>&1 || locked_rc=$?
chmod 700 "$TMP/locked-tree/locked"
is "the manifest stops on a folder it cannot list" test "$locked_rc" -ne 0
is "it says the registry is kept" has "$WS.log" "already has a registry"
is "and still replays it" has "$WS.log" "rule registry: replayed, and no row failed."
is "the registry holds the whole pack, and bootstrap shows the skill saying so" has "$WS.log" "pack   bstack: all 9 row(s) are in this registry"

# ── 3. Each row fails when its hook stops refusing ───────────────────────────
echo "3. a row fails when its hook stops refusing"
GATE="$WS/scripts/control-gate-hook.sh"
cp "$GATE" "$TMP/gate.orig"
# drop <reason>: remove the one pattern line of the gate that carries that reason.
drop() {
    python3 - "$GATE" "$1" <<'PY'
import sys
path, reason = sys.argv[1], sys.argv[2]
lines = open(path, encoding="utf-8").read().splitlines(keepends=True)
kept = [line for line in lines if reason not in line]
assert len(lines) - len(kept) == 1, f"{reason!r} is on {len(lines) - len(kept)} line(s) of the gate"
open(path, "w", encoding="utf-8").write("".join(kept))
PY
}
# The table of the gate's patterns: on each line a pattern's reason, then the row that
# replays it. The loop below checks each line by removing the pattern; quotes_exact then
# holds every rule's quotes to this table.
PATTERN_ROWS='G1: force-push|no-force-push
G3: catastrophic recursive delete|no-catastrophic-delete
G3: hard reset to remote|no-hard-reset-to-remote
G2: bypassing pre-commit hooks|no-hook-bypass
G2: writing a .env secret file|no-secret-file-write
G2: writing a credentials file|no-secret-file-write
G2: writing a private SSH key|no-secret-file-write
G2: writing a .pem key|no-secret-file-write
G2: writing a .key file|no-secret-file-write'
# quotes_exact <pack>: 0 when every hook rule of the pack quotes exactly the patterns the
# table gives its row, no fewer and no other; else 1 with the differences on stdout.
quotes_exact() {
    PATTERN_ROWS="$PATTERN_ROWS" python3 - "$TMP/gate.orig" "$1" <<'PY'
import os, re, sys, yaml
gate, pack = open(sys.argv[1], encoding="utf-8").read(), yaml.safe_load(open(sys.argv[2], encoding="utf-8"))
by_reason = {m.group(2): m.group(1) for m in re.finditer(r'^\s+\(r"(.+)",\s+"([^"]+)"\),?\s*$', gate, re.M)}
want: dict[str, set] = {}
problems = []
for line in os.environ["PATTERN_ROWS"].splitlines():
    reason, rule_id = line.split("|")
    found = [p for r, p in by_reason.items() if reason in r]
    if len(found) != 1:
        problems.append(f"the gate has {len(found)} pattern(s) for {reason!r}")
        continue
    want.setdefault(rule_id, set()).add(found[0])
for rule in pack["rules"]:
    if rule["level"] != "hook":
        continue
    quoted, expected = set(re.findall(r"`([^`]+)`", rule["rule"])), want.pop(rule["id"], set())
    for extra in sorted(quoted - expected):
        problems.append(f"{rule['id']} quotes {extra!r}, which its row does not replay")
    for missing in sorted(expected - quoted):
        problems.append(f"{rule['id']} does not quote {missing!r}, which its row replays")
problems += [f"the table names the rule {rule_id}, which the pack does not have" for rule_id in sorted(want)]
print("\n".join(problems))
sys.exit(1 if problems else 0)
PY
}
# One line per pattern of the gate: its reason, then the row that replays it.
while IFS='|' read -r reason id; do
    cp "$TMP/gate.orig" "$GATE"
    if drop "$reason"; then
        replay "$WS"
        # Exactly one row fails, of every row in the registry (the starter's, the pack's
        # and the completeness check), and it is the one that replays this pattern.
        failing="$(grep -E '^ *FAIL +[a-z]+ +' "$OUT" | awk '{print $3}' | tr '\n' ' ')"
        if [ "$RC" -eq 1 ] && [ "$failing" = "$id " ]; then
            pass "without \"$reason\" only $id fails"
        else
            fail "without \"$reason\": exit $RC, failing rows: ${failing:-none} (expected only $id)"
        fi
    else
        fail "the gate has no single line for \"$reason\""
    fi
done <<EOF
$PATTERN_ROWS
EOF
quotes_exact "$PACK" >"$OUT" 2>&1; RC=$?
[ "$RC" -eq 0 ] || cat "$OUT"
is "each rule quotes exactly the patterns its row replays" test "$RC" -eq 0
# The check can fail: a rule that also quotes another rule's pattern.
python3 - "$PACK" "$TMP/pack-extra-quote.yaml" <<'PY'
import sys
pack = open(sys.argv[1], encoding="utf-8").read()
old = "matches `\\bgit\\s+reset\\s+--hard\\b.*origin`"
assert pack.count(old) == 1, pack.count(old)
open(sys.argv[2], "w", encoding="utf-8").write(pack.replace(old, old + " or `--no-verify\\b`"))
PY
quotes_exact "$TMP/pack-extra-quote.yaml" >"$OUT" 2>&1; RC=$?
is "a rule that also quotes another rule's pattern fails this check" test "$RC" -eq 1 -a "$(grep -c 'which its row does not replay' "$OUT")" = 1
printf '#!/usr/bin/env bash\nexit 0\n' >"$GATE"
replay "$WS"
failed=""
for id in $HOOK_ROWS; do row "$OUT" FAIL "$id" || failed="$failed $id"; done
is "a gate that allows everything fails every hook row (not failing:${failed:- none})" test "$RC" -eq 1 -a -z "$failed"
# bootstrap reports what the skill returned: with that gate the phase says a row failed.
is "bootstrap still exits 0 with a gate that allows everything" boot "$WS"
is "and reports the skill's exit status, 1" has "$WS.log" "rule registry: exit 1"
cp "$TMP/gate.orig" "$GATE"

cp "$WS/.claude/settings.json" "$TMP/settings.orig"
python3 - "$WS/.claude/settings.json" <<'PY'
import json, sys
path = sys.argv[1]
doc = json.load(open(path))
blocks = doc["hooks"]["PreToolUse"]
kept = [b for b in blocks if not (b.get("matcher") == "MultiEdit" and "control-gate-hook.sh" in json.dumps(b))]
assert len(blocks) - len(kept) == 1, "expected one MultiEdit control-gate block"
doc["hooks"]["PreToolUse"] = kept
json.dump(doc, open(path, "w"), indent=2)
PY
replay "$WS"
is "a gate that is not registered for MultiEdit fails the secrets row" test "$RC" -eq 1 -a "$(row "$OUT" FAIL no-secret-file-write; echo $?)" = 0
cp "$TMP/settings.orig" "$WS/.claude/settings.json"
replay "$WS"
is "restored, the replay exits 0 again" test "$RC" -eq 0

# ── 4. A policy file in each governance folder ───────────────────────────────
echo "4. a policy file in each governance folder"
# The gate script is main's: it reads the old folder's policy file. The skill's registry
# reads the new folder's when one is there. Nothing makes them agree, and bootstrap says
# nothing about it; these cases hold the CHANGELOG's sentences about the limit (BRO-4200).
BOTH="$(copy_ws "$WS" both)" || exit 1
mkdir -p "$BOTH/$BROOMVA_REPO_DIR"
printf 'version: 1\ngates:\n  hard:\n    - id: G-NEW\n      pattern: marker-in-the-new-folder\n' >"$BOTH/$BROOMVA_REPO_DIR/policy.yaml"
printf 'version: 1\ngates:\n  hard:\n    - id: G-OLD\n      pattern: marker-in-the-old-folder\n' >"$BOTH/$BROOMVA_REPO_LEGACY_DIR/policy.yaml"
# gate_says <workspace> <command text>: the gate's exit status for that Bash command.
gate_says() {
    printf '{"tool_name": "Bash", "tool_input": {"command": "%s"}}' "$2" \
        | CLAUDE_PROJECT_DIR="$1" bash "$1/scripts/control-gate-hook.sh" >/dev/null 2>&1
    echo $?
}
is "the gate enforces the pattern in the old folder's policy file" test "$(gate_says "$BOTH" "echo marker-in-the-old-folder")" = 2
is "and not the pattern in the new folder's" test "$(gate_says "$BOTH" "echo marker-in-the-new-folder")" = 0
replay "$BOTH"
is "the registry accounts for the gate in the new folder's policy file" test "$RC" -eq 1 -a "$(grep -c 'policy gate G-NEW has a pattern but no row' "$OUT")" = 1
is "and says nothing of the gate in the old folder's" lacks "$OUT" "G-OLD"
# A known limit, pinned so the CHANGELOG's sentence about it stays true (BRO-4200): in a
# workspace whose policy is in the new folder, bootstrap still scaffolds one in the old
# folder, which makes it a workspace with two; doctor says so.
MOVED="$(new_ws moved)" || exit 1
mkdir -p "$MOVED/$BROOMVA_REPO_DIR"
sed 's/{{WORKSPACE_NAME}}/moved/g' "$REPO/assets/templates/policy.yaml.template" >"$MOVED/$BROOMVA_REPO_DIR/policy.yaml"
is "known limit (BRO-4200): bootstrap of a workspace with its policy in the new folder exits 0" boot "$MOVED"
is "it scaffolds a second policy file in the old folder, and doctor reports the name under both" test -f "$MOVED/$BROOMVA_REPO_LEGACY_DIR/policy.yaml" -a "$(grep -c "names under both $BROOMVA_REPO_DIR/ and $BROOMVA_REPO_LEGACY_DIR/ in .*: policy" "$MOVED.log")" = 1
is "the phase replays the registry there, and no row fails" test "$(grep -c 'rule registry: replayed, and no row failed.' "$MOVED.log")" = 1

# ── 5. A workspace bootstrapped before 0.55.0 ────────────────────────────────
# Its policy file has no gates.hard list. bstack does not edit the policy file, and neither
# bootstrap nor its guides say what to write there: bootstrap says where the note is, and the
# replay passes once the policy declares its hard gates (none, in this scaffold).
echo "5. a workspace from before 0.55.0"
OLD="$(new_ws old)" || exit 1
is "BSTACK_SKIP_RULES=1 bootstraps without a registry" boot "$OLD" BSTACK_SKIP_RULES=1
is "and writes none" test ! -e "$(registry_of "$OLD")"
# Make it what 0.52 left: no gates.hard in the policy, no MultiEdit block for the gate.
python3 - "$(policy_of "$OLD")" "$OLD/.claude/settings.json" <<'PY'
import json, sys, yaml
policy, settings = sys.argv[1], sys.argv[2]
text = open(policy, encoding="utf-8").read()
start = text.index("gates:\n") + len("gates:\n")
end = text.index("  hard: []\n") + len("  hard: []\n")
text = text[:start] + text[end:].lstrip("\n")
assert "hard" not in yaml.safe_load(text)["gates"]
open(policy, "w", encoding="utf-8").write(text)
doc = json.load(open(settings))
doc["hooks"]["PreToolUse"] = [b for b in doc["hooks"]["PreToolUse"] if b.get("matcher") != "MultiEdit"]
json.dump(doc, open(settings, "w"), indent=2)
PY
cp "$(policy_of "$OLD")" "$TMP/old-policy.before"
is "bootstrap exits 0" boot "$OLD"
is "it leaves the policy file byte for byte" cmp -s "$(policy_of "$OLD")" "$TMP/old-policy.before"
is "the replay says it cannot read the hard gates" has "$OLD.log" "cannot read the hard gates"
is "and bootstrap says where the upgrade note is, and prescribes no edit itself" test "$(grep -c 'see "Upgrading a workspace" in the 0.55.0 entry of' "$OLD.log")$(grep -cF "$REPO/CHANGELOG.md" "$OLD.log")$(grep -c 'Add the line' "$OLD.log")" = 110
is "the note it points to is there" test "$(grep -c 'Upgrading a workspace bootstrapped before 0.55.0' "$REPO/CHANGELOG.md")" = 1
# "Add `hard: []`" was printed by bootstrap, then written in SKILL.md, then in the note, and
# each time a review found a policy where following it hid a gate from the replay.
is "no guide and no script tells a user to add hard: []" test -z "$(grep -lF 'hard: []' "$REPO/SKILL.md" "$REPO/README.md" "$REPO/scripts/bootstrap.sh" "$REPO/scripts/rules-registry.sh")$(grep -c 'add the line' "$REPO/CHANGELOG.md" | grep -v '^0$')"
is "it registered the gate for MultiEdit" test "$(gate_matchers "$OLD")" = "Bash Edit MultiEdit Write"
# This scaffold has no gate with a pattern, so the list it declares is empty.
python3 - "$(policy_of "$OLD")" <<'PY'
import sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read()
assert text.count("gates:\n") == 1
open(path, "w", encoding="utf-8").write(text.replace("gates:\n", "gates:\n  hard: []\n"))
PY
is "with gates.hard declared, bootstrap exits 0" boot "$OLD"
is "and the registry replays" has "$OLD.log" "rule registry: replayed, and no row failed."

# ── 6. A registry that was there before, or that an older pack wrote ─────────
echo "6. a registry that differs from the pack"
STALE="$(copy_ws "$WS" stale)" || exit 1
python3 - "$(registry_of "$STALE")" <<'PY'
import sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read()
assert text.count("Never recursively delete") == 1, text.count("Never recursively delete")
open(path, "w", encoding="utf-8").write(text.replace("Never recursively delete", "Do not recursively delete"))
PY
cp "$(registry_of "$STALE")" "$TMP/stale-registry.before"
run_script "$STALE"
is "the script passes on the skill's exit 3: the replay passed and the registry lacks part of the pack" test "$RC" -eq 3
is "the skill names the row" has "$OUT" "row(s) that differ from the pack: no-catastrophic-delete"
is "and the registry is left byte for byte" cmp -s "$(registry_of "$STALE")" "$TMP/stale-registry.before"
printf '# a line the workspace added\n' >>"$STALE/scripts/control-gate-hook.sh"
is "bootstrap says the registry lacks part of bstack's pack" test "$(boot "$STALE"; echo $?)$(has "$STALE.log" "lacks part of bstack's pack"; echo $?)" = 00
is "bootstrap keeps a gate script the workspace changed, and says it differs" test "$(has "$STALE.log" "[keep] scripts/control-gate-hook.sh (existing — preserved; it differs from this bstack version's copy)"; echo $?)$(tail -1 "$STALE/scripts/control-gate-hook.sh")" = "0# a line the workspace added"

# ── 7. With the bstack plugin installed, the plugin's hooks are not wired by hand ──
echo "7. fresh bootstrap, plugin preferred"
HOME_PLUGIN="$(new_home home-plugin)"
mkdir -p "$HOME_PLUGIN/.agents/skills/bstack/.claude-plugin"
printf '{"name":"bstack"}\n' >"$HOME_PLUGIN/.agents/skills/bstack/.claude-plugin/plugin.json"
PLUG="$(new_ws plugin)" || exit 1
is "bootstrap exits 0" boot "$PLUG" HOME="$HOME_PLUGIN"
is "it took the plugin path" has "$PLUG.log" "preferring bstack@skills-dir"
is "the plugin's hooks are not in the settings file" test "$(wired "$PLUG" arc-continuation-hook.sh; echo $?)$(wired "$PLUG" l3-stability-pretool-hook.sh; echo $?)" = 11
is "the control gate still is" wired "$PLUG" control-gate-hook.sh
is "bootstrap says the registry replays" has "$PLUG.log" "rule registry: replayed, and no row failed."
is "and says what a replay does not see on this path" has "$PLUG.log" "a replay does not see them (BRO-3811)"
RC=0
env HOME="$HOME_PLUGIN" python3 -I "$CORRECT" check --root "$PLUG" >"$OUT" 2>&1 || RC=$?
is "the skill's own check exits 0 on this path too" test "$RC" -eq 0
# The note is about a replay. A skill that could not run (exit 2) replayed nothing, and the
# note does not follow it.
printf '#!/usr/bin/env python3\n# has the --pack option, and could not run\nraise SystemExit(2)\n' >"$TMP/refusing-correct.py"
is "with the plugin and a skill that could not run, bootstrap exits 0 and adds no note about a replay" test "$(boot "$PLUG" HOME="$HOME_PLUGIN" BSTACK_CORRECT="$TMP/refusing-correct.py"; echo $?)$(grep -c 'rule registry: exit 2' "$PLUG.log")$(grep -c 'BRO-3811' "$PLUG.log")" = 010

# ── 8. Without a usable copy of the skill nothing is written and nothing aborts ──
echo "8. without the correct skill"
BARE="$(new_ws bare)" || exit 1
bare_before="$(tree_of "$BARE")"
run_script "$BARE" BSTACK_CORRECT=""
is "the script exits 127 and says how to install the skill" test "$RC" -eq 127 -a "$(grep -c 'npx skills add broomva/skills --skill correct -g' "$OUT")" = 1
is "and writes nothing" test "$(tree_of "$BARE")" = "$bare_before"
RC=0
env -u HOME -u BSTACK_CORRECT BROOMVA_WORKSPACE="$BARE" bash "$SCRIPT" >"$OUT" 2>&1 || RC=$?
is "with no HOME at all the answer is the same, not a shell error" test "$RC" -eq 127 -a "$(grep -c 'unbound variable' "$OUT")" = 0
run_script "$BARE" BSTACK_CORRECT="$TMP/nowhere/correct.py"
is "a named copy that is not there is not replaced by another: exit 127, and it is named" test "$RC" -eq 127 -a "$(grep -cF "BSTACK_CORRECT names $TMP/nowhere/correct.py" "$OUT")" = 1
is "and the script still says how to install the skill" test "$(grep -c 'npx skills add broomva/skills --skill correct -g' "$OUT")" = 1
printf '#!/usr/bin/env python3\nprint("an older copy")\n' >"$TMP/old-correct.py"
run_script "$BARE" BSTACK_CORRECT="$TMP/old-correct.py"
is "a copy without the pack option is not run" test "$RC" -eq 127 -a "$(grep -c 'an older copy' "$OUT")" = 0
is "none of that wrote to the workspace" test "$(tree_of "$BARE")" = "$bare_before"
is "bootstrap still exits 0 without the skill" boot "$BARE" BSTACK_CORRECT=""
is "it says how to install the skill" has "$BARE.log" "npx skills add broomva/skills --skill correct -g"
is "it writes no registry" test ! -e "$(registry_of "$BARE")"
# Two installed copies: the one that has the pack option is the one run, wherever it is.
HOME_TWO="$(new_home home-two)"
mkdir -p "$HOME_TWO/.claude/skills/correct/scripts" "$HOME_TWO/.agents/skills/correct/scripts"
printf '#!/usr/bin/env python3\nprint("the older copy ran")\n' >"$HOME_TWO/.claude/skills/correct/scripts/correct.py"
printf '#!/usr/bin/env python3\n# has the --pack option\nprint("the copy with the option ran")\n' >"$HOME_TWO/.agents/skills/correct/scripts/correct.py"
run_script "$BARE" HOME="$HOME_TWO" BSTACK_CORRECT=""
is "of two installed copies the one with the pack option is run" test "$RC" -eq 0 -a "$(grep -c 'the copy with the option ran' "$OUT")" = 1 -a "$(grep -c 'the older copy ran' "$OUT")" = 0
run_script "$BARE" HOME="$HOME_TWO" BSTACK_CORRECT="$TMP/nowhere/correct.py"
is "a named copy that is not there is not replaced by an installed one" test "$RC" -eq 127 -a "$(grep -c 'the copy with the option ran' "$OUT")" = 0
HOME_ONE="$(new_home home-one)"
mkdir -p "$HOME_ONE/.claude/skills/correct/scripts"
printf '#!/usr/bin/env python3\n# has the --pack option\nprint("the only copy ran")\n' >"$HOME_ONE/.claude/skills/correct/scripts/correct.py"
run_script "$BARE" HOME="$HOME_ONE" BSTACK_CORRECT=""
is "a copy in the first skills directory alone is found" test "$RC" -eq 0 -a "$(grep -c 'the only copy ran' "$OUT")" = 1
# CDPATH set by the caller, and the script named by a relative path: the pack it passes is
# still this checkout's. (With CDPATH, `cd` prints the directory it chose; unguarded, the
# script took that output for part of the pack's path.)
printf '#!/usr/bin/env python3\n# has the --pack option; prints what it was given\nimport sys\nprint("pack=" + sys.argv[sys.argv.index("--pack") + 1])\n' >"$TMP/args-correct.py"
RC=0
( cd "$REPO" && env HOME="$HOME_PLAIN" CDPATH=. BSTACK_CORRECT="$TMP/args-correct.py" BROOMVA_WORKSPACE="$BARE" bash scripts/rules-registry.sh ) >"$OUT" 2>&1 || RC=$?
is "with CDPATH set and a relative path, the script still passes this checkout's pack" test "$RC" -eq 0 -a "$(grep -cxF "pack=$PACK" "$OUT")" = 1
# No python3 on PATH: the script says so. (Left to the shell, `exec python3` also ends with
# 127 and says nothing a reader of bootstrap's output can act on.)
mkdir -p "$TMP/no-python"
for tool in bash dirname grep; do ln -s "$(command -v "$tool")" "$TMP/no-python/$tool" || exit 1; done
RC=0
env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$BARE" PATH="$TMP/no-python" "$TMP/no-python/bash" "$SCRIPT" >"$OUT" 2>&1 || RC=$?
is "without python3 on PATH the script says so and exits 127" test "$RC" -eq 127 -a "$(grep -c 'python3 is not on PATH' "$OUT")" = 1 -a ! -e "$(registry_of "$BARE")"
run_in "$BARE" bash "$SCRIPT" --dry-run
is "an unknown registry argument exits 2 with one line and writes no registry" test "$RC" -eq 2 -a "$(wc -l <"$OUT")" -eq 1 -a ! -e "$(registry_of "$BARE")"
run_in "$BARE" bash "$SCRIPT" init status
is "extra registry arguments exit 2 with one line and write no registry" test "$RC" -eq 2 -a "$(wc -l <"$OUT")" -eq 1 -a ! -e "$(registry_of "$BARE")"

# ── 9. A failure in this phase does not stop bootstrap, and its output is live ──
echo "9. the phase cannot fail bootstrap"
# A copy of the skill that crashes: the phase reports the exit status and bootstrap goes on.
printf '#!/usr/bin/env python3\n# has the --pack option, and crashes\nraise SystemExit(77)\n' >"$TMP/crashing-correct.py"
CRASH="$(new_ws crash)" || exit 1
is "bootstrap exits 0 with a skill that crashes" boot "$CRASH" BSTACK_CORRECT="$TMP/crashing-correct.py"
is "the phase reports the skill's exit status" has "$CRASH.log" "rule registry: exit 77"
# 127 is also what the script returns when it finds no copy. A copy that itself ends with
# 127 must not leave the phase silent.
printf '#!/usr/bin/env python3\n# has the --pack option, and ends with 127\nraise SystemExit(127)\n' >"$TMP/127-correct.py"
SILENT="$(new_ws silent)" || exit 1
is "bootstrap exits 0 with a skill that ends with 127" boot "$SILENT" BSTACK_CORRECT="$TMP/127-correct.py"
is "and the phase reports that status, without saying what the skill did or did not write" test "$(grep -c 'rule registry: exit 127 — see above.' "$SILENT.log")$(grep -c 'not written' "$SILENT.log")" = 10
# The skill says that the starter hook is installed BEFORE it replays, and bootstrap shows
# the phase's output as it comes. A bootstrap stopped during the replay has therefore shown
# it. (An earlier version captured the output and printed it when the phase returned: stop
# it in between and the hook was active with nothing said.)
# The stand-in prints the line WITHOUT flushing it, records its pid, and then WAITS for a file
# this test creates: the line reaches the log only because the script starts Python unbuffered.
# So "the line is there while the skill is still running" is checked against a process that
# is known to be waiting, and the stand-in ends because it is released, never because it is
# signalled: no process id is ever sent a signal here.
printf '#!/usr/bin/env python3\n# has the --pack option; says the hook is installed, then waits to be released\nimport os, time\nprint("the starter hook is installed (stand-in)")\nopen(os.environ["PIDFILE"], "w").write(str(os.getpid()))\nfor _ in range(3000):\n    if os.path.exists(os.environ["RELEASE"]):\n        break\n    time.sleep(0.1)\nraise SystemExit(77)\n' >"$TMP/waiting-correct.py"
LIVE="$(new_ws live)" || exit 1
rm -f "$TMP/waiting.pid" "$TMP/release"
( exec env HOME="$HOME_PLAIN" PIDFILE="$TMP/waiting.pid" RELEASE="$TMP/release" BSTACK_CORRECT="$TMP/waiting-correct.py" \
    BROOMVA_WORKSPACE="$LIVE" BSTACK_SKIP_SKILLS=1 bash "$REPO/scripts/bootstrap.sh" >"$LIVE.log" 2>&1 ) &
boot_pid=$!
for _ in $(seq 1 240); do
    [ -s "$TMP/waiting.pid" ] && break
    kill -0 "$boot_pid" 2>/dev/null || break   # bootstrap ended without starting the stand-in
    python3 -c 'import time; time.sleep(0.5)'
done
waiting_pid="$(cat "$TMP/waiting.pid" 2>/dev/null || echo 0)"
case "$waiting_pid" in ''|*[!0-9]*) waiting_pid=0 ;; esac
still_waiting=1
if [ "$waiting_pid" -gt 0 ] && [ ! -e "$TMP/release" ] && kill -0 "$waiting_pid" 2>/dev/null; then still_waiting=0; fi
is "bootstrap shows what the skill says while the skill is still running, unreleased" test "$still_waiting" = 0 -a "$(grep -c 'the starter hook is installed (stand-in)' "$LIVE.log")" = 1
: >"$TMP/release"
wait "$boot_pid"; RC=$?
is "released, the skill ends with 77, and bootstrap reports it and still exits 0" test "$RC" -eq 0 -a "$(grep -c 'rule registry: exit 77' "$LIVE.log")" = 1

# ── 10. Registry commands and the read-only doctor report (BRO-4192) ─────────
echo "10. registry commands and doctor"
cat >"$TMP/registry-args.py" <<'PY'
# correct.py init --pack; correct.py status
import sys
print("\n".join(sys.argv[1:]))
raise SystemExit({"init": 1, "status": 3, "check": 1}[sys.argv[1]])
PY
printf 'init\n--root\n%s\n--pack\n%s\n' "$BARE" "$PACK" >"$TMP/init.args"
printf 'status\n--root\n%s\n--pack\n%s\n' "$BARE" "$PACK" >"$TMP/status.args"
printf 'check\n--root\n%s\n' "$BARE" >"$TMP/check.args"
# same_args <output> <expected>: the skill's argument lines, without the wrapper's own line
# naming an exit status the skill did not explain.
same_args() { grep -v '^rules-registry: the correct skill exited' "$1" | cmp -s - "$2"; }
for mode in init status check; do
    run_in "$BARE" env BSTACK_CORRECT="$TMP/registry-args.py" bash "$SCRIPT" "$mode"
    is "wrapper passes exact $mode arguments" same_args "$OUT" "$TMP/$mode.args"
done
run_in "$BARE" env BSTACK_CORRECT="$TMP/registry-args.py" bash "$CLI" rules status
is "bstack rules status delegates and forwards exit 3" test "$RC" -eq 3 -a "$(cmp -s "$OUT" "$TMP/status.args"; echo $?)" = 0
run_in "$BARE" env BSTACK_CORRECT="$TMP/registry-args.py" bash "$CLI" rules check
is "bstack rules check delegates and forwards exit 1" test "$RC" -eq 1 -a "$(same_args "$OUT" "$TMP/check.args"; echo $?)" = 0
run_in "$BARE" bash "$CLI" --help
is "usage lists bstack rules" has "$OUT" 'rules [status|check]'

run_in "$WS" bash "$SCRIPT" status
is "status after fresh bootstrap exits 0" test "$RC" -eq 0
run_in "$WS" bash "$CLI" rules
is "bare bstack rules uses status and forwards exit 0" test "$RC" -eq 0 -a "$(grep -c '^correct status:' "$OUT")" = 1

# The registered gate leaves a marker and otherwise behaves as before.
OBSERVED="$(copy_ws "$WS" observed)" || exit 1
GATE="$OBSERVED/scripts/control-gate-hook.sh"
MARKER="$TMP/gate-ran"
mv "$GATE" "$GATE.original" || exit 1
printf '#!/usr/bin/env bash\n: > %q\nexec %q "$@"\n' "$MARKER" "$GATE.original" >"$GATE"
chmod +x "$GATE"
run_in "$OBSERVED" bash "$CLI" doctor
is "doctor exits 0 and says the registry is present" test "$RC" -eq 0 -a "$(grep -cF "[info] rule registry: present ($BROOMVA_REPO_LEGACY_DIR/rules.yaml)" "$OUT")" = 1
is "doctor does not run the registered gate" test ! -e "$MARKER"
run_in "$OBSERVED" bash "$SCRIPT" check
is "check runs the registered gate and its replay passes" test "$RC" -eq 0 -a -f "$MARKER"

# Remove one pack row; bstack rules status names it (doctor only says a registry is there).
python3 - "$(registry_of "$OBSERVED")" <<'PY' || exit 1
import sys, yaml
from pathlib import Path
path = Path(sys.argv[1])
data = yaml.safe_load(path.read_text())
rows = [row for row in data["rules"] if row["id"] != "no-catastrophic-delete"]
assert len(rows) == len(data["rules"]) - 1
data["rules"] = rows
path.write_text(yaml.safe_dump(data))
PY
run_in "$OBSERVED" bash "$SCRIPT" status
is "status exits 3 and names the missing row" test "$RC" -eq 3 -a "$(grep -cF 'row(s) missing: no-catastrophic-delete' "$OUT")" = 1
run_in "$OBSERVED" bash "$CLI" rules status
is "bstack rules status forwards exit 3" test "$RC" -eq 3
run_in "$OBSERVED" bash "$CLI" doctor
doctor_summary="$(grep -F '[bstack doctor]' "$OUT")"
run_in "$OBSERVED" bash "$CLI" doctor --quiet
is "quiet doctor omits the advisory and has the same summary" test "$RC" -eq 0 -a "$(grep -cEi 'rule registry|correct status|row\(s\) missing' "$OUT")" = 0 -a -n "$doctor_summary" -a "$(grep -F '[bstack doctor]' "$OUT")" = "$doctor_summary"
run_in "$OBSERVED" bash "$CLI" doctor --strict
strict_rc="$RC"; strict_summary="$(grep -F '[bstack doctor]' "$OUT")"
run_in "$OBSERVED" bash "$CLI" doctor --strict --quiet
is "strict doctor has the same summary and exit status with and without the advisory" test -n "$strict_summary" -a "$strict_summary" = "$(grep -F '[bstack doctor]' "$OUT")" -a "$strict_rc" -eq "$RC"

run_in "$BARE" bash "$SCRIPT" status
is "status without a registry exits 2 and points at bootstrap" test "$RC" -eq 2 -a "$(grep -cF 'a registry is written by bstack bootstrap' "$OUT")" = 1
run_in "$BARE" bash "$CLI" rules
is "bare bstack rules forwards exit 2" test "$RC" -eq 2
run_in "$BARE" bash "$CLI" doctor
is "doctor exits 0 and says there is no registry" test "$RC" -eq 0 -a "$(grep -cxF '  [info] rule registry: none' "$OUT")" = 1

# same_summary <workspace> [VAR=value ...]: doctor's summary line is the one --quiet prints,
# so §34 changed no total.
same_summary() {
    local ws="$1" full quiet; shift
    full="$(cd "$ws" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$ws" "$@" bash "$CLI" doctor 2>&1 | grep -F '[bstack doctor]')"
    quiet="$(cd "$ws" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$ws" "$@" bash "$CLI" doctor --quiet 2>&1 | grep -F '[bstack doctor]')"
    test -n "$full" -a "$full" = "$quiet"
}
is "a missing registry changes no doctor total" same_summary "$BARE"
# An independent baseline: the same doctor with §34 cut out, run from a tree of links to this
# one. Its summary must be the one doctor prints, with and without a registry.
BASE_TREE="$TMP/doctor-base"
mkdir -p "$BASE_TREE/scripts"
for entry in "$REPO"/* "$REPO"/.[!.]*; do
    [ -e "$entry" ] || continue
    [ "${entry##*/}" = scripts ] || ln -s "$entry" "$BASE_TREE/${entry##*/}"
done
for entry in "$REPO"/scripts/* "$REPO"/scripts/.[!.]*; do
    [ -e "$entry" ] || continue
    [ "${entry##*/}" = doctor.sh ] || ln -s "$entry" "$BASE_TREE/scripts/${entry##*/}"
done
python3 - "$REPO/scripts/doctor.sh" "$BASE_TREE/scripts/doctor.sh" <<'PY' || exit 1
import sys
text = open(sys.argv[1]).read()
start = text.index("# Say what is at the rule registry's name")
end = text.index("# \u2500\u2500 summary")
open(sys.argv[2], "w").write(text[:start] + text[end:])
PY
# baseline_summary <workspace> [doctor flags]: doctor's summary line and exit status equal
# those of doctor without §34.
baseline_summary() {
    local ws="$1" with without with_rc=0 without_rc=0; shift
    with="$(cd "$ws" && env HOME="$HOME_PLAIN" BROOMVA_WORKSPACE="$ws" bash "$REPO/scripts/doctor.sh" "$@" 2>&1)" || with_rc=$?
    without="$(cd "$ws" && env HOME="$HOME_PLAIN" BROOMVA_WORKSPACE="$ws" bash "$BASE_TREE/scripts/doctor.sh" "$@" 2>&1)" || without_rc=$?
    with="$(printf '%s\n' "$with" | grep -F '[bstack doctor]')"
    without="$(printf '%s\n' "$without" | grep -F '[bstack doctor]')"
    test -n "$with" -a "$with" = "$without" -a "$with_rc" -eq "$without_rc"
}
is "doctor's totals equal doctor without §34, with no registry" baseline_summary "$BARE"
is "doctor's totals equal doctor without §34, with a registry" baseline_summary "$OBSERVED"
is "strict doctor's totals and exit equal strict doctor without §34" baseline_summary "$OBSERVED" --strict

# This stand-in supports the pack option but predates status.
old_skill="$HOME_ONE/.claude/skills/correct/scripts/correct.py"
run_in "$BARE" env BSTACK_CORRECT="$old_skill" bash "$SCRIPT" status
is "status rejects a skill without status, exits 127 and shows the install hint" test "$RC" -eq 127 -a "$(grep -cF 'the only copy ran' "$OUT")" = 0 -a "$(grep -cF 'npx skills add broomva/skills --skill correct -g' "$OUT")" = 1
run_in "$BARE" env BSTACK_CORRECT="$old_skill" bash "$CLI" rules
is "bare bstack rules forwards exit 127" test "$RC" -eq 127

# The skill runs with -B: a status run writes no bytecode, whatever the interpreter imports.
printf '#!/usr/bin/env python3\n# --pack; correct.py status\nimport sys\nprint("dont_write_bytecode=%%d" %% sys.flags.dont_write_bytecode)\nprint("ignore_environment=%%d no_user_site=%%d" %% (sys.flags.ignore_environment, sys.flags.no_user_site))\n' >"$TMP/flags-correct.py"
run_in "$BARE" env BSTACK_CORRECT="$TMP/flags-correct.py" bash "$SCRIPT" status
is "the skill is started with -B" test "$RC" -eq 0 -a "$(grep -cx 'dont_write_bytecode=1' "$OUT")" = 1
is "the skill ignores Python environment overrides and allows the user site" test "$(grep -cx 'ignore_environment=1 no_user_site=0' "$OUT")" = 1

# Doctor starts no skill: a skill that would leave a mark is never run by it.
cat >"$TMP/marking-correct.py" <<PY
# --pack; correct.py status
open("$TMP/doctor-ran-skill", "w").write("ran")
PY
run_in "$BARE" env BSTACK_CORRECT="$TMP/marking-correct.py" bash "$CLI" doctor
is "doctor does not start the correct skill" test "$RC" -eq 0 -a ! -e "$TMP/doctor-ran-skill"

# A skill path that begins with a dash is run as a script, not read as an interpreter option.
mkdir -p "$TMP/dash" && cp "$TMP/flags-correct.py" "$TMP/dash/-correct.py"
RC=0; ( cd "$TMP/dash" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="-correct.py" BROOMVA_WORKSPACE="$BARE" bash "$SCRIPT" status ) >"$OUT" 2>&1 || RC=$?
is "a skill path beginning with a dash runs" test "$RC" -eq 0 -a "$(grep -cx 'dont_write_bytecode=1' "$OUT")" = 1

# No python3 on PATH: the script says so and exits 127.
NOPY="$TMP/nopy"; mkdir -p "$NOPY"
for tool in /usr/bin/* /bin/*; do
    name="${tool##*/}"
    case "$name" in python*) continue ;; esac
    [ -x "$tool" ] && [ ! -e "$NOPY/$name" ] && ln -s "$tool" "$NOPY/$name"
done
RC=0; ( cd "$BARE" && env PATH="$NOPY" HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$BARE" bash "$SCRIPT" status ) >"$OUT" 2>&1 || RC=$?
is "status with no python3 exits 127 and says python3 is missing" test "$RC" -eq 127 -a "$(grep -cF 'python3 is not on PATH, so the correct skill cannot run.' "$OUT")" = 1
RC=0; ( cd "$BARE" && env PATH="$NOPY" HOME="$HOME_PLAIN" BROOMVA_WORKSPACE="$BARE" bash "$REPO/scripts/doctor.sh" ) >"$OUT" 2>&1 || RC=$?
is "doctor with no python3 exits 0 and says the registry was not checked" test "$RC" -eq 0 -a "$(grep -cxF '  [info] rule registry: not checked (python3 could not run the check)' "$OUT")" = 1

# With no BROOMVA_WORKSPACE, bstack rules reads the directory it is run in; the configured
# default is doctor's (its reader drops bytes, BRO-4267), not bstack rules'.
OTHER="$(new_ws other)" || exit 1
CONFIG_HOME="$(new_home confighome)" || exit 1
env HOME="$CONFIG_HOME" bash "$REPO/bin/bstack-config" set workspace "$WS" >/dev/null 2>&1 || exit 1
other_before="$(cd "$OTHER" && find . -path ./.git -prune -o -print | sort)"
RC=0; ( cd "$OTHER" && env -u BROOMVA_WORKSPACE HOME="$CONFIG_HOME" BSTACK_CORRECT="$CORRECT" bash "$CLI" rules ) >"$OUT" 2>&1 || RC=$?
is "bstack rules from another checkout reads that checkout, not the configured workspace" test "$RC" -eq 2 -a "$(grep -cF "there is no registry at $OTHER/" "$OUT")" = 1
RC=0; ( cd "$OTHER" && env -u BROOMVA_WORKSPACE HOME="$CONFIG_HOME" BSTACK_CORRECT="$CORRECT" bash "$CLI" doctor ) >"$OUT" 2>&1 || RC=$?
is "doctor from another checkout reports the configured workspace's registry" test "$RC" -eq 0 -a "$(grep -cF '[info] rule registry: present' "$OUT")" = 1

# Writing a registry is bootstrap's: the CLI has no init, and the wrapper's init writes only
# into the workspace BROOMVA_WORKSPACE names.
RC=0; ( cd "$OTHER" && env -u BROOMVA_WORKSPACE HOME="$CONFIG_HOME" BSTACK_CORRECT="$CORRECT" bash "$CLI" rules init ) >"$OUT" 2>&1 || RC=$?
is "bstack rules init is refused, pointing at bootstrap, and nothing is written" test "$RC" -eq 2 -a "$(grep -c 'bstack bootstrap' "$OUT")" -ge 1 -a "$(cd "$OTHER" && find . -path ./.git -prune -o -print | sort)" = "$other_before"
RC=0; ( cd "$OTHER" && env -u BROOMVA_WORKSPACE HOME="$CONFIG_HOME" BSTACK_CORRECT="$CORRECT" bash "$SCRIPT" init ) >"$OUT" 2>&1 || RC=$?
is "the wrapper's init without a named workspace refuses and writes nothing" test "$RC" -eq 2 -a "$(cd "$OTHER" && find . -path ./.git -prune -o -print | sort)" = "$other_before"
FRESH="$(new_ws cfg-init)" || exit 1
RC=0; ( cd "$OTHER" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$FRESH" bash "$SCRIPT" init ) >"$OUT" 2>&1 || RC=$?
is "named in BROOMVA_WORKSPACE, the workspace gets the registry and the caller nothing" test -f "$FRESH/$BROOMVA_REPO_LEGACY_DIR/rules.yaml" -a "$(grep -cF "write  $BROOMVA_REPO_LEGACY_DIR/rules.yaml" "$OUT")" = 1 -a "$(cd "$OTHER" && find . -path ./.git -prune -o -print | sort)" = "$other_before"

# The CLI refuses init whatever BROOMVA_WORKSPACE says.
CLINAMED="$(new_ws cli-named)" || exit 1
RC=0; ( cd "$OTHER" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$CLINAMED" bash "$CLI" rules init ) >"$OUT" 2>&1 || RC=$?
is "bstack rules init with a named workspace is refused and writes nothing" test "$RC" -eq 2 -a "$(grep -c 'bstack bootstrap' "$OUT")" -ge 1 -a ! -e "$CLINAMED/$BROOMVA_REPO_LEGACY_DIR"
# Run from a repository whose name ends in a newline, with a sibling that has a registry, the
# readers do not take the sibling for it: bstack rules refuses before replaying anything.
# (Doctor's own discovery is main's; a newline in a workspace name is BRO-4267.)
git -C "$(dirname "$FRESH")" init -q "$(basename "$FRESH")
"
RC=0; ( cd "$FRESH
" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" bash "$CLI" rules check ) >"$OUT" 2>&1 || RC=$?
is "bstack rules check from a repository whose name ends in a newline refuses and replays nothing" test "$RC" -eq 2 -a "$(grep -c 'holds a newline' "$OUT")" = 1 -a "$(grep -c 'PASS=' "$OUT")" = 0
# The CLI speaks only of status and check.
run_in "$BARE" bash "$CLI" rules --help
is "bstack rules --help names status and check, not init" test "$RC" -eq 0 -a "$(grep -c 'status|check' "$OUT")" = 1 -a "$(grep -c 'init|' "$OUT")" = 0
run_in "$BARE" bash "$CLI" rules bogus
is "bstack rules with an unknown argument says what it takes" test "$RC" -eq 2 -a "$(grep -cF 'expected [status|check]' "$OUT")" = 1
# A configured workspace written with a leading ~ is not read, so the skill never expands it.
TILDE_HOME="$(new_home tilde-home)" || exit 1
mkdir -p "$TMP/tilde-cwd/~/tgt"
# shellcheck disable=SC2088 # the literal ~ is the case under test
env HOME="$TILDE_HOME" bash "$REPO/bin/bstack-config" set workspace '~/tgt' >/dev/null 2>&1 || exit 1
RC=0; ( cd "$TMP/tilde-cwd" && env -u BROOMVA_WORKSPACE HOME="$TILDE_HOME" BSTACK_CORRECT="$CORRECT" bash "$CLI" rules ) >"$OUT" 2>&1 || RC=$?
is "a configured workspace beginning with ~ is not read; the current directory is" test "$RC" -eq 2 -a "$(grep -cF "there is no registry at $TMP/tilde-cwd/" "$OUT")" = 1

# A skill file or a workspace folder named `-` is read as that file or folder, not as stdin or
# the previous directory; and the public command works under a caller's CDPATH.
mkdir -p "$TMP/dashname/-"
printf '#!/usr/bin/env python3\n# --pack; correct.py status\nimport sys\nprint("root=" + repr(sys.argv[sys.argv.index("--root") + 1]))\n' >"$TMP/root-dash.py"
mkdir -p "$TMP/dashskill" && printf '# --pack; correct.py status\nprint("named skill ran")\n' >"$TMP/dashskill/-"
RC=0; ( cd "$TMP/dashskill" && env HOME="$HOME_PLAIN" BSTACK_CORRECT=- BROOMVA_WORKSPACE="$BARE" bash "$CLI" rules status ) <<<'# --pack' >"$OUT" 2>&1 || RC=$?
is "a skill file named - is run, not stdin" test "$RC" -eq 0 -a "$(grep -cx 'named skill ran' "$OUT")" = 1
RC=0; ( cd "$TMP/dashname" && env OLDPWD="$OTHER" HOME="$HOME_PLAIN" BSTACK_CORRECT="$TMP/root-dash.py" BROOMVA_WORKSPACE=- bash "$CLI" rules status ) >"$OUT" 2>&1 || RC=$?
is "a workspace folder named - is that folder, not the previous directory" test "$RC" -eq 0 -a "$(grep -cxF "root='$TMP/dashname/-'" "$OUT")" = 1
RC=0; ( cd "$REPO" && env CDPATH=. HOME="$HOME_PLAIN" BSTACK_CORRECT="$TMP/root-dash.py" BROOMVA_WORKSPACE="$BARE" bash bin/bstack rules status ) >"$OUT" 2>&1 || RC=$?
is "bstack rules runs under a caller's CDPATH" test "$RC" -eq 0 -a "$(grep -cxF "root='$BARE'" "$OUT")" = 1

# A bad argument is named as one, before the workspace is looked at.
RC=0; ( cd "$OTHER" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$TMP/no-such-dir" bash "$SCRIPT" bogus ) >"$OUT" 2>&1 || RC=$?
is "a bad argument is reported as one, whatever the workspace" test "$RC" -eq 2 -a "$(grep -cF 'expected [init|status|check]' "$OUT")" = 1
# An exit 2 with a registry in place is the skill's own report; the bootstrap hint is not added.
printf '# --pack; correct.py status\nimport sys\nsys.stderr.write("bad registry\\n")\nraise SystemExit(2)\n' >"$TMP/exit2.py"
run_in "$OBSERVED" env BSTACK_CORRECT="$TMP/exit2.py" bash "$CLI" rules
is "an exit 2 beside a registry is named, without the bootstrap hint" test "$RC" -eq 2 -a "$(grep -c 'bad registry' "$OUT")" = 1 -a "$(grep -cF 'the correct skill exited 2.' "$OUT")" = 1 -a "$(grep -cF 'a registry is written by bstack bootstrap' "$OUT")" = 0
# A folder at the registry's name is not a missing registry: no bootstrap hint.
mkdir -p "$TMP/dir-registry/$BROOMVA_REPO_LEGACY_DIR/rules.yaml" && git -C "$TMP/dir-registry" init -q
RC=0; ( cd "$TMP/dir-registry" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" bash "$CLI" rules ) >"$OUT" 2>&1 || RC=$?
is "a folder at the registry's name gets no bootstrap hint" test "$RC" -eq 2 -a "$(grep -cF 'a registry is written by bstack bootstrap' "$OUT")" = 0
RC=0; ( cd "$TMP/dir-registry" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" bash "$CLI" doctor ) >"$OUT" 2>&1 || RC=$?
is "doctor says a folder at the registry's name is not a file" test "$(grep -cF "[info] rule registry: something that is not a file is at $BROOMVA_REPO_LEGACY_DIR/rules.yaml" "$OUT")" = 1 -a "$(grep -cF 'rule registry: none' "$OUT")" = 0
# §34 prints no command holding a path, so nothing doctor prints can name another workspace when
# copied into a shell: not for `team one` beside `team`, with or without a registry.
mkdir -p "$TMP/team" "$TMP/team one" && git -C "$TMP/team" init -q && git -C "$TMP/team one" init -q
RC=0; ( cd "$OTHER" && env HOME="$HOME_PLAIN" BROOMVA_WORKSPACE="$TMP/team one" bash "$CLI" doctor ) >"$OUT" 2>&1 || RC=$?
no_reg_paths="$(sed -n '/34\. Rule registry/,/\[bstack doctor\]/p' "$OUT" | grep -cF "$TMP")"
mkdir -p "$TMP/team one/$BROOMVA_REPO_LEGACY_DIR" && : >"$TMP/team one/$BROOMVA_REPO_LEGACY_DIR/rules.yaml"
RC=0; ( cd "$OTHER" && env HOME="$HOME_PLAIN" BROOMVA_WORKSPACE="$TMP/team one" bash "$CLI" doctor ) >"$OUT" 2>&1 || RC=$?
is "doctor's rule registry section prints no path to copy into a shell" test "$no_reg_paths" = 0 -a "$(sed -n '/34\. Rule registry/,/\[bstack doctor\]/p' "$OUT" | grep -cF "$TMP")" = 0 -a "$(grep -cF '[info] rule registry: present' "$OUT")" = 1

# A governance folder that cannot be searched leaves absence unknown: neither doctor nor
# bstack rules says bootstrap would write a registry there.
mkdir -p "$TMP/locked-ws/$BROOMVA_REPO_LEGACY_DIR" && git -C "$TMP/locked-ws" init -q && : >"$TMP/locked-ws/$BROOMVA_REPO_LEGACY_DIR/rules.yaml" && chmod 000 "$TMP/locked-ws/$BROOMVA_REPO_LEGACY_DIR"
RC=0; ( cd "$TMP/locked-ws" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" bash "$CLI" doctor ) >"$OUT" 2>&1 || RC=$?
locked_doctor="$(grep -cF '[info] rule registry: unknown' "$OUT")"; locked_doctor_write="$(grep -cF 'rule registry: none' "$OUT")"
RC=0; ( cd "$TMP/locked-ws" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" bash "$CLI" rules ) >"$OUT" 2>&1 || RC=$?
chmod 700 "$TMP/locked-ws/$BROOMVA_REPO_LEGACY_DIR"
is "an unsearchable governance folder: doctor says absence is unknown, and neither command promises a write" test "$locked_doctor" = 1 -a "$locked_doctor_write" = 0 -a "$(grep -cF 'a registry is written by bstack bootstrap' "$OUT")" = 0
# An unsearchable new governance folder is looked at before the old one, by the skill and by
# doctor: a registry in the old folder does not make doctor report one present.
mkdir -p "$TMP/shadow-ws/$BROOMVA_REPO_DIR" "$TMP/shadow-ws/$BROOMVA_REPO_LEGACY_DIR" && git -C "$TMP/shadow-ws" init -q && printf 'version: 1\nrules: []\n' >"$TMP/shadow-ws/$BROOMVA_REPO_LEGACY_DIR/rules.yaml" && chmod 000 "$TMP/shadow-ws/$BROOMVA_REPO_DIR"
RC=0; ( cd "$TMP/shadow-ws" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" bash "$CLI" doctor ) >"$OUT" 2>&1 || RC=$?
chmod 700 "$TMP/shadow-ws/$BROOMVA_REPO_DIR"
is "doctor stops at an unsearchable new governance folder, as the skill does" test "$(grep -cF '[info] rule registry: unknown' "$OUT")" = 1 -a "$(grep -cF 'rule registry: present' "$OUT")" = 0

# Doctor reads the registry's name as the skill does (one stat rule): a dangling link at the
# name, a dangling governance-folder link, or a folder link to a plain file is passed over to the
# next folder; a link into a folder that cannot be searched is unknown. For each shape doctor's
# line and the skill's own status agree on which registry, if any, is there.
registry_shape() {  # registry_shape <name> <setup command...>: a workspace with a registry in the old folder
    local ws="$TMP/shape-$1"; shift
    mkdir -p "$ws/$BROOMVA_REPO_LEGACY_DIR" && git -C "$ws" init -q && printf 'version: 1\nrules: []\n' >"$ws/$BROOMVA_REPO_LEGACY_DIR/rules.yaml"
    (cd "$ws" && "$@")
    printf '%s\n' "$ws"
}
doctor_line() { (cd "$1" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" bash "$CLI" doctor 2>&1) | grep -F '[info] rule registry:'; }
skill_says() { (cd "$1" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" bash "$CLI" rules status 2>&1); }
mkdir -p "$TMP/shape-blocked/inner" && : >"$TMP/shape-blocked/inner/rules.yaml"
S1="$(registry_shape dangling-name sh -c "mkdir -p $BROOMVA_REPO_DIR && ln -s missing.yaml $BROOMVA_REPO_DIR/rules.yaml")"
S2="$(registry_shape dangling-folder ln -s missing-folder "$BROOMVA_REPO_DIR")"
S3="$(registry_shape folder-to-file sh -c ": >plainfile && ln -s plainfile $BROOMVA_REPO_DIR")"
S4="$(registry_shape into-locked sh -c "mkdir -p $BROOMVA_REPO_DIR && ln -s '$TMP/shape-blocked/inner/rules.yaml' $BROOMVA_REPO_DIR/rules.yaml")"
for ws in "$S1" "$S2" "$S3"; do
    is "doctor and the skill both read the old folder's registry past ${ws##*/}" test "$(doctor_line "$ws")" = "  [info] rule registry: present ($BROOMVA_REPO_LEGACY_DIR/rules.yaml)" -a "$(skill_says "$ws" | grep -c "$BROOMVA_REPO_LEGACY_DIR/rules.yaml is a registry")" = 1
done
chmod 000 "$TMP/shape-blocked"
shape4_doctor="$(doctor_line "$S4")"; shape4_skill="$(skill_says "$S4")"
chmod 700 "$TMP/shape-blocked"
is "a registry link into a folder that cannot be searched: doctor says unknown and the skill could not look" test "$(printf '%s\n' "$shape4_doctor" | grep -cF '[info] rule registry: unknown')" = 1 -a "$(printf '%s\n' "$shape4_skill" | grep -c 'could not be looked for')" = 1 -a "$(printf '%s\n' "$shape4_skill" | grep -cF 'a registry is written by bstack bootstrap')" = 0

# The same through a link: a governance folder that is a link into a folder that cannot be
# searched leaves absence unknown too.
mkdir -p "$TMP/linked-locked/blocked/gov" && git -C "$TMP/linked-locked" init -q && ln -s blocked/gov "$TMP/linked-locked/$BROOMVA_REPO_DIR" && chmod 000 "$TMP/linked-locked/blocked"
RC=0; ( cd "$TMP/linked-locked" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" bash "$CLI" doctor ) >"$OUT" 2>&1 || RC=$?
linked_doctor="$(grep -cF '[info] rule registry: unknown' "$OUT")"
RC=0; ( cd "$TMP/linked-locked" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" bash "$CLI" rules ) >"$OUT" 2>&1 || RC=$?
chmod 700 "$TMP/linked-locked/blocked"
is "a linked governance folder that cannot be searched: absence is unknown and no write is promised" test "$linked_doctor" = 1 -a "$(grep -cF 'a registry is written by bstack bootstrap' "$OUT")" = 0

# A skill that exits with a status it does not explain is named on stderr.
printf '# --pack; correct.py status\nraise SystemExit(77)\n' >"$TMP/silent77.py"
RC=0; ( cd "$BARE" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$TMP/silent77.py" BROOMVA_WORKSPACE="$BARE" bash "$CLI" rules ) >"$OUT" 2>"$OUT.err" || RC=$?
is "a silent skill exit is reported on stderr with its status" test "$RC" -eq 77 -a "$(grep -cF 'the correct skill exited 77' "$OUT.err")" = 1 -a ! -s "$OUT"
printf '# --pack; correct.py status\nraise SystemExit(1)\n' >"$TMP/silent1.py"
run_in "$BARE" env BSTACK_CORRECT="$TMP/silent1.py" bash "$CLI" rules
is "a silent exit 1 is reported with its status" test "$RC" -eq 1 -a "$(grep -cF 'the correct skill exited 1.' "$OUT")" = 1

# A workspace named in BROOMVA_WORKSPACE reaches the skill as given; a name that cannot mean
# one place (a newline, a leading ~) is refused before anything runs.
printf '#!/usr/bin/env python3\n# --pack; correct.py status\nimport sys\nprint("root=" + repr(sys.argv[sys.argv.index("--root") + 1]))\n' >"$TMP/root-correct.py"
mkdir -p "$TMP/named dir"
RC=0; ( cd "$OTHER" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$TMP/root-correct.py" BROOMVA_WORKSPACE="$TMP/named dir" bash "$SCRIPT" init ) >"$OUT" 2>&1 || RC=$?
is "a named workspace reaches the skill as given" test "$RC" -eq 0 -a "$(grep -cxF "root='$TMP/named dir'" "$OUT")" = 1
NAMED="$TMP/named
"
mkdir -p "$NAMED"
RC=0; ( cd "$OTHER" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$TMP/root-correct.py" BROOMVA_WORKSPACE="$NAMED" bash "$SCRIPT" init ) >"$OUT" 2>&1 || RC=$?
is "a named workspace holding a newline is refused and nothing runs" test "$RC" -eq 2 -a "$(grep -c '^root=' "$OUT")" = 0
mkdir -p "$OTHER/~/target"
RC=0; ( cd "$OTHER" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$TMP/root-correct.py" BROOMVA_WORKSPACE='~/target' bash "$SCRIPT" init ) >"$OUT" 2>&1 || RC=$?
rm -rf "${OTHER:?}/~"
is "a named workspace beginning with ~ is refused and nothing runs, even where ./~ exists" test "$RC" -eq 2 -a "$(grep -c '^root=' "$OUT")" = 0 -a "$(grep -c 'begins with ~' "$OUT")" = 1
# A skill path holding a newline is refused: the file checked must be the file run.
printf '# --pack; correct.py status\nprint("named skill")\n' >"$TMP/nl-skill.py
"
printf 'print("unchecked sibling")\n' >"$TMP/nl-skill.py"
RC=0; ( cd "$BARE" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$TMP/nl-skill.py
" BROOMVA_WORKSPACE="$BARE" bash "$SCRIPT" status ) >"$OUT" 2>&1 || RC=$?
is "a skill path holding a newline is refused and no other file runs" test "$RC" -eq 2 -a "$(grep -c 'unchecked sibling\|named skill' "$OUT")" = 0
# The caller's GIT_DIR / GIT_WORK_TREE reach neither the wrapper nor the skill: they neither
# dress a plain folder up as a repository nor turn a real one away.
mkdir -p "$TMP/plain-dir"
RC=0; ( cd "$OTHER" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$TMP/plain-dir" GIT_DIR="$OTHER/.git" GIT_WORK_TREE="$TMP/plain-dir" bash "$SCRIPT" init ) >"$OUT" 2>&1 || RC=$?
is "a plain folder named with a borrowed GIT_DIR gets no registry" test "$RC" -ne 0 -a ! -e "$TMP/plain-dir/$BROOMVA_REPO_LEGACY_DIR"
GITENVWS="$(new_ws gitenv-top)" || exit 1
RC=0; ( cd "$OTHER" && env HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" BROOMVA_WORKSPACE="$GITENVWS" GIT_DIR="$TMP/no-such-git-dir" bash "$SCRIPT" init ) >"$OUT" 2>&1 || RC=$?
is "a stray GIT_DIR does not turn a named repository away" test -f "$GITENVWS/$BROOMVA_REPO_LEGACY_DIR/rules.yaml"

# Workspace identity: with siblings that differ only by a trailing newline or by a space, every
# route that selects a workspace (named, the current directory, a link; a configured default is
# not read)
# either hands the skill the physical path of the directory meant, or refuses before it runs.
IDENT="$TMP/ident"; ID="$IDENT/ws"; TWIN="$IDENT/ws
"
for d in "$ID" "$TWIN" "$IDENT/my ws" "$IDENT/my"; do
    mkdir -p "$d/$BROOMVA_REPO_LEGACY_DIR" && git -C "$d" init -q && : >"$d/$BROOMVA_REPO_LEGACY_DIR/policy.yaml"
done
ln -s "$ID" "$IDENT/link"
ID_HOME="$(new_home ident-home)" || exit 1
SPACE_HOME="$(new_home ident-space-home)" || exit 1
mkdir -p "$ID_HOME/.bstack" "$SPACE_HOME/.bstack"
printf 'workspace: %s\n' "$ID" >"$ID_HOME/.bstack/config.yaml"
printf 'workspace: %s\n' "$IDENT/my ws" >"$SPACE_HOME/.bstack/config.yaml"
# reaches <expected root, or "refused"> <label> <cwd> [VAR=value ...]
reaches() {
    local want="$1" label="$2" cwd="$3" rc=0; shift 3
    ( cd "$cwd" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" BSTACK_CORRECT="$TMP/root-correct.py" "$@" bash "$CLI" rules status ) >"$OUT" 2>&1 || rc=$?
    if [ "$want" = refused ]; then
        is "$label" test "$rc" -eq 2 -a "$(grep -c '^root=' "$OUT")" = 0 -a "$(grep -c 'Nothing was run' "$OUT")" = 1
    else
        is "$label" test "$rc" -eq 0 -a "$(grep -c '^root=' "$OUT")" = 1 -a "$(grep -cxF "root='$want'" "$OUT")" = 1
    fi
}
reaches "$ID" "named: the skill gets the directory named" "$OTHER" BROOMVA_WORKSPACE="$ID"
reaches refused "named with a trailing newline: refused, the sibling is not reached" "$OTHER" BROOMVA_WORKSPACE="$TWIN"
reaches "$ID" "named through a link: the skill gets the physical directory" "$OTHER" BROOMVA_WORKSPACE="$IDENT/link"
reaches "$ID" "current directory: the skill gets that directory" "$ID"
reaches refused "current directory with a trailing newline: refused, the sibling is not reached" "$TWIN"
reaches "$OTHER" "configured: not read; the skill gets the current directory" "$OTHER" HOME="$ID_HOME"
reaches "$OTHER" "configured with a space the config reader drops: not read; the shorter sibling is not reached" "$OTHER" HOME="$SPACE_HOME"

# A .git file git does not accept is not a repository: doctor stops, as it does with none.
mkdir -p "$TMP/bogus" && : >"$TMP/bogus/.git"
RC=0; ( cd "$TMP/bogus" && env -u BROOMVA_WORKSPACE HOME="$HOME_PLAIN" BSTACK_CORRECT="$CORRECT" bash "$CLI" doctor ) >"$OUT" 2>&1 || RC=$?
is "doctor refuses a folder whose .git file is not a repository" test "$RC" -eq 3 -a "$(grep -c 'workspace not found' "$OUT")" = 1

is "the machine's own settings file was not touched" test "$(real_settings_sum)" = "$REAL_SETTINGS_BEFORE"

echo ""
echo "rules-pack: $PASS passed, $FAIL failed"
if [ "$FAIL" -gt 0 ]; then
    printf '  failed: %s\n' "${FAILED[@]}"
    exit 1
fi
if [ "$PASS" -ne "$EXPECTED_ASSERTIONS" ]; then
    echo "rules-pack: $PASS assertions ran, $EXPECTED_ASSERTIONS expected (a case stopped asserting, or one was added without the count)" >&2
    exit 1
fi
