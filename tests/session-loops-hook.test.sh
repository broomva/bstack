#!/usr/bin/env bash
# tests/session-loops-hook.test.sh — BRO-2932 session-loop hook (loop layer P3).
#
# hooks/session-loops-hook.py appends a session's crons to
# <BROOMVA_HOME>/ledger/loops/session.jsonl. The payloads in
# tests/fixtures/session-loops/ were captured from a real interactive session on
# Claude Code 2.1.280 (CronCreate, one cron fire, CronDelete, /exit), with only
# the home directory renamed. Every case runs against a temp BROOMVA_HOME and a
# temp HOME; the operator's real ledger is never touched.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOOK="$REPO/hooks/session-loops-hook.py"
WRITER="$REPO/scripts/broomva_home.py"
FX="$REPO/tests/fixtures/session-loops"
PASS=0; FAIL=0
pass() { echo "  [ok] $1"; PASS=$((PASS + 1)); }
fail() { echo "  [FAIL] $1"; FAIL=$((FAIL + 1)); }
check() { if "${@:2}"; then pass "$1"; else fail "$1"; fi; }

echo "── session-loops-hook (BRO-2932) ───────────────────────────────────"
command -v python3 >/dev/null 2>&1 || { echo "  [FAIL] python3 not available"; exit 1; }
[ -f "$HOOK" ] || { echo "  [FAIL] missing $HOOK"; exit 1; }

T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
T="$(cd "$T" && pwd -P)"
mkdir -p "$T/neutral" "$T/home"
# The ambient session must not leak its own ids or homes into a case.
unset PASEO_AGENT_ID CLAUDE_PID BROOMVA_HOME BROOMVA_WORKSPACE MAESTRO_WORKSPACE BSTACK_WORKSPACE BSTACK_STATE_DIR CLAUDE_PLUGIN_ROOT

