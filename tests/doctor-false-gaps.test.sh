#!/usr/bin/env bash
# doctor-false-gaps.test.sh (BRO-4249)
#
#   wave    doctor looked for bin/bstack-wave and scripts/wave.py in the
#           workspace; they ship in the bstack install.
#   sensor  leverage-sensor.py and leverage-ship-sensor.py fell back to the
#           current directory, so a session started in $HOME created and wrote
#           the legacy state folder there. Now $HOME is never a workspace,
#           however it is reached: the current directory, a git repo at $HOME,
#           --workspace, a symlink, a case-insensitive alias. Without a
#           workspace the hook-facing modes exit 0 and say why on stderr;
#           --json and --closure print a JSON refusal and exit 1.
#   hook    hooks/bstack-hook-guard.sh and scripts/knowledge-wakeup-hook.sh
#           apply the same rule against $HOME by file identity (`-ef`), and
#           survive an unset $HOME; the sensors also check the password
#           database's home.
#
# Hermetic: temp dirs only; inherited git state is cleared for the whole file
# and discovery is fenced with GIT_CEILING_DIRECTORIES. The legacy folder name
# is read from the path registry, not spelled here.
set -uo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY \
      BSTACK_WORKSPACE BROOMVA_WORKSPACE CDPATH

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$TMP"' EXIT
export GIT_CEILING_DIRECTORIES="$TMP"
fail=0
pass() { echo "  PASS  $1"; }
bad() { echo "  FAIL  $1"; fail=1; }
check() { if eval "$2"; then pass "$1"; else bad "$1"; fi; }

STATE_DIRS="$(python3 -I -c 'import sys, os; sys.path.insert(0, sys.argv[1]); import broomva_paths as b; print(" ".join(sorted({os.path.dirname(r) for r in b.repo_rels("policy")})))' "$ROOT/scripts")"
[ -n "$STATE_DIRS" ] || { echo "  FAIL  could not read state folder names from the registry"; exit 1; }
LEGACY="$(printf '%s\n' $STATE_DIRS | grep -v broomva | head -1)"
govern() { for sd in $STATE_DIRS; do mkdir -p "$1/$sd"; done; }
nofiles() { [ "$(find "$1" -type f -not -path '*/.git/*' | wc -l | tr -d ' ')" = 0 ]; }
jsonok() { python3 -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if ($1) else 1)" "$TMP/out" "${2:-}"; }

# ── wave ────────────────────────────────────────────────────────────────────
WS="$TMP/ws"; mkdir -p "$WS" "$TMP/dochome"; git -C "$WS" init -q
[ -d "$WS/.git" ] || { echo "  FAIL  setup: git init $WS"; exit 1; }
DOC="$(HOME="$TMP/dochome" BROOMVA_WORKSPACE="$WS" bash "$ROOT/scripts/doctor.sh" 2>&1)"
check "wave: found in the install" "grep -q '\[ok\] P19 mechanism' <<<\"\$DOC\""
cp -R "$ROOT" "$TMP/install"; rm -f "$TMP/install/scripts/wave.py"
DOC="$(HOME="$TMP/dochome" BROOMVA_WORKSPACE="$WS" bash "$TMP/install/scripts/doctor.sh" 2>&1)"
check "wave: an install without wave.py is a gap" "grep -q '\[gap\] P19 mechanism' <<<\"\$DOC\""

# skipped schema sections name the python3 they checked: a shim first on PATH
# that lacks jsonschema and PyYAML must be the interpreter the skip line names
SHIM="$TMP/shim"; mkdir -p "$SHIM"
printf '#!/bin/bash\nfor a in "$@"; do case "$a" in "import jsonschema, yaml"|"import yaml") exit 1;; esac; done\nexec %s "$@"\n' "$(command -v python3)" > "$SHIM/python3"
chmod +x "$SHIM/python3"
mkdir -p "$WS/$LEGACY" && printf 'gates: []\n' > "$WS/$LEGACY/policy.yaml"  # §11 runs only with a policy
DOC="$(PATH="$SHIM:$PATH" HOME="$TMP/dochome" BROOMVA_WORKSPACE="$WS" bash "$ROOT/scripts/doctor.sh" 2>&1)"
check "doctor §10: the skip line names the python3 it checked" "grep -qF 'not installed in $SHIM/python3' <<<\"\$DOC\""
check "doctor §11: the skip line names the python3 it checked" "grep -qF 'gate-enforcement lint ($SHIM/python3)' <<<\"\$DOC\""