# hook HOMEDIR FIXTURE-OR-JSON [VAR=value ...] — one event; prints the exit code
hook() {
    local bh="$1" input="$2"; shift 2
    [ -f "$input" ] && input="$(cat "$input")"
    [ -e "$bh" ] || mkdir -p "$bh"   # the hook writes only into an existing home (BRO-4316)
    ( cd "$T/neutral" && printf '%s' "$input" | env HOME="$T/home" BROOMVA_HOME="$bh" "$@" \
        python3 -I "$HOOK" 2>> "$bh.stderr"; echo "$?" )
}
stream() { echo "$1/ledger/loops/session.jsonl"; }
lines() { if [ -f "$(stream "$1")" ]; then wc -l < "$(stream "$1")" | tr -d ' '; else echo 0; fi; }
types() { python3 -I -c 'import json,sys; print(" ".join(json.loads(l)["type"].split(".", 1)[1] for l in open(sys.argv[1])))' "$(stream "$1")"; }
verify() { ( cd "$T/neutral" && BROOMVA_HOME="$1" python3 -I "$WRITER" verify loops/session >/dev/null 2>&1 ); }
# jq-free field read: field PATH-INSIDE-EVENT over line N (1-based)
field() { python3 -I -c '
import json, sys
e = json.loads(open(sys.argv[1]).read().splitlines()[int(sys.argv[2]) - 1])
for k in sys.argv[3].split("."):
    e = e.get(k) if isinstance(e, dict) else None
print(json.dumps(e))' "$(stream "$1")" "$2" "$3"; }
with() {  # with FIXTURE KEY=JSON ... — the fixture with top-level keys replaced
    python3 -I -c '
import json, sys
d = json.load(open(sys.argv[1]))
for kv in sys.argv[2:]:
    k, v = kv.split("=", 1)
    d[k] = json.loads(v)
print(json.dumps(d))' "$@"
}

# ── 1. the captured session, replayed in order ───────────────────────────────
H1="$T/h1"
rcs=""
for f in "$FX"/*.json; do rcs="$rcs$(hook "$H1" "$f" PASEO_AGENT_ID=agent-1 CLAUDE_PID=4242)"; done
check "every captured event exits 0" [ "$rcs" = "000000000" ]
check "the stream reads: created, snapshot, run, deleted, snapshot, ended" \
    [ "$(types "$H1")" = "session.cron_created session.snapshot run.started session.cron_deleted session.snapshot session.ended" ]
check "broomva_home.py verify prints ok over the stream" verify "$H1"
check "cron_created comes from the PostToolUse (via CronCreate)" [ "$(field "$H1" 1 data.via)" = '"CronCreate"' ]
check "the subject is loop:cc/<session>/<cron id>" \
    [ "$(field "$H1" 1 subject)" = '"loop:cc/53305082-37ff-47ed-b9aa-1b33ec806891/25b1e2a5"' ]
check "refs name the session and the agent" \
    [ "$(field "$H1" 1 refs)" = '{"agent": "agent:agent-1", "session": "session:53305082-37ff-47ed-b9aa-1b33ec806891"}' ]
check "the actor is the Paseo agent" [ "$(field "$H1" 1 actor)" = '"agent:agent-1"' ]
check "data carries the pid" [ "$(field "$H1" 1 data.pid)" = 4242 ]
check "data carries the cron and recurring" \
    [ "$(field "$H1" 1 data.cron)$(field "$H1" 1 data.recurring)" = '"* * * * *"true' ]
check "the cron fire is loop.run.started on the cron's subject" \
    [ "$(field "$H1" 3 subject)" = "$(field "$H1" 1 subject)" ]
check "the run names its cron_created as cause" [ "$(field "$H1" 3 cause)" = "$(field "$H1" 1 id)" ]
check "cron_deleted comes from the PostToolUse (via CronDelete)" [ "$(field "$H1" 4 data.via)" = '"CronDelete"' ]
check "the empty snapshot says count 0" [ "$(field "$H1" 5 data.count)" = 0 ]
check "SessionEnd records its reason" [ "$(field "$H1" 6 data.reason)" = '"prompt_input_exit"' ]
check "SessionEnd removes the session's cache" [ ! -e "$H1/cache/session-loops/53305082-37ff-47ed-b9aa-1b33ec806891.json" ]
check "nothing went to stderr" [ ! -s "$H1.stderr" ]

# ── 2. a session that never had a cron writes nothing, keeps no cache ────────
H2="$T/h2"
for f in 01-session-start 02-prompt-plain 08-stop-no-crons 09-session-end; do hook "$H2" "$FX/$f.json" >/dev/null; done
check "no cron, no stream" [ ! -e "$(stream "$H2")" ]
check "no cron, no cache file" [ ! -e "$H2/cache" ]

# ── 3. Stop alone (no PostToolUse seen): the snapshot diff finds the cron ────
H3="$T/h3"
hook "$H3" "$FX/04-stop-one-cron.json" >/dev/null
hook "$H3" "$FX/04-stop-one-cron.json" >/dev/null
hook "$H3" "$FX/04-stop-one-cron.json" >/dev/null
check "three identical Stops write once: created + snapshot" [ "$(types "$H3")" = "session.cron_created session.snapshot" ]
check "found by the diff: via snapshot" [ "$(field "$H3" 1 data.via)" = '"snapshot"' ]
check "first sight of the session: createdAt is a lower bound" [ "$(field "$H3" 1 data.created_at_lower_bound)" = true ]
check "no agent id: the actor is the hook" [ "$(field "$H3" 1 actor)" = '"hook:session-loops"' ]
check "no agent id: refs carry the session only" [ "$(field "$H3" 1 refs)" = '{"session": "session:53305082-37ff-47ed-b9aa-1b33ec806891"}' ]
hook "$H3" "$FX/02-prompt-plain.json" >/dev/null
check "a prompt that is not the cron's records no run" [ "$(lines "$H3")" = 2 ]
hook "$H3" "$FX/05-prompt-cron-fire.json" >/dev/null
check "the cron's prompt records a run" [ "$(types "$H3" | awk '{print $NF}')" = "run.started" ]
hook "$H3" "$FX/08-stop-no-crons.json" >/dev/null
check "a cron gone from the snapshot is deleted via snapshot" \
    [ "$(field "$H3" 4 type)$(field "$H3" 4 data.via)" = '"loop.session.cron_deleted""snapshot"' ]
hook "$H3" "$FX/08-stop-no-crons.json" >/dev/null
check "a second empty Stop writes nothing" [ "$(lines "$H3")" = 5 ]
check "verify ok" verify "$H3"

# A cron created mid-session (the cache already exists) is not a lower bound.
hook "$H3" "$(with "$FX/04-stop-one-cron.json" 'session_crons=[{"id":"abc12345","schedule":"*/5 * * * *","recurring":true,"prompt":"second"}]')" >/dev/null
check "a cron first seen mid-session is not marked a lower bound" \
    [ "$(field "$H3" 6 type)$(field "$H3" 6 data.created_at_lower_bound)" = '"loop.session.cron_created"null' ]

# ── 4. secrets: only a digest and a scrubbed 120-char head ever land ─────────
H4="$T/h4"
SECRET="ghp_$(printf 'a%.0s' $(seq 1 36))"
LONG="tick: $(printf 'x%.0s' $(seq 1 300))"
hook "$H4" "$(with "$FX/04-stop-one-cron.json" "session_crons=[{\"id\":\"s1\",\"schedule\":\"* * * * *\",\"recurring\":true,\"prompt\":\"deploy with $SECRET now\"},{\"id\":\"s2\",\"schedule\":\"* * * * *\",\"recurring\":true,\"prompt\":\"$LONG\"}]")" >/dev/null
check "a secret in a prompt never reaches the stream" sh -c "! grep -q '$SECRET' '$(stream "$H4")'"
check "the prompt head holding it is redacted whole" [ "$(field "$H4" 1 data.prompt_head)" = '"[redacted]"' ]
check "a long prompt is cut to 120 characters" [ "$(field "$H4" 2 data.prompt_head | tr -d '"' | wc -c | tr -d ' ')" = 121 ]
CUT="$(printf 'y%.0s' $(seq 1 100))"
hook "$H4" "$(with "$FX/04-stop-one-cron.json" "session_crons=[{\"id\":\"s3\",\"schedule\":\"* * * * *\",\"recurring\":true,\"prompt\":\"$CUT $SECRET\"}]")" >/dev/null
check "a secret cut by the 120-character head is still redacted" \
    [ "$(field "$H4" 4 data.via)$(field "$H4" 4 data.prompt_head)" = '"snapshot""[redacted]"' ]
check "no fragment of it lands either" sh -c "! grep -q 'ghp_aaaa' '$(stream "$H4")'"
check "the cache keeps no prompt text" sh -c "! grep -q 'tick: xxx' '$H4/cache/session-loops/'*.json"

# ── 5. Private scope: scope sri, no prompt head (BRO-4316) ───────────────────
# The roots come from the workspace's private_scope_roots file, resolved through
# scripts/broomva_paths.py (the current layout, .broomva/, is used here).
roots() { mkdir -p "$1/.broomva" && printf '%b' "$2" > "$1/.broomva/private-scope-roots.txt"; }
stop_in() { hook "$1" "$(with "$FX/04-stop-one-cron.json" "cwd=\"$2\"")" "${@:3}" >/dev/null; }
scope_head() { echo "$(field "$1" "${2:-1}" data.scope)$(field "$1" "${2:-1}" data.prompt_head | cut -c1-1)"; }
PRIV='"sri"n'; OPEN='null"'
# A trailing slash, a doubled slash after ~, a comment and a blank line.
roots "$T/ws" '# comment\n\n~/client/checkouts/\n~//client/double\nwork/client\n'
mkdir -p "$T/home/client/checkouts/w1" "$T/home/client/double/w1" "$T/home/client/checkouts-other/w1" "$T/ws/other" "$T/nows"
H5="$T/h5"
stop_in "$H5" "$T/home/client/checkouts/w1" BROOMVA_WORKSPACE="$T/ws"
check "under a private root: scope sri" [ "$(field "$H5" 1 data.scope)" = '"sri"' ]
check "under a private root: no prompt_head" [ "$(field "$H5" 1 data.prompt_head)" = null ]
check "under a private root: the snapshot omits it too" sh -c "! grep -q prompt_head '$(stream "$H5")'"
H="$T/h5-dbl"; stop_in "$H" "$T/home/client/double/w1" BROOMVA_WORKSPACE="$T/ws"
check "a ~// root still lands under HOME" [ "$(scope_head "$H")" = "$PRIV" ]
H="$T/h5-root"; stop_in "$H" "$T/home/client/checkouts" BROOMVA_WORKSPACE="$T/ws"
check "the root itself is private" [ "$(scope_head "$H")" = "$PRIV" ]
H="$T/h5-sib"; stop_in "$H" "$T/home/client/checkouts-other/w1" BROOMVA_WORKSPACE="$T/ws"
check "a sibling sharing the root's prefix is not private" [ "$(scope_head "$H")" = "$OPEN" ]
H="$T/h5-ws"; stop_in "$H" "$T/ws/other" BROOMVA_WORKSPACE="$T/ws"
check "a blank line does not make the whole workspace private" [ "$(scope_head "$H")" = "$OPEN" ]
# A worktree of a repo under a workspace-relative root, checked out elsewhere, resolves through git.
mkdir -p "$T/ws/work/client" && git -C "$T/ws/work/client" init -q repo && \
    git -C "$T/ws/work/client/repo" -c core.hooksPath=/dev/null -c user.email=t@t -c user.name=t commit -q --allow-empty -m init && \
    git -C "$T/ws/work/client/repo" worktree add -q "$T/elsewhere-wt" 2>/dev/null
H5b="$T/h5b"; stop_in "$H5b" "$T/elsewhere-wt" BROOMVA_WORKSPACE="$T/ws"
check "a worktree of a workspace-relative root anywhere: scope sri" [ "$(field "$H5b" 1 data.scope)" = '"sri"' ]
H5c="$T/h5c"; stop_in "$H5c" "$T/home/client/checkouts/w1" BROOMVA_WORKSPACE="$T/nows"
check "no roots file in the workspace: no private scope, prompt head kept" [ "$(scope_head "$H5c")" = "$OPEN" ]
# Symlinks on either side: a root that is a link, and a cwd reached through one.
mkdir -p "$T/real/w1" && ln -s "$T/real" "$T/home/linkroot" && ln -s "$T/home/client/checkouts/w1" "$T/alias-cwd"
roots "$T/wsl" '~/linkroot\n~/client/checkouts\n'
H="$T/h5-lroot"; stop_in "$H" "$T/real/w1" BROOMVA_WORKSPACE="$T/wsl"
check "a root that is a symlink covers its target" [ "$(scope_head "$H")" = "$PRIV" ]
H="$T/h5-lcwd"; stop_in "$H" "$T/alias-cwd" BROOMVA_WORKSPACE="$T/wsl"
check "a cwd reached through a symlink is private" [ "$(scope_head "$H")" = "$PRIV" ]
# How the workspace is found: each source on its own, with no BROOMVA_WORKSPACE.
roots "$T/home/wsc" '~/client/checkouts\n'
mkdir -p "$T/state" && printf 'profile: x\nworkspace: ~/wsc   # primary\n' > "$T/state/config.yaml"
H="$T/h5-cfg"; stop_in "$H" "$T/home/client/checkouts/w1" BSTACK_STATE_DIR="$T/state"
check "workspace: from config.yaml, with ~ and an inline comment" [ "$(scope_head "$H")" = "$PRIV" ]
H="$T/h5-cfg-open"; stop_in "$H" "$T/ws/other" BSTACK_STATE_DIR="$T/state"
check "and a checkout outside its roots keeps its head (the workspace really resolved)" [ "$(scope_head "$H")" = "$OPEN" ]
H="$T/h5-tilde"; stop_in "$H" "$T/home/client/checkouts/w1" BROOMVA_WORKSPACE='~/wsc'
check "BROOMVA_WORKSPACE=~/... is expanded" [ "$(scope_head "$H")" = "$PRIV" ]
H="$T/h5-tilde-open"; stop_in "$H" "$T/ws/other" BROOMVA_WORKSPACE='~/wsc'
check "and a checkout outside its roots keeps its head" [ "$(scope_head "$H")" = "$OPEN" ]
H="$T/h5-maestro"; stop_in "$H" "$T/home/client/checkouts/w1" MAESTRO_WORKSPACE="$T/home/wsc"
check "MAESTRO_WORKSPACE is a workspace source too" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/home2/client/checkouts/w1" && roots "$T/home2/broomva" '~/client/checkouts\n'
H="$T/h5-default"; stop_in "$H" "$T/home2/client/checkouts/w1" HOME="$T/home2"
check "no env and no config: the default ~/broomva" [ "$(scope_head "$H")" = "$PRIV" ]
H="$T/h5-rel"; stop_in "$H" "$T/home/client/checkouts/w1" BROOMVA_WORKSPACE=relws
check "a relative BROOMVA_WORKSPACE cannot be resolved: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
# An unreadable roots file fails closed and is not cached.
roots "$T/wsu" '~/client/checkouts\n' && chmod 000 "$T/wsu/.broomva/private-scope-roots.txt"
H="$T/h5-unread"; stop_in "$H" "$T/plain-unread" BROOMVA_WORKSPACE="$T/wsu"
chmod 644 "$T/wsu/.broomva/private-scope-roots.txt"
check "an unreadable roots file: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
check "and that answer is not cached" sh -c "! grep -q '\"private\"' '$H/cache/session-loops/'*.json"
# A cached answer is dropped when the roots file changes.
mkdir -p "$T/home/late/w1" && roots "$T/wsc2" '~/client/checkouts\n'
H="$T/h5-late"
stop_in "$H" "$T/home/late/w1" BROOMVA_WORKSPACE="$T/wsc2"
sleep 1; roots "$T/wsc2" '~/client/checkouts\n~/late\n'
hook "$H" "$(with "$FX/04-stop-one-cron.json" "cwd=\"$T/home/late/w1\"" \
    'session_crons=[{"id":"n2","schedule":"* * * * *","recurring":true,"prompt":"second prompt"}]')" BROOMVA_WORKSPACE="$T/wsc2" >/dev/null
check "before the root was listed: prompt head kept" [ "$(scope_head "$H" 1)" = "$OPEN" ]
n2() { python3 -I -c '
import json, sys
for l in open(sys.argv[1]):
    e = json.loads(l)
    if e["type"] == "loop.session.cron_created" and e["subject"].endswith("/n2"):
        print(e["data"].get("scope"), "prompt_head" in e["data"])' "$(stream "$H")"; }
check "after it is listed: the cached answer is dropped" [ "$(n2)" = "sri False" ]
# PostToolUse and UserPromptSubmit carry the scope too.
H="$T/h5-tool"
hook "$H" "$(with "$FX/03-posttool-croncreate.json" "cwd=\"$T/home/client/checkouts/w1\"")" BROOMVA_WORKSPACE="$T/ws" >/dev/null
check "CronCreate under a private root: scope sri" [ "$(scope_head "$H")" = "$PRIV" ]
stop_in "$H" "$T/home/client/checkouts/w1" BROOMVA_WORKSPACE="$T/ws"
hook "$H" "$(with "$FX/05-prompt-cron-fire.json" "cwd=\"$T/home/client/checkouts/w1\"")" BROOMVA_WORKSPACE="$T/ws" >/dev/null
check "a cron fire under a private root: scope sri" \
    [ "$(python3 -I -c 'import json,sys; e=[json.loads(l) for l in open(sys.argv[1])][-1]; print(e["type"], e["data"].get("scope"), "prompt_head" in e["data"])' "$(stream "$H")")" = "loop.run.started sri False" ]

# ── 5b. P20 round 2 (BRO-4316): the cases the second review found untested ───
# The legacy layout, named by the path reader rather than spelled here.
LEGACY="$(python3 -I -c 'import importlib.util as u, sys
s = u.spec_from_file_location("bp", sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m)
print(m.REPO_LEGACY_DIR)' "$REPO/scripts/broomva_paths.py")"
mkdir -p "$T/wsleg/$LEGACY" && printf '~/client/checkouts\n' > "$T/wsleg/$LEGACY/private-scope-roots.txt"
H="$T/h5b-leg"; stop_in "$H" "$T/home/client/checkouts/w1" BROOMVA_WORKSPACE="$T/wsleg"
check "the legacy repo layout is read too" [ "$(scope_head "$H")" = "$PRIV" ]
# git: a failure other than "not a git repository" fails closed; a translated
# "not a git repository" does not, because git runs with LC_ALL=C.
mkdir -p "$T/shim-dubious" "$T/shim-l10n" "$T/plain-git"
printf '#!/bin/sh\necho "fatal: detected dubious ownership in repository" >&2\nexit 128\n' > "$T/shim-dubious/git"
printf '#!/bin/sh\nif [ "$LC_ALL" = C ]; then echo "fatal: not a git repository (or any of the parent directories): .git" >&2\nelse echo "fatal: no es un repositorio git" >&2; fi\nexit 128\n' > "$T/shim-l10n/git"
chmod +x "$T/shim-dubious/git" "$T/shim-l10n/git"
H="$T/h5b-dub"; stop_in "$H" "$T/plain-git" BROOMVA_WORKSPACE="$T/ws" PATH="$T/shim-dubious:$PATH"
check "a git error other than 'not a git repository': fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
H="$T/h5b-l10n"; stop_in "$H" "$T/plain-git" BROOMVA_WORKSPACE="$T/ws" PATH="$T/shim-l10n:$PATH" LANG=es_ES.UTF-8 LANGUAGE=es
check "a non-English locale still recognises 'not a git repository'" [ "$(scope_head "$H")" = "$OPEN" ]
# An empty HOME: ~ is the account's home, never "/" (a root under / would not be private).
H="$T/h5b-nohome"; stop_in "$H" "/client/checkouts/w1" BROOMVA_WORKSPACE="$T/ws" HOME=
check "an empty HOME does not turn ~/x into /x" [ "$(scope_head "$H")" = "$OPEN" ]
# Lines and config the reader cannot place fail closed.
roots "$T/wsuser" '~someone/checkouts\n'
H="$T/h5b-user"; stop_in "$H" "$T/plain-git" BROOMVA_WORKSPACE="$T/wsuser"
check "a ~user root is refused: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
H="$T/h5b-relstate"; stop_in "$H" "$T/plain-git" BSTACK_STATE_DIR=relstate
check "a relative BSTACK_STATE_DIR: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/state-unread" && printf 'workspace: %s\n' "$T/ws" > "$T/state-unread/config.yaml" && chmod 000 "$T/state-unread/config.yaml"
H="$T/h5b-cfgunread"; stop_in "$H" "$T/plain-git" BSTACK_STATE_DIR="$T/state-unread"
chmod 644 "$T/state-unread/config.yaml"
check "an unreadable config.yaml: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/state-home" && printf 'workspace: ~\n' > "$T/state-home/config.yaml"
H="$T/h5b-cfghome"; stop_in "$H" "$T/plain-git" BSTACK_STATE_DIR="$T/state-home"
check "workspace: ~ (a home directory) is refused: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
# P20 round 3: every scope input goes through one reader and one expander.
roots "$T/wsnul" '~/client/checkouts\n/tmp/a\0b\n'
H="$T/h5b-nul"; stop_in "$H" "$T/plain-git" BROOMVA_WORKSPACE="$T/wsnul"
check "a NUL byte in the roots file: fail closed, the event still written" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/state-rel" && printf 'workspace: relws\n' > "$T/state-rel/config.yaml"
H="$T/h5b-cfgrel"; stop_in "$H" "$T/plain-git" BSTACK_STATE_DIR="$T/state-rel"
check "a relative workspace: in config.yaml: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
H="$T/h5b-stateuser"; stop_in "$H" "$T/plain-git" BSTACK_STATE_DIR='~nosuchuser/state'
check "BSTACK_STATE_DIR=~user is refused: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
H="$T/h5b-stateemptyhome"; stop_in "$H" "$T/plain-git" HOME= BSTACK_STATE_DIR='~/no-such-state'
check "an empty HOME does not read /no-such-state; no config there, nothing private" [ "$(scope_head "$H")" = "$OPEN" ]
H="$T/h5b-noprivate"
stop_in "$H" "$T/home/client/checkouts/w1" BROOMVA_WORKSPACE="$T/ws"
python3 -I -c 'import json,sys,glob
p = glob.glob(sys.argv[1] + "/cache/session-loops/*.json")[0]; c = json.load(open(p)); del c["sri"]["private"]; json.dump(c, open(p, "w"))' "$H"
hook "$H" "$(with "$FX/04-stop-one-cron.json" "cwd=\"$T/home/client/checkouts/w1\"" \
    'session_crons=[{"id":"n3","schedule":"* * * * *","recurring":true,"prompt":"third prompt"}]')" BROOMVA_WORKSPACE="$T/ws" >/dev/null
check "a cached entry without a boolean 'private' is recomputed, not read as public" sh -c "! grep -q 'third prompt' '$(stream "$H")'"
# A malformed cached answer is ignored, not fatal.
H="$T/h5b-badcache"; mkdir -p "$H/cache/session-loops"
printf '{"crons": {}, "sri": ["not", "a", "dict"]}' > "$H/cache/session-loops/53305082-37ff-47ed-b9aa-1b33ec806891.json"
stop_in "$H" "$T/home/client/checkouts/w1" BROOMVA_WORKSPACE="$T/ws"
check "a malformed cached sri entry: the event is still written, scope sri" [ "$(scope_head "$H")" = "$PRIV" ]

# ── 5c. BRO-4321: config and roots-line edges from the P20 round-4 review ─────
# config.yaml is read as `bstack-config get` reads it: the last workspace: line wins.
mkdir -p "$T/ws-noroots" "$T/state-two" && printf 'workspace: %s\nworkspace: ~/wsc\n' "$T/ws-noroots" > "$T/state-two/config.yaml"
H="$T/h5c-two"; stop_in "$H" "$T/home/client/checkouts/w1" BSTACK_STATE_DIR="$T/state-two"
check "two workspace: lines in config.yaml: the last one wins" [ "$(scope_head "$H")" = "$PRIV" ]
# A configured workspace that does not exist is a misconfiguration: fail closed, never fall back.
mkdir -p "$T/state-gone" && printf 'workspace: %s\n' "$T/no-such-ws" > "$T/state-gone/config.yaml"
mkdir -p "$T/home3/client/checkouts/w1" && roots "$T/home3/broomva" '~/client/checkouts\n'
H="$T/h5c-gone"; stop_in "$H" "$T/home3/client/checkouts/w1" HOME="$T/home3" BSTACK_STATE_DIR="$T/state-gone"
check "a configured workspace that is gone fails closed" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/home3/elsewhere"
H="$T/h5c-gone-open"; stop_in "$H" "$T/home3/elsewhere" HOME="$T/home3" BSTACK_STATE_DIR="$T/state-gone"
check "and ~/broomva is not consulted instead (an ordinary checkout is not public by fallback)" [ "$(scope_head "$H")" = "$PRIV" ]
# Roots lines: a comment after a root fails closed; a root that is the home directory is refused.
roots "$T/wsinline" '~/client/checkouts   # added for the client\n'
H="$T/h5c-inline"; stop_in "$H" "$T/home/client/checkouts/w1" BROOMVA_WORKSPACE="$T/wsinline"
check "a comment after a root (comment or path?) fails closed" [ "$(scope_head "$H")" = "$PRIV" ]
roots "$T/wshome" '~\n'
H="$T/h5c-homeroot"; stop_in "$H" "$T/plain-git" BROOMVA_WORKSPACE="$T/wshome"
check "a root that is the home directory: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
check "and that answer is not cached" sh -c "! grep -q '\"private\"' '$H/cache/session-loops/'*.json"
# The path reader refuses a symlinked roots file; that refusal fails closed.
mkdir -p "$T/wslink/.broomva" && printf '~/client/checkouts\n' > "$T/real-roots.txt" && ln -s "$T/real-roots.txt" "$T/wslink/.broomva/private-scope-roots.txt"
H="$T/h5c-link"; stop_in "$H" "$T/plain-git" BROOMVA_WORKSPACE="$T/wslink"
check "a symlinked roots file is refused by the path reader: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
# A cached answer whose 'private' is not a boolean (0) is recomputed, not read as public.
H="$T/h5c-zero"
stop_in "$H" "$T/home/client/checkouts/w1" BROOMVA_WORKSPACE="$T/ws"
python3 -I -c 'import json,sys,glob
p = glob.glob(sys.argv[1] + "/cache/session-loops/*.json")[0]; c = json.load(open(p)); c["sri"]["private"] = 0; json.dump(c, open(p, "w"))' "$H"
hook "$H" "$(with "$FX/04-stop-one-cron.json" "cwd=\"$T/home/client/checkouts/w1\"" \
    'session_crons=[{"id":"n4","schedule":"* * * * *","recurring":true,"prompt":"fourth prompt"}]')" BROOMVA_WORKSPACE="$T/ws" >/dev/null
check "a cached 'private': 0 is recomputed, not read as public" sh -c "! grep -q 'fourth prompt' '$(stream "$H")'"

# ── 5d. BRO-4321 review of bstack#168: config values and roots lines, fail closed ──
# Quotes are dropped, as YAML reads them: an ordinary checkout stays public.
mkdir -p "$T/state-q" && printf 'workspace: "~/wsc"\n' > "$T/state-q/config.yaml"
H="$T/h5d-q-open"; stop_in "$H" "$T/ws/other" BSTACK_STATE_DIR="$T/state-q"
check "a quoted workspace: value is read without its quotes (public stays public)" [ "$(scope_head "$H")" = "$OPEN" ]
H="$T/h5d-q-priv"; stop_in "$H" "$T/home/client/checkouts/w1" BSTACK_STATE_DIR="$T/state-q"
check "and its roots apply" [ "$(scope_head "$H")" = "$PRIV" ]
# A path with spaces, written by bstack-config set itself, is read whole.
mkdir -p "$T/my ws" && roots "$T/my ws" '~/client/checkouts\n' && mkdir -p "$T/state-sp"
BSTACK_STATE_DIR="$T/state-sp" "$REPO/bin/bstack-config" set workspace "$T/my ws" >/dev/null 2>&1
H="$T/h5d-space"; stop_in "$H" "$T/home/client/checkouts/w1" BSTACK_STATE_DIR="$T/state-sp"
check "a workspace path with spaces (bstack-config set) is read whole" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/my ws/other"
H="$T/h5d-space-open"; stop_in "$H" "$T/my ws/other" BSTACK_STATE_DIR="$T/state-sp"
check "and a checkout outside its roots stays public (the whole path resolved)" [ "$(scope_head "$H")" = "$OPEN" ]
# An empty or comment-only value is unset: the ~/broomva default applies.
for v in '' '# comment'; do
    d="$T/state-unset-$(printf '%s' "$v" | tr -dc a-z)x"; mkdir -p "$d"
    printf 'workspace: %s\nworkspace: %s\n' "$T/no-such-ws" "$v" > "$d/config.yaml"
    H="$T/h5d-unset-$(basename "$d")"; stop_in "$H" "$T/home3/client/checkouts/w1" HOME="$T/home3" BSTACK_STATE_DIR="$d"
    check "workspace: '$v' after a value is unset: the ~/broomva default applies" [ "$(scope_head "$H")" = "$PRIV" ]
    mkdir -p "$T/home3/elsewhere"
    H="$T/h5d-unset-open-$(basename "$d")"; stop_in "$H" "$T/home3/elsewhere" HOME="$T/home3" BSTACK_STATE_DIR="$d"
    check "workspace: '$v': an ordinary checkout stays public" [ "$(scope_head "$H")" = "$OPEN" ]