# ── sensors ─────────────────────────────────────────────────────────────────
for s in leverage-sensor.py leverage-ship-sensor.py; do
  S="$ROOT/scripts/$s"; b="${s%.py}"
  # a governed home, entered directly
  h="$TMP/h1-$b"; mkdir -p "$h"; govern "$h"
  (cd "$h" && HOME="$h" python3 -I "$S" >"$TMP/out" 2>"$TMP/err"); rc=$?
  check "$s: in \$HOME, exit 0 and say why" "[ $rc = 0 ] && grep -q 'no workspace' '$TMP/err'"
  check "$s: in \$HOME, write nothing" "nofiles '$h'"
  (cd "$h" && HOME="$h" python3 -I "$S" --json >"$TMP/out" 2>/dev/null); rc=$?
  check "$s --json: in \$HOME, exit 1 with a JSON refusal" "[ $rc = 1 ] && jsonok 'd[\"workspace\"] is None and d[\"error\"]'"
  # a home that is a git repo, with no state folder yet
  h="$TMP/h2-$b"; mkdir -p "$h"; git -C "$h" init -q
  [ -d "$h/.git" ] || { echo "  FAIL  setup: git init $h"; exit 1; }
  (cd "$h" && HOME="$h" GIT_CEILING_DIRECTORIES="$TMP" python3 -I "$S" --json >/dev/null 2>&1)
  check "$s: a git repo at \$HOME is not a workspace" "[ ! -e '$h/$LEGACY' ] && nofiles '$h'"
  # --workspace naming $HOME through a symlink
  h="$TMP/h3-$b"; mkdir -p "$h"; govern "$h"; ln -s "$h" "$TMP/h3link-$b"
  [ "$TMP/h3link-$b" -ef "$h" ] || { echo "  FAIL  setup: symlink to $h"; exit 1; }
  (cd "$TMP" && HOME="$h" python3 -I "$S" --workspace "$TMP/h3link-$b" >/dev/null 2>&1)
  check "$s: --workspace through a symlink to \$HOME writes nothing" "nofiles '$h'"
  # a case-insensitive alias of $HOME (only where the file system folds case)
  h="$TMP/CaseHome-$b"; mkdir -p "$h"; govern "$h"
  if [ -d "$TMP/casehome-$b" ]; then
    (cd "$h" && HOME="$TMP/casehome-$b" python3 -I "$S" >/dev/null 2>&1)
    check "$s: a case alias of \$HOME writes nothing" "nofiles '$h'"
  else
    echo "  SKIP  $s: case alias (case-sensitive file system)"
  fi
done

# the password database's home is $HOME even when $HOME says otherwise
PWHOME="$(python3 -I -c 'import os, pwd; print(pwd.getpwuid(os.getuid()).pw_dir)')"
[ -d "$PWHOME" ] || { echo "  FAIL  setup: no password-database home"; exit 1; }
(cd "$TMP" && HOME="$TMP/elsewhere" python3 -I "$ROOT/scripts/leverage-sensor.py" --workspace "$PWHOME" --json --no-store >"$TMP/out" 2>/dev/null); rc=$?
check "leverage-sensor.py: the password-database home is refused when \$HOME differs" "[ $rc = 1 ] && jsonok 'd[\"workspace\"] is None'"
(cd "$TMP" && HOME="$TMP/elsewhere" python3 -I "$ROOT/scripts/leverage-ship-sensor.py" --workspace "$PWHOME" --json >"$TMP/out" 2>/dev/null); rc=$?
check "leverage-ship-sensor.py: the password-database home is refused when \$HOME differs" "[ $rc = 1 ] && jsonok 'd[\"workspace\"] is None'"

# `link/..` names the link target's parent, not the link's parent
L="$TMP/dotdot"; mkdir -p "$L/real/sub"; govern "$L/real"; ln -s "$L/real/sub" "$L/link"
(cd "$L" && HOME="$L" python3 -I "$ROOT/scripts/leverage-sensor.py" --workspace link/.. --json --no-store >"$TMP/out" 2>/dev/null)
check "leverage-sensor.py: --workspace link/.. resolves physically, not to \$HOME" "jsonok 'd.get(\"workspace\") and __import__(\"os\").path.samefile(d[\"workspace\"], sys.argv[2])' '$L/real'"

# positive control: a governed directory that is not $HOME is measured
g="$TMP/g"; mkdir -p "$g"; govern "$g"
(cd "$g" && HOME="$TMP/elsewhere" python3 -I "$ROOT/scripts/leverage-sensor.py" --json --no-store >"$TMP/out" 2>/dev/null)
check "leverage-sensor.py: a governed directory that is not \$HOME is measured" "jsonok 'd.get(\"workspace\") and __import__(\"os\").path.samefile(d[\"workspace\"], sys.argv[2])' '$g'"

d="$TMP/closure"; mkdir -p "$d"; govern "$d"
(cd "$d" && HOME="$d" python3 -I "$ROOT/scripts/leverage-sensor.py" --closure >"$TMP/out" 2>/dev/null); rc=$?
check "leverage-sensor.py --closure: in \$HOME, exit 1 with closed=false" "[ $rc = 1 ] && jsonok 'd[\"closed\"] is False'"