done
# A malformed value fails closed.
mkdir -p "$T/state-uq" && printf 'workspace: "~/wsc\n' > "$T/state-uq/config.yaml"
H="$T/h5d-uq"; stop_in "$H" "$T/ws/other" BSTACK_STATE_DIR="$T/state-uq"
check "an unterminated quote in workspace: fails closed" [ "$(scope_head "$H")" = "$PRIV" ]
# Read as if quoted to the end, the value would name a real workspace without roots (public).
mkdir -p "$T/ws-open" "$T/state-uq2" && printf 'workspace: "%s/ws-openx\n' "$T" > "$T/state-uq2/config.yaml"
H="$T/h5d-uq2"; stop_in "$H" "$T/ws/other" BSTACK_STATE_DIR="$T/state-uq2"
check "an unterminated quote is never guessed at (minus one char)" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/state-uq3" && printf 'workspace: "%s/ws-open\n' "$T" > "$T/state-uq3/config.yaml"
H="$T/h5d-uq3"; stop_in "$H" "$T/ws/other" BSTACK_STATE_DIR="$T/state-uq3"
check "an unterminated quote is never read to the end of the line" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/state-after" && printf 'workspace: "%s/ws-open" extra\n' "$T" > "$T/state-after/config.yaml"
H="$T/h5d-after"; stop_in "$H" "$T/ws/other" BSTACK_STATE_DIR="$T/state-after"
check "text after the closing quote that is not a comment fails closed" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/state-qc" && printf 'workspace: "%s/ws-open"   # main\n' "$T" > "$T/state-qc/config.yaml"
H="$T/h5d-qc"; stop_in "$H" "$T/ws/other" BSTACK_STATE_DIR="$T/state-qc"
check "a comment after the closing quote is allowed (the quoted workspace applies)" [ "$(scope_head "$H")" = "$OPEN" ]
mkdir -p "$T/state-sq" && printf "workspace: '%s/ws-open'\n" "$T" > "$T/state-sq/config.yaml"
H="$T/h5d-sq"; stop_in "$H" "$T/ws/other" BSTACK_STATE_DIR="$T/state-sq"
check "single quotes are dropped too" [ "$(scope_head "$H")" = "$OPEN" ]
# ...and the quoted workspace's roots really apply (not merely "read as unset").
mkdir -p "$T/state-qc2" && printf 'workspace: "%s/home/wsc"   # main\n' "$T" > "$T/state-qc2/config.yaml"
H="$T/h5d-qc2"; stop_in "$H" "$T/home/client/checkouts/w1" BSTACK_STATE_DIR="$T/state-qc2"
check "a quoted workspace followed by a comment applies its roots" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/state-sq2" && printf "workspace: '%s/home/wsc'\n" "$T" > "$T/state-sq2/config.yaml"
H="$T/h5d-sq2"; stop_in "$H" "$T/home/client/checkouts/w1" BSTACK_STATE_DIR="$T/state-sq2"
check "a single-quoted workspace applies its roots" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/state-glued" && printf 'workspace: "%s/ws-open"#junk\n' "$T" > "$T/state-glued/config.yaml"
H="$T/h5d-glued"; stop_in "$H" "$T/ws/other" BSTACK_STATE_DIR="$T/state-glued"
check "a # glued to the closing quote is malformed: fail closed" [ "$(scope_head "$H")" = "$PRIV" ]
# A valid symlinked config.yaml (a dotfiles manager) is read like the file it points to.
mkdir -p "$T/dotfiles" "$T/state-link" && printf 'workspace: %s/home/wsc\n' "$T" > "$T/dotfiles/bstack.yaml" && ln -s "$T/dotfiles/bstack.yaml" "$T/state-link/config.yaml"
H="$T/h5d-link-open"; stop_in "$H" "$T/ws/other" BSTACK_STATE_DIR="$T/state-link"
check "a valid config.yaml symlink is read: an ordinary checkout stays public" [ "$(scope_head "$H")" = "$OPEN" ]
H="$T/h5d-link-priv"; stop_in "$H" "$T/home/client/checkouts/w1" BSTACK_STATE_DIR="$T/state-link"
check "and its workspace's roots apply" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/home/client/tabbed/w1" && roots "$T/wstab" '~/client/tabbed\t# note\n'
H="$T/h5d-tab"; stop_in "$H" "$T/ws/other" BROOMVA_WORKSPACE="$T/wstab"
check "a tab before # on a roots line fails closed too" [ "$(scope_head "$H")" = "$PRIV" ]
mkdir -p "$T/state-dangle" && ln -s "$T/no-such-target.yaml" "$T/state-dangle/config.yaml"
mkdir -p "$T/home4/elsewhere"
H="$T/h5d-dangle"; stop_in "$H" "$T/home4/elsewhere" HOME="$T/home4" BSTACK_STATE_DIR="$T/state-dangle"
check "a dangling config.yaml symlink fails closed (not read as absent)" [ "$(scope_head "$H")" = "$PRIV" ]
# A roots line with " #" in it is ambiguous (comment, or part of a path): fail closed, uncached.
mkdir -p "$T/home/client #1/checkouts/w1" && roots "$T/wshash" '~/client #1/checkouts\n'
H="$T/h5d-hash"; stop_in "$H" "$T/home/client #1/checkouts/w1" BROOMVA_WORKSPACE="$T/wshash"
check "a roots line containing ' #' fails closed" [ "$(scope_head "$H")" = "$PRIV" ]
check "and that answer is not cached" sh -c "! grep -q '\"private\"' '$H/cache/session-loops/'*.json"
# A workspace named by an env var that is gone fails closed too.
H="$T/h5d-envgone"; stop_in "$H" "$T/ws/other" BROOMVA_WORKSPACE="$T/no-such-env-ws"
check "BROOMVA_WORKSPACE naming a missing directory fails closed" [ "$(scope_head "$H")" = "$PRIV" ]

# ── 6. never blocks, never writes on a bad input ─────────────────────────────
H6="$T/h6"
check "malformed JSON exits 0" [ "$(hook "$H6" 'not json')" = 0 ]
check "a session id with a path in it is ignored" \
    [ "$(hook "$H6" "$(with "$FX/04-stop-one-cron.json" 'session_id="../../etc/x"')")$(lines "$H6")" = 00 ]
check "a malformed cron entry is skipped, not fatal" \
    [ "$(hook "$H6" "$(with "$FX/04-stop-one-cron.json" 'session_crons=[{"id":"../x"},7,null]')")" = 0 ]
mkdir -p "$T/h6file" && : > "$T/h6file/ledger" && : > "$T/h6file/cache"   # every write fails
check "an unwritable home exits 0" [ "$(hook "$T/h6file" "$FX/04-stop-one-cron.json")" = 0 ]
check "and says why on stderr" grep -q 'session-loops-hook:' "$T/h6file.stderr"
# BRO-4316: a machine without a Broomva home (a plain plugin install) gets nothing,
# on every event the hook is wired to, with BROOMVA_HOME unset or pointing nowhere.
mkdir -p "$T/bare" "$T/bare-cwd"
rcs=""
for f in 03-posttool-croncreate 04-stop-one-cron 05-prompt-cron-fire 07-posttool-crondelete 09-session-end; do
    rcs="$rcs$( (cd "$T/bare-cwd" && env -u BROOMVA_HOME HOME="$T/bare" python3 -I "$HOOK" < "$FX/$f.json" 2>/dev/null; echo $?) )"
    rcs="$rcs$( (cd "$T/bare-cwd" && env HOME="$T/bare" BROOMVA_HOME="$T/absent" python3 -I "$HOOK" < "$FX/$f.json" 2>/dev/null; echo $?) )"