d="$TMP/fixture"; mkdir -p "$d"; echo '[]' > "$TMP/prs.json"
(cd "$d" && HOME="$d" python3 -I "$ROOT/scripts/leverage-ship-sensor.py" --fixture "$TMP/prs.json" --config-json '{"repos":[]}' --json >"$TMP/out" 2>/dev/null); rc=$?
check "ship --fixture --config-json: runs without a workspace" "[ $rc = 0 ] && jsonok 'True' && nofiles '$d'"
(cd "$d" && HOME="$d" python3 -I "$ROOT/scripts/leverage-ship-sensor.py" --fixture "$TMP/prs.json" --json >"$TMP/out" 2>/dev/null); rc=$?
check "ship --fixture: runs without a workspace on default setpoints" "[ $rc = 0 ] && jsonok 'True' && nofiles '$d'"
(cd "$TMP" && HOME="$d" python3 -I "$ROOT/scripts/leverage-ship-sensor.py" --workspace "$d" --fixture "$TMP/prs.json" --json >"$TMP/out" 2>/dev/null); rc=$?
check "ship --fixture: an explicit --workspace \$HOME is refused" "[ $rc = 1 ] && jsonok 'd[\"workspace\"] is None and \"refused\" in d[\"error\"]'"
(cd "$TMP" && HOME="$d" BROOMVA_WORKSPACE="$d" python3 -I "$ROOT/scripts/leverage-ship-sensor.py" --no-store --json >"$TMP/out" 2>/dev/null); rc=$?
check "ship --no-store: BROOMVA_WORKSPACE=\$HOME is refused" "[ $rc = 1 ] && jsonok 'd[\"workspace\"] is None and \"refused\" in d[\"error\"]'"

# ── hooks ───────────────────────────────────────────────────────────────────
# Stub sensors record whether the wakeup hook called them (its first call is
# synchronous, so the check does not race the backgrounded second one).
H="$TMP/hookcopy"; mkdir -p "$H"; cp "$ROOT/scripts/knowledge-wakeup-hook.sh" "$H/"
for s in leverage-sensor.py leverage-ship-sensor.py; do
  printf 'import sys\nopen(%s, "a").write(" ".join(sys.argv) + "\\n")\n' "'$TMP/called'" > "$H/$s"
done
wake() { rm -f "$TMP/called"; local dir="$1"; shift; (cd "$dir" && "$@" bash "$H/knowledge-wakeup-hook.sh" >/dev/null 2>"$TMP/err"); }
guard() { rm -f "$TMP/ran"; local dir="$1"; shift; (cd "$dir" && "$@" bash "$ROOT/hooks/bstack-hook-guard.sh" touch "$TMP/ran" >/dev/null 2>"$TMP/err"); }

h="$TMP/hk-home"; mkdir -p "$h"; govern "$h"; ln -s "$h" "$TMP/hk-link"
wake "$h" env HOME="$h";                   check "wakeup hook: in \$HOME, runs no sensor" "[ ! -e '$TMP/called' ]"
guard "$h" env HOME="$h";                  check "hook guard: in \$HOME, runs nothing" "[ ! -e '$TMP/ran' ]"
wake "$h" env HOME="$TMP/hk-link";         check "wakeup hook: \$HOME behind a symlink, runs no sensor" "[ ! -e '$TMP/called' ]"
guard "$h" env HOME="$TMP/hk-link";        check "hook guard: \$HOME behind a symlink, runs nothing" "[ ! -e '$TMP/ran' ]"
wake "$h" env HOME="$h" CDPATH="$TMP/ws";  check "wakeup hook: CDPATH does not disguise \$HOME" "[ ! -e '$TMP/called' ]"
# a decoy named like the workspace on CDPATH: `cd hk-home` would land there
mkdir -p "$TMP/cdpath/hk-home"
wake "$TMP" env HOME="$h" BROOMVA_WORKSPACE=hk-home CDPATH="$TMP/cdpath"; check "wakeup hook: a relative workspace with CDPATH is still \$HOME" "[ ! -e '$TMP/called' ]"
guard "$TMP" env HOME="$h" BROOMVA_WORKSPACE=hk-home CDPATH="$TMP/cdpath"; check "hook guard: a relative workspace with CDPATH is still \$HOME" "[ ! -e '$TMP/ran' ]"

n="$TMP/hk-plain"; mkdir -p "$n"
wake "$n" env HOME="$TMP/elsewhere";       check "wakeup hook: an ungoverned non-git directory runs no sensor" "[ ! -e '$TMP/called' ]"

g="$TMP/hk-gov"; mkdir -p "$g"; govern "$g"
wake "$g" env HOME="$TMP/elsewhere";       check "wakeup hook: a governed directory that is not \$HOME runs the sensor" "[ -e '$TMP/called' ]"
guard "$g" env HOME="$TMP/elsewhere";      check "hook guard: a governed directory that is not \$HOME runs the hook" "[ -e '$TMP/ran' ]"
wake "$g" env -u HOME;                     check "wakeup hook: an unset \$HOME raises no error" "! grep -q 'unbound variable' '$TMP/err'"
guard "$g" env -u HOME;                    check "hook guard: an unset \$HOME raises no error" "! grep -q 'unbound variable' '$TMP/err'"

exit "$fail"