done
check "no Broomva home: every event exits 0" [ "$rcs" = 0000000000 ]
check "and nothing is created in HOME, the cwd or the named home" \
    [ "$(ls -A "$T/bare")$(ls -A "$T/bare-cwd")$(test -e "$T/absent" && echo made)" = "" ]
mkdir -p "$T/relcwd/relhome/.broomva"
( cd "$T/relcwd" && env -u BROOMVA_HOME HOME=relhome python3 -I "$HOOK" < "$FX/04-stop-one-cron.json" 2>/dev/null )
check "a relative HOME is refused: nothing lands in the session's repository" [ "$(ls -A "$T/relcwd/relhome/.broomva")" = "" ]
mkdir -p "$T/nowriter/hooks" && cp "$HOOK" "$T/nowriter/hooks/"
check "a plugin root without the writer exits 0 and writes nothing" \
    [ "$( (cd "$T/neutral" && BROOMVA_HOME="$T/h6w" HOME="$T/home" python3 -I "$T/nowriter/hooks/session-loops-hook.py" < "$FX/04-stop-one-cron.json"; echo $?) )$(lines "$T/h6w")" = 00 ]

# ── 7. P20 round 1 (BRO-2932): the cases a reviewer found the suite could miss ─
# A one-shot (ScheduleWakeup's, every turn of a self-paced /loop) changes the
# snapshot but writes no created/deleted pair of its own; its fire still counts.
H7="$T/h7"
ONESHOT='session_crons=[{"id":"w1","schedule":"5 14 8 10 *","recurring":false,"prompt":"wake up"}]'
hook "$H7" "$(with "$FX/04-stop-one-cron.json" "$ONESHOT")" >/dev/null
hook "$H7" "$(with "$FX/05-prompt-cron-fire.json" 'prompt="wake up"')" >/dev/null
hook "$H7" "$FX/08-stop-no-crons.json" >/dev/null
check "a one-shot writes snapshot, its fire, snapshot: no created/deleted pair" \
    [ "$(types "$H7")" = "session.snapshot run.started session.snapshot" ]
# Two crons sharing a prompt: the fire names both as candidates.
H7b="$T/h7b"
hook "$H7b" "$(with "$FX/04-stop-one-cron.json" 'session_crons=[{"id":"a1","schedule":"* * * * *","recurring":true,"prompt":"same"},{"id":"b2","schedule":"*/2 * * * *","recurring":true,"prompt":"same"}]')" >/dev/null
hook "$H7b" "$(with "$FX/05-prompt-cron-fire.json" 'prompt="same"')" >/dev/null
check "two crons with one prompt: the run lists both as candidates" [ "$(field "$H7b" 4 data.candidates)" = '["a1", "b2"]' ]
# A PostToolUse in the first turn the hook sees creates the cache before any
# snapshot: a cron that predates the hook is still only a lower bound.
H7c="$T/h7c"
hook "$H7c" "$(with "$FX/07-posttool-crondelete.json" 'tool_input={"id":"old00001"}' 'tool_response={"id":"old00001"}')" >/dev/null
hook "$H7c" "$FX/04-stop-one-cron.json" >/dev/null
check "no snapshot recorded yet: a cron found is a lower bound even with a cache" \
    [ "$(field "$H7c" 2 type)$(field "$H7c" 2 data.created_at_lower_bound)" = '"loop.session.cron_created"true' ]
# A corrupt cache: the cron is re-recorded as a lower bound (the adapter takes
# the earliest cron_created per subject), and SessionEnd still records the end.
H7d="$T/h7d"
hook "$H7d" "$FX/03-posttool-croncreate.json" >/dev/null
hook "$H7d" "$FX/04-stop-one-cron.json" >/dev/null
printf 'not json' > "$H7d/cache/session-loops/53305082-37ff-47ed-b9aa-1b33ec806891.json"
hook "$H7d" "$FX/04-stop-one-cron.json" >/dev/null
check "a corrupt cache re-records the cron, marked a lower bound" \
    [ "$(field "$H7d" 3 data.via)$(field "$H7d" 3 data.created_at_lower_bound)" = '"snapshot"true' ]
printf 'not json' > "$H7d/cache/session-loops/53305082-37ff-47ed-b9aa-1b33ec806891.json"
hook "$H7d" "$FX/09-session-end.json" >/dev/null
check "SessionEnd over a corrupt cache records the end, crons unknown" \
    [ "$(field "$H7d" 5 type)$(field "$H7d" 5 data.crons)" = '"loop.session.ended"null' ]
check "verify ok" verify "$H7d"
# A relative BROOMVA_HOME (the writer refuses it) must not land a cache in the repo.
rc="$( (cd "$T/neutral" && env HOME="$T/home" BROOMVA_HOME=relhome python3 -I "$HOOK" < "$FX/04-stop-one-cron.json" 2>/dev/null; echo $?) )"
check "a relative BROOMVA_HOME writes nothing into the session's cwd" [ "$rc$(ls -A "$T/neutral")" = 0 ]
# git missing: SRI cannot be ruled out, so no prompt head, and the answer is not cached.
H7e="$T/h7e"
mkdir -p "$T/nogit" "$T/plain-cwd" "$H7e" && ln -sf "$(command -v python3)" "$T/nogit/python3"
( cd "$T/neutral" && env PATH="$T/nogit" HOME="$T/home" BROOMVA_HOME="$H7e" BROOMVA_WORKSPACE="$T/ws" \
    "$T/nogit/python3" -I "$HOOK" < <(with "$FX/04-stop-one-cron.json" "cwd=\"$T/plain-cwd\"") )
check "git unavailable: the cron is recorded as sri, without a head" \
    [ "$(field "$H7e" 1 data.scope)$(field "$H7e" 1 data.prompt_head)" = '"sri"null' ]
check "git unavailable: that answer is not cached" sh -c "! grep -q '\"sri\"' '$H7e/cache/session-loops/'*.json"
# A writer stuck holding the stream lock: the hook gives up on its own deadline,
# well inside hooks.json's 5 s timeout, and still exits 0.
H7f="$T/h7f"
mkdir -p "$H7f/locks"
python3 -I -c '
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
open(sys.argv[2], "w").close()
time.sleep(20)' "$H7f/locks/loops__session.lock" "$T/locked" &
HOLDER=$!
for _ in $(seq 1 50); do [ -f "$T/locked" ] && break; sleep 0.1; done
t0=$(python3 -I -c 'import time; print(time.time())')
rc="$(hook "$H7f" "$FX/04-stop-one-cron.json")"
took=$(python3 -I -c "import time; print(int(time.time() - $t0))")
kill "$HOLDER" 2>/dev/null; wait "$HOLDER" 2>/dev/null
check "a held stream lock: exit 0 within the 3 s deadline (took ${took}s)" [ "$rc$((took < 5))" = 01 ]
check "and says it gave up" grep -q 'gave up after 3 s' "$H7f.stderr"
# The deadline raises rather than exits, so main()'s finally still saves the cache:
# an event already appended before it fired is never appended again next turn.
check "the deadline still saves the cache (finally ran)" [ -f "$H7f/cache/session-loops/53305082-37ff-47ed-b9aa-1b33ec806891.json" ]

# ── 7. the wiring and the vendored writer ────────────────────────────────────
check "hooks.json runs it on Stop, UserPromptSubmit, SessionEnd and PostToolUse Cron*" python3 -I -c '
import json, sys
h = json.load(open(sys.argv[1]))["hooks"]
want = {"Stop": None, "UserPromptSubmit": None, "SessionEnd": None, "PostToolUse": "CronCreate|CronDelete"}
for event, matcher in want.items():
    hits = [b for b in h.get(event, []) for c in b["hooks"] if "session-loops-hook.py" in c["command"]]
    assert len(hits) == 1, (event, hits)
    assert hits[0].get("matcher") == matcher, (event, hits[0].get("matcher"))
    cmd = [c["command"] for c in hits[0]["hooks"] if "session-loops-hook.py" in c["command"]][0]
    assert cmd.startswith("python3 -I ") and cmd.endswith("|| true"), cmd
' "$REPO/hooks/hooks.json"
# scripts/broomva_home.py is a byte-identical copy of broomva/workspace's writer.
# Resync: copy it from the new source commit and update both pins together.
VENDORED_FROM="broomva/workspace@71d3e647e67169ce4c694042cec546715d5c3e13"
VENDORED_SHA256="7079519cdcb09a7eed23d40d2401b721aa5b99e89fe663666851606c0fb8c4c2"
got="$(python3 -I -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$WRITER")"
check "scripts/broomva_home.py is $VENDORED_FROM, unedited" [ "$got" = "$VENDORED_SHA256" ]

echo ""
echo "session-loops-hook: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
