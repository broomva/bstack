#!/bin/bash
# bstack/scripts/doctor.sh — Validate AGENTS.md / CLAUDE.md / .control/policy.yaml
# compliance with the bstack primitive contract.
#
# Runs at SessionStart (via hook) AND on demand (`bstack doctor`).
# Normally never blocks a session: gaps are actionable nudges. An enabled machine
# folder ratchet fails on new unregistered folders or a broken baseline, and an
# enabled working-tree entry ratchet on a new or changed scheduled job or hook
# that has not been acknowledged; --strict fails on any gap. A missing
# workspace retains its existing exit 3.
#
# What it checks:
#   1. CLAUDE.md primitives table has all P1-P20 rows + correct count
#      (read through its `@AGENTS.md` import when it has one)
#   2. AGENTS.md has an entry per primitive: a table row, or a section
#      (### P1: through ### P20:) as earlier templates wrote it
#   3. AGENTS.md has the binding reflexive trigger rules for primitives
#      that require them (P6, P9, P10, P11, P12, P13, P14, P15, P16, P17,
#      P18, P19, P20 — primitives where the agent's reasoning enforces
#      the policy, not a hook; P7 = Skill Freshness hook,
#      P8 = Janitor make-target, P9 = CI Watcher / Productive Wait)
#   4. .control/policy.yaml has required blocks (ci_watch, ci_heal, auto_merge)
#   5. .claude/settings.json hooks wire the expected primitive scripts:
#      - P1: scripts/conversation-bridge-hook.sh (Stop + Notification)
#      - P2: scripts/control-gate-hook.sh (PreToolUse — Bash/Write/Edit/MultiEdit)
#      - P7: scripts/skill-freshness-hook.sh (SessionStart)
#      - P17: ~/.agents/skills/role-x/scripts/role-x-intake-hook.sh (UserPromptSubmit)
#      - P17: ~/.agents/skills/role-x/scripts/role-x-coverage-hook.sh (SessionStart)
#   6. Each primitive's mechanism is reachable on disk:
#      - P1: scripts/conversation-bridge-hook.sh
#      - P2: scripts/control-gate-hook.sh + .control/policy.yaml
#      - P6: skills/bookkeeping/scripts/bookkeeping.py
#      - P7: scripts/skill-freshness-hook.sh
#      - P8: scripts/branch-janitor.sh
#      - P9: skills/p9/scripts/p9.py (Productive Wait — skill repo name matches primitive number)
#      - P12: skills/persist/scripts/persist.py
#      - P17: ~/.agents/skills/role-x/scripts/{role-x.py,role-x-{intake,coverage}-hook.sh}
#   7. (continued — each primitive's mechanism)
#   8. L3 trust gates (G-L3-1 + G-L3-2) pass via scripts/bstack-primitive-lint.py
#      and scripts/bstack-rule-of-three.py; broomva/autonomous skill installed
#      (the canonical operating mode on top of the substrate)
#   9. Naming convention propagation — Name (Pn) rule + Short-name index
#      present in CLAUDE.md + AGENTS.md (the LLM-loaded surfaces). Index has
#      one entry per primitive with the canonical short name.
#  10. Schema validation (v0.6.0+) — references/primitives.yaml validates
#      against schemas/primitives.v1.json; workspace .control/policy.yaml
#      validates against schemas/policy.v1.json. Skipped gracefully if
#      python3 + jsonschema + PyYAML are absent.
#  11. Gate enforcement type validation (v0.8.0+) — every blocking gate in
#      .control/policy.yaml must have a `pattern`, `enforcement.spec`, or
#      `measurement`. Advisory gates exempt. Catches gates declared
#      "blocking" with no mechanism behind them (Gap 4.2.1).
#      A CLAUDE.md that imports AGENTS.md is read expanded in §2 and §9
#      (references/primer-chain.md); a primitives table row counts as the
#      entry in §3, and its Trigger column as the rule in §4.
#
# Usage:
#   bash scripts/doctor.sh               # full report
#   bash scripts/doctor.sh --quiet       # only warnings
#   bash scripts/doctor.sh --strict      # exit 1 if any gap found (CI mode)
#   bstack doctor --baseline-roots [--force] # record machine folders once
#   bstack doctor --baseline-entries [--force] # acknowledge scheduled jobs and hooks
#
# Env:
#   BSTACK_DOCTOR_HOME    override the home used by the machine folder scan and
#                          the working-tree entry scan (its Library/LaunchAgents,
#                          .claude/settings.json and .codex/hooks.json)
#   BSTACK_DOCTOR_USER_SETTINGS
#                          §26 only — path to the PERSONAL settings.json read as
#                          hook registration surface 2. Defaults to
#                          ~/.claude/settings.json; overridden by tests so they
#                          never read (or risk writing) the operator's live file.
#   BSTACK_LOOP_STRICT=1   §23 only — treat a wired-but-idle control loop as a
#                          gap. To FAIL CI on it you must ALSO pass --strict
#                          (i.e. `BSTACK_LOOP_STRICT=1 doctor.sh --strict`);
#                          BSTACK_LOOP_STRICT alone records the gap but never
#                          changes the exit code.

set -uo pipefail

# ── arg parsing ─────────────────────────────────────────────────────────────
QUIET=0
STRICT=0
BASELINE_ROOTS=0
BASELINE_ENTRIES=0
BASELINE_FORCE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --quiet|-q) QUIET=1; shift ;;
        --strict)   STRICT=1; shift ;;
        --baseline-roots) BASELINE_ROOTS=1; shift ;;
        --baseline-entries) BASELINE_ENTRIES=1; shift ;;
        --force) BASELINE_FORCE=1; shift ;;
        --help|-h)
            grep -E '^#( |$)' "$0" | sed 's/^# \?//' | head -30
            exit 0 ;;
        *) shift ;;
    esac
done

if [ "$BASELINE_ROOTS" = "1" ]; then
    _baseline_script="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/doctor-machine-folders.py"
    if [ "$BASELINE_FORCE" = "1" ]; then
        exec python3 -I "$_baseline_script" --baseline-roots --force
    fi
    exec python3 -I "$_baseline_script" --baseline-roots
fi

if [ "$BASELINE_ENTRIES" = "1" ]; then
    _baseline_script="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/doctor-worktree-entries.py"
    if [ "$BASELINE_FORCE" = "1" ]; then
        exec python3 -I "$_baseline_script" --baseline-entries --force
    fi
    exec python3 -I "$_baseline_script" --baseline-entries
fi

# ── locate workspace ────────────────────────────────────────────────────────
# Resolve via the shared resolver (env → cwd-is-workspace → ~/.bstack config →
# cwd) — NEVER a hardcoded $HOME/broomva default. A bare `bstack doctor` from an
# unrelated dir used to silently audit the healthy self-hosting ~/broomva and
# report false-GREEN off-broomva (BRO-1715). If resolution lands on a non-workspace,
# FAIL LOUD (exit non-zero) rather than default — "nothing to audit" is a hard
# error, distinct from the soft gaps the run otherwise exits 0 on.
_DOCTOR_LIB="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/resolve-workspace.sh"
if [ -f "$_DOCTOR_LIB" ]; then
    # shellcheck source=scripts/lib/resolve-workspace.sh
    . "$_DOCTOR_LIB"
    WORKSPACE="$(resolve_workspace)"
else
    # Degraded install (no resolver lib) — still never default to ~/broomva.
    WORKSPACE="${BROOMVA_WORKSPACE:-$PWD}"
fi
if [ ! -d "$WORKSPACE/.git" ] && [ ! -d "$WORKSPACE/.control" ]; then
    echo "[bstack doctor] workspace not found at $WORKSPACE" >&2
    echo "                set BROOMVA_WORKSPACE, or run from inside a bstack workspace" >&2
    exit 3
fi

# ── locate bstack repo (needed by §14 + §15 L3 stability checks) ────────────
BSTACK_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# BRO-1929: plugin-preference helpers. When bstack@skills-dir is enabled it
# provides the loop-sensor, arc-continuation, autonomous-posture and l3 hooks
# globally, so the §23/§24 settings.json wiring checks below must count those as
# satisfied-by-plugin instead of gapping them as "not wired".
# shellcheck source=scripts/lib/plugin-preference.sh
. "$BSTACK_REPO/scripts/lib/plugin-preference.sh"
BSTACK_PLUGIN_ON=0
if bstack_plugin_enabled; then BSTACK_PLUGIN_ON=1; fi

# ── helpers ─────────────────────────────────────────────────────────────────
GAPS=0
PASSES=0

ok() {
    PASSES=$((PASSES + 1))
    [ "$QUIET" = "0" ] && echo "  [ok] $1"
}

gap() {
    GAPS=$((GAPS + 1))
    echo "  [gap] $1"
    [ -n "${2:-}" ] && echo "        → fix: $2"
}

section() {
    [ "$QUIET" = "0" ] && echo "" && echo "$1"
}

# Advisory only. Use bstack's own tools, never execute a workspace verify_cmd.
if [ "$QUIET" = 0 ] && command -v python3 >/dev/null 2>&1; then
    # The validator resolves the canonical and legacy locations itself.
    python3 -I "$BSTACK_REPO/scripts/feature_map_check.py" --root "$WORKSPACE" >/dev/null ||
        echo "  [info] feature map needs attention (bstack bootstrap scaffolds a missing map)"
    if (unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE GIT_OBJECT_DIRECTORY \
              GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_NAMESPACE
        git -C "$WORKSPACE" rev-parse --verify HEAD >/dev/null 2>&1); then
        python3 -I -B "$BSTACK_REPO/scripts/lint_suppression_comments.py" --worktree --repo "$WORKSPACE" ||
            echo "  [info] suppression-comment lint needs attention"
    fi
fi

# ── 1. Governance files exist ───────────────────────────────────────────────
section "1. Governance files"
# A governance file that exists but cannot be read gets one gap here, by name.
# Every later section asks `checkable` before it asserts anything about what a
# file holds, so an unreadable file is never reported as missing its content.
checkable() { [ -f "$1" ] && [ -r "$1" ]; }
for f in CLAUDE.md AGENTS.md .control/policy.yaml; do
    if checkable "$WORKSPACE/$f"; then
        ok "$f"
    elif [ -f "$WORKSPACE/$f" ]; then
        gap "$f exists but cannot be read" \
            "make it readable (chmod u+r), then run doctor again; nothing in it was checked"
    else
        gap "$f missing" "create or restore from upstream bstack template"
    fi
done

# ── 2. CLAUDE.md primitives table ───────────────────────────────────────────
section "2. CLAUDE.md primitives table"
CLAUDE="$WORKSPACE/CLAUDE.md"
# A CLAUDE.md that imports the primer with `@AGENTS.md` is the form Claude
# Code documents for a repo that keeps one text for every harness. Claude loads
# the import expanded, so the checks on what CLAUDE.md says read that expansion.
# Three outcomes are kept apart: it imports AGENTS.md (read the expansion), it
# does not (read it as written), or that cannot be told (say so, check nothing).
CLAUDE_IMPORTS_AGENTS=0
CLAUDE_UNCHECKED=""   # why what CLAUDE.md says cannot be checked, when it cannot
if checkable "$CLAUDE" && [ -f "$WORKSPACE/AGENTS.md" ] && ! checkable "$WORKSPACE/AGENTS.md"; then
    # Whether CLAUDE.md imports AGENTS.md cannot be read off a file that cannot be read.
    CLAUDE_UNCHECKED="AGENTS.md cannot be read, so what CLAUDE.md imports is unknown"
    echo "  [skip] $CLAUDE_UNCHECKED; the primitives table in CLAUDE.md was not checked"
elif checkable "$CLAUDE" && checkable "$WORKSPACE/AGENTS.md"; then
    CLAUDE_EXPANDED="$(mktemp)"
    CLAUDE_IMPORT_ERR="$(mktemp)"
    trap 'rm -f "$CLAUDE_EXPANDED" "$CLAUDE_IMPORT_ERR"' EXIT
    # primer_import.py is the one reader of imports: it expands them the way Claude
    # Code does (in prose, not in code spans or fences).
    if command -v python3 >/dev/null 2>&1 && [ -f "$BSTACK_REPO/scripts/primer_import.py" ]; then
        _import_rc=0
        python3 -I "$BSTACK_REPO/scripts/primer_import.py" "$CLAUDE" --require-import AGENTS.md \
            > "$CLAUDE_EXPANDED" 2> "$CLAUDE_IMPORT_ERR" || _import_rc=$?
        case "$_import_rc" in
            0) CLAUDE_IMPORTS_AGENTS=1 ;;
            3) ;;   # no import of AGENTS.md: CLAUDE.md is checked as written
            *) # The reader's own message is one line; of a traceback, the last line names the error.
               CLAUDE_UNCHECKED="$(tail -n 1 "$CLAUDE_IMPORT_ERR")"
               CLAUDE_UNCHECKED="${CLAUDE_UNCHECKED:-primer_import.py exited $_import_rc}"
               gap "CLAUDE.md could not be read with its imports ($CLAUDE_UNCHECKED)" \
                   "fix the path it names, or remove the @ before it if it is not an import, then run doctor again; the primitives table in CLAUDE.md was not checked" ;;
        esac
    elif grep -qE '(^|[[:space:]])@[^[:space:]]*AGENTS\.md' "$CLAUDE"; then
        CLAUDE_UNCHECKED="python3 is needed to tell whether CLAUDE.md imports AGENTS.md"
        echo "  [skip] $CLAUDE_UNCHECKED; the primitives table in CLAUDE.md was not checked"
    fi
    if [ "$CLAUDE_IMPORTS_AGENTS" = "1" ]; then
        CLAUDE="$CLAUDE_EXPANDED"
        [ "$QUIET" = "0" ] && echo "  [info] CLAUDE.md imports AGENTS.md; checking what Claude Code loads"
    fi
fi
if checkable "$CLAUDE" && [ -z "$CLAUDE_UNCHECKED" ]; then
    EXPECTED_COUNT=20
    # Through an import, the sentence may sit mid-line, as it does in an
    # AGENTS.md written by an earlier template.
    if grep -qE "^(Twenty|20) irreducible building blocks" "$CLAUDE" ||
       { [ "$CLAUDE_IMPORTS_AGENTS" = "1" ] && grep -qiE "(^|[^[:alnum:]])(twenty|20) irreducible building blocks" "$CLAUDE"; }; then
        ok "primitive count header reads Twenty/20"
    else
        ACTUAL=$(grep -oE "^(One|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten|Eleven|Twelve|Thirteen|Fourteen|Fifteen|Sixteen|Seventeen|Eighteen|Nineteen|Twenty|[0-9]+) irreducible" "$CLAUDE" | head -1)
        gap "primitive count header off (expected 'Twenty irreducible'; saw '$ACTUAL')" \
            "edit the 'Bstack Core Automation Primitives' header (in AGENTS.md when CLAUDE.md imports it)"
    fi

    for n in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
        if grep -qE "^\| P$n \|" "$CLAUDE"; then
            ok "P$n row present"
        elif [ "$CLAUDE_IMPORTS_AGENTS" = "1" ] && grep -qE "^### P$n(:| —)" "$CLAUDE"; then
            # The imported AGENTS.md carries a section per primitive (the form §3
            # also accepts); Claude Code loads that section, so the entry is there.
            ok "P$n section present through the import"
        else
            gap "P$n row missing in primitives table" \
                "add the row to the primitives table (in AGENTS.md when CLAUDE.md imports it)"
        fi
    done
fi

# ── 3. AGENTS.md primitive sections ─────────────────────────────────────────
section "3. AGENTS.md primitive sections"
AGENTS="$WORKSPACE/AGENTS.md"
declare -a P_NAMES=(
    "P1: Conversation Bridge"
    "P2: Control Gate"
    "P3: Linear Ticket"
    "P4: PR Pipeline"
    "P5: Parallel Agent"
    "P6: Knowledge Bookkeeping"
    "P7: Skill Freshness"
    "P8: Branch + Worktree Janitor"
    "P9: CI Watcher + Productive Wait"
    "P10: Worktree Hygiene"
    "P11: Empirical Feedback Loop"
    "P12: Persistent Loop Discipline"
    "P13: Dream Cycle Discipline"
    "P14: Dependency-Chain Reasoning"
    "P15: State-Snapshot Before Action"
    "P16: Crystallization Discipline"
    "P17: Lens-Routed Request Articulation"
    "P18: Format-Follows-Audience Discipline"
    "P19: Orchestration-Mechanism Selection"
    "P20: Cross-Model Adversarial Review Gate"
)
if checkable "$AGENTS"; then
    for entry in "${P_NAMES[@]}"; do
        prefix="${entry%%:*}"   # e.g. "P1"
        # Accept either:
        #   ### P1: Title                  (original bstack format)
        #   ### P1 — Label: Title          (extended format with categorical label)
        # Trailing word-boundary ensures P1 doesn't match P10/P11/P12.
        if grep -qE "^### $prefix(:| —)" "$AGENTS"; then
            ok "section $prefix present"
        elif grep -qE "^\| $prefix \|" "$AGENTS"; then
            # Map form: the primer carries one table row per primitive and the full
            # rule lives in a reference (`bstack primitive $prefix`).
            ok "row $prefix present (map form)"
        else
            gap "AGENTS.md missing '### $entry' section" \
                "add the primitive's table row (or its section, in a primer written by an earlier template); \`bstack primitive $prefix\` prints the rule"
        fi
    done
fi

# ── 4. AGENTS.md reflexive trigger rules ────────────────────────────────────
section "4. AGENTS.md reflexive trigger rules"
# Primitives whose discipline is enforced via agent reasoning rather than hooks.
# These MUST contain a Reflexive Trigger Rule subsection.
# Note: workspace canonical numbering — P7 = Skill Freshness (hook-enforced),
# P8 = Janitor (mechanism-only), P9 = Productive Wait (reasoning-enforced,
# skill name `broomva/p9` matches primitive number).
declare -a REFLEXIVE_PRIMS=(P6 P9 P10 P11 P12 P13 P14 P15 P16 P17 P18 P19 P20)
if checkable "$AGENTS"; then
    for prim in "${REFLEXIVE_PRIMS[@]}"; do
        # Look for "P{n} is a reflex" OR "Reflexive Trigger Rule" in proximity to the prim section.
        # Accept either '### P{n}: Title' or '### P{n} — Label: Title' header format.
        if awk -v p="$prim" '
            /^### / { in_sec = ($0 ~ "^### "p"(:| —)") }
            in_sec && /Reflexive Trigger Rule/ { found = 1 }
            in_sec && / is a reflex/ { found = 1 }
            END { exit (found ? 0 : 1) }
        ' "$AGENTS"; then
            ok "$prim has reflexive trigger rule"
        elif awk -F'|' -v p="$prim" '
            # Map form: a table whose header names a Trigger column, and a row for
            # this primitive with text in that column.
            function trim(s) { gsub(/^[ \t]+|[ \t\r]+$/, "", s); return s }
            !/^\|/ { col = 0 }    # the table ended; a later table is not this one
            /^\| *# *\|/ { col = 0; for (i = 2; i < NF; i++) if (trim($i) == "Trigger") col = i }
            col && trim($2) == p && trim($col) != "" { found = 1 }
            END { exit (found ? 0 : 1) }
        ' "$AGENTS"; then
            ok "$prim has a trigger in the primitives table (map form)"
        else
            gap "$prim section in AGENTS.md missing 'Reflexive Trigger Rule' subsection" \
                "add the binding-on-every-agent rule following P6/P9's pattern"
        fi
    done
fi

# ── 4b. AGENTS.md Development Philosophy section (advisory, backfillable) ────
# Templated since bstack 0.24.0. A workspace bootstrapped before then
# legitimately lacks it — this is NOT a contract violation (the P1-P20 contract
# is unchanged), so it is reported as an informational advisory only: never a
# GAP, never fails --strict (mirrors §12 Pillars / §13 dogfood convention).
# `bstack repair` backfills it from the template.
section "4b. AGENTS.md Development Philosophy (advisory)"
if checkable "$AGENTS"; then
    if grep -qE "^## Development Philosophy" "$AGENTS"; then
        ok "AGENTS.md has Development Philosophy section"
    else
        echo "  [info] AGENTS.md has no Development Philosophy section (templated since 0.24.0)"
        echo "         → backfill: bstack repair  (informational; not a gap, does not fail --strict)"
    fi
fi

# ── 4c. AGENTS.md P6 retrieval-discipline reflex (advisory, backfillable) ────
# The "/kg for discovery, never substrate grep" reflex was added to the §P6
# template with the BRO-1426 reflex. A workspace bootstrapped before then
# legitimately lacks it (scaffold never overwrites an existing AGENTS.md), so —
# like §4b — this is informational only: never a GAP, never fails --strict.
# `bstack repair` backfills it. Detection mirrors repair's two signals so the two
# agree on "present": the coined phrase "substrate grep" (catches the template +
# "never"/"not a" wording variants) OR the structural `**Retrieval discipline`
# lead (catches a reflex reworded to drop the phrase).
section "4c. AGENTS.md retrieval-discipline reflex (advisory)"
if checkable "$AGENTS"; then
    if grep -qF "substrate grep" "$AGENTS" || grep -qE "^\*\*Retrieval discipline" "$AGENTS"; then
        ok "AGENTS.md has P6 retrieval-discipline reflex (/kg for discovery)"
    else
        echo "  [info] AGENTS.md has no P6 retrieval-discipline reflex (/kg for discovery, never substrate grep)"
        echo "         → backfill: bstack repair  (informational; not a gap, does not fail --strict)"
    fi
fi

# ── 5. policy.yaml required blocks ──────────────────────────────────────────
section "5. .control/policy.yaml blocks"
POL="$WORKSPACE/.control/policy.yaml"
if checkable "$POL"; then
    for block in ci_watch ci_heal auto_merge; do
        if grep -qE "^${block}:" "$POL"; then
            ok "$block: block present"
        else
            gap "$block: block missing from policy.yaml" \
                "P9 fails closed without ci_watch/ci_heal; auto-merge actuator needs auto_merge:"
        fi
    done
fi

# ── 6. Claude Code hooks wired ──────────────────────────────────────────────
section "6. .claude/settings.json hook wiring"
SETTINGS="$WORKSPACE/.claude/settings.json"
# Use parallel arrays instead of associative (bash 3.2 compatible)
HOOK_FILES=(
    "conversation-bridge-hook.sh"
    "control-gate-hook.sh"
    "skill-freshness-hook.sh"
    "role-x-intake-hook.sh"
    "role-x-coverage-hook.sh"
)
HOOK_LABELS=(
    "P1 (Stop, Notification)"
    "P2 (PreToolUse)"
    "P7 (SessionStart)"
    "P17 (UserPromptSubmit)"
    "P17 (SessionStart)"
)
if [ -f "$SETTINGS" ]; then
    for launcher in "$WORKSPACE"/scripts/bstack-hooks/*; do
        [ -f "$launcher" ] || continue
        name=${launcher##*/}
        if grep -Fq "scripts/bstack-hooks/$name" "$SETTINGS" && ! bstack hook --supports "$name" </dev/null >/dev/null 2>&1; then
            gap "project hook launcher requires bstack on PATH with support for $name" "put $BSTACK_REPO/bin first on the harness PATH"
            break
        fi
    done
    for i in "${!HOOK_FILES[@]}"; do
        hk="${HOOK_FILES[$i]}"
        label="${HOOK_LABELS[$i]}"
        if grep -q "$hk" "$SETTINGS"; then
            if [[ "$hk" = role-x-* ]] && grep -Fq "scripts/bstack-hooks/$hk" "$SETTINGS" &&
                [ ! -r "$HOME/.agents/skills/role-x/scripts/$hk" ] && [ ! -r "$HOME/.claude/skills/role-x/scripts/$hk" ]; then
                [ "$QUIET" = "1" ] || echo "  [info] companion skill 'role-x' not installed yet (hook $hk) — 'npx skills@latest add broomva/skills --skill role-x -g'"
                continue
            fi
            ok "$hk wired ($label)"
        else
            gap "$hk not wired in .claude/settings.json ($label)" \
                "add the hook entry per AGENTS.md primitive spec — run 'bstack repair' or 'bstack bootstrap' to wire from assets/templates/settings.json.snippet"
        fi
    done
fi

# ── 7. Primitive mechanisms reachable on disk ───────────────────────────────
section "7. Primitive mechanisms (scripts/skills present)"
SCRIPT_PATHS=(
    "scripts/conversation-bridge-hook.sh"
    "scripts/control-gate-hook.sh"
    "skills/bookkeeping/scripts/bookkeeping.py"
    "scripts/skill-freshness-hook.sh"
    "scripts/branch-janitor.sh"
    "skills/p9/scripts/p9.py"
    "skills/persist/scripts/persist.py"
)
SCRIPT_LABELS=(P1 P2 P6 P7 P8 P9 P12)
for i in "${!SCRIPT_PATHS[@]}"; do
    path="${SCRIPT_PATHS[$i]}"
    label="${SCRIPT_LABELS[$i]}"
    _found=""
    if [ -e "$WORKSPACE/$path" ]; then
        _found="$path"
    elif [[ "$path" == skills/* ]]; then
        # Skill mechanisms (P6/P9/P12) install GLOBALLY — `npx skills@latest add -g` lands
        # them in ~/.claude/skills AND ~/.agents/skills, not the workspace tree. A
        # workspace-relative miss is NOT a real gap if the skill resolves globally
        # (BRO-1715 — this section used to false-RED every non-self-hosting install).
        # Mirrors the /kg global-dir check below.
        _rel="${path#skills/}"
        for _g in "$HOME/.claude/skills/$_rel" "$HOME/.agents/skills/$_rel"; do
            if [ -e "$_g" ]; then _found="$_g"; break; fi
        done
    fi
    if [ -n "$_found" ]; then
        ok "$label: $_found"
    else
        gap "$label mechanism missing: $path" \
            "install the corresponding skill: npx skills@latest add broomva/skills --skill <name> -g"
    fi
done

# P19 mechanism: bstack wave subcommand
# wave ships in the bstack install, not in the workspace (BRO-4249)
_WAVE_BIN="$BSTACK_REPO/bin/bstack-wave"
_WAVE_PY="$BSTACK_REPO/scripts/wave.py"
if [ -x "$_WAVE_BIN" ] && [ -f "$_WAVE_PY" ]; then
  ok "P19 mechanism: bin/bstack-wave + scripts/wave.py present"
else
  gap "P19 mechanism: bin/bstack-wave or scripts/wave.py missing" \
      "install/rebuild from bstack repo HEAD"
fi

# P6 catalog: CAPABILITY at Stop + docs/knowledge-index.md freshness
# (LLM-as-index architecture — substrate routes through the catalog; the
# catalog must regenerate at Stop time and stay <48h old)
#
# BRO-2021: this used to assert one IMPLEMENTATION —
# `scripts/knowledge-catalog-refresh-hook.sh present + executable` — and gapped
# any workspace that folded the same work into its conversation bridge. bstack
# retired that hook in 0.37.2: the shipped copy resolved bookkeeping.py
# WORKSPACE-relative while bookkeeping installs globally (see §7 above, BRO-1715
# bug 3), so it was a silent no-op by construction on every workspace that did
# not vendor bookkeeping in-tree. The step now lives in the bridge.
#
# So: assert the capability — SOME Stop hook whose script actually runs
# `bookkeeping … index`. Advisory (info), because the OUTCOME is what matters and
# the freshness check below already hard-gates it; a workspace may reach a fresh
# catalog through an indirection this static scan cannot see (a python bridge, a
# scheduled job), and gapping that would be exactly the false positive this
# section is being fixed for.
_CATALOG="$WORKSPACE/docs/knowledge-index.md"
_CAP_LIVENESS="$BSTACK_REPO/scripts/lib/hook-liveness.py"
_CATALOG_CAP=""
if [ -f "$_CAP_LIVENESS" ] && command -v python3 >/dev/null 2>&1; then
    _CAP_ARGS=(--home "$HOME" --capability "Stop|(?i)bookkeeping[^\n]*index")
    for _cs in "$WORKSPACE/.claude/settings.json" "$WORKSPACE/.claude/settings.local.json"; do
        [ -f "$_cs" ] && _CAP_ARGS+=(--surface "project|project|$_cs|")
    done
    _CATALOG_CAP=$(python3 "$_CAP_LIVENESS" "${_CAP_ARGS[@]}" 2>/dev/null \
        | awk -F'\t' '$1 == "CAP" { print $3; exit }')
fi
if [ -n "$_CATALOG_CAP" ]; then
    ok "P6 catalog capability: Stop hook regenerates the catalog ($_CATALOG_CAP)"
else
    [ "$QUIET" = "0" ] && echo "  [info] P6 catalog capability: no Stop hook statically resolves to a 'bookkeeping index' run — fold it into your conversation bridge (bstack ships that step since 0.37.2); the freshness check below is the gate"
fi
if [ -f "$_CATALOG" ]; then
    if [ "$(uname)" = "Darwin" ]; then
        _catalog_mtime=$(stat -f %m "$_CATALOG" 2>/dev/null || echo 0)
    else
        _catalog_mtime=$(stat -c %Y "$_CATALOG" 2>/dev/null || echo 0)
    fi
    _now=$(date +%s)
    _age_h=$(( (_now - _catalog_mtime) / 3600 ))
    # Threshold precedence: .control/policy.yaml catalog.stale_doctor_hours,
    # then hardcoded 48h fallback. Single source of truth for catalog
    # thresholds — see BRO-1223 I1 (was: three different "stale" values
    # across kg.py / doctor.sh / hook).
    #
    # Defensive: argv-passing avoids SyntaxError on single-quote-in-path
    # (P20 I1); regex validation handles empty/non-numeric stdout (P20 C3).
    _policy_file="$WORKSPACE/.control/policy.yaml"
    _stale_h=48
    if checkable "$_policy_file" && command -v python3 >/dev/null 2>&1; then
        _raw=$(python3 -c '
import sys
try:
    import yaml
    with open(sys.argv[1]) as f: d = yaml.safe_load(f) or {}
    print(int((d.get("catalog") or {}).get("stale_doctor_hours", 48)))
except Exception:
    print(48)
' "$_policy_file" 2>/dev/null)
        if [[ "$_raw" =~ ^[0-9]+$ ]]; then
            _stale_h="$_raw"
        fi
    fi
    if [ "$_age_h" -le "$_stale_h" ]; then
        ok "P6 catalog fresh: docs/knowledge-index.md (${_age_h}h old; threshold ${_stale_h}h)"
    else
        gap "P6 catalog stale: docs/knowledge-index.md (${_age_h}h old; threshold ${_stale_h}h)" \
            "run 'python3 skills/bookkeeping/scripts/bookkeeping.py index'"
    fi
else
    gap "P6 catalog missing: docs/knowledge-index.md" \
        "run 'python3 skills/bookkeeping/scripts/bookkeeping.py index'"
fi

# /kg load skill — vendored in the broomva/skills monorepo (knowledge/kg).
# Accepts either an `npx skills@latest add broomva/skills --skill kg` install (under
# ~/.claude/skills/kg/ or ~/.agents/skills/kg/) or a legacy workspace-local v1 install.
_kg_installed=0
for _kg_path in "$HOME/.claude/skills/kg" "$HOME/.agents/skills/kg"; do
    if [ -f "$_kg_path/SKILL.md" ] && [ -f "$_kg_path/scripts/kg.py" ]; then
        ok "/kg load skill installed at $_kg_path"
        _kg_installed=1
        break
    fi
done
if [ "$_kg_installed" = "0" ]; then
    gap "/kg load skill missing at ~/.claude/skills/kg/ or ~/.agents/skills/kg/" \
        "install via 'npx skills@latest add broomva/skills --skill kg' (managed roster entry) — see references/skills-roster.md"
fi

# ── L3 trust gates (G-L3-1 + G-L3-2) ───────────────────────────────────────
section "8. L3 trust gates"
L3_PRIMITIVE_LINT="$WORKSPACE/scripts/bstack-primitive-lint.py"
L3_RULE_OF_THREE="$WORKSPACE/scripts/bstack-rule-of-three.py"

if [ -e "$L3_PRIMITIVE_LINT" ]; then
    if python3 "$L3_PRIMITIVE_LINT" >/dev/null 2>&1; then
        ok "G-L3-1 structural completeness (all P-N have required sections + CLAUDE.md row + count match)"
    else
        gap "G-L3-1 structural completeness fails" \
            "run \`python3 $L3_PRIMITIVE_LINT\` to see specific gaps"
    fi
else
    gap "G-L3-1 script missing: scripts/bstack-primitive-lint.py" \
        "copy from broomva/workspace or re-run \`bstack bootstrap\`"
fi

if [ -e "$L3_RULE_OF_THREE" ]; then
    if python3 "$L3_RULE_OF_THREE" >/dev/null 2>&1; then
        ok "G-L3-2 rule-of-three audit (post-P16 primitives have ≥3 logged instances)"
    else
        gap "G-L3-2 rule-of-three audit fails" \
            "run \`python3 $L3_RULE_OF_THREE\` to see which primitive lacks evidence"
    fi
else
    gap "G-L3-2 script missing: scripts/bstack-rule-of-three.py" \
        "copy from broomva/workspace or re-run \`bstack bootstrap\`"
fi

# Canonical operating mode check
if [ -d "$HOME/.agents/skills/autonomous" ] || [ -d "$HOME/.claude/skills/autonomous" ] || [ -d "$WORKSPACE/skills/autonomous" ]; then
    ok "autonomous skill installed (canonical operating mode available)"
else
    gap "autonomous skill not installed" \
        "install the canonical operating mode: npx skills@latest add broomva/skills --skill autonomous"
fi

# ── 9. Naming convention propagation ────────────────────────────────────────
# The `Name (Pn)` rule must be present in the LLM-loaded surfaces (CLAUDE.md +
# AGENTS.md). The Short-name index must list each primitive with its short name.
section "9. Naming convention propagation (Name (Pn) rule)"
index_ids='^P([1-9]|1[0-9]|20)$'
index_entry='^(.+) \((P[0-9]+)\)$'
index_prefix='**Short-name index**: '
index_registry="$BSTACK_REPO/references/primitives.yaml"
index_names=()
if [ -r "$index_registry" ]; then
    # Read the registry's plain id and short_name fields with Bash builtins.
    registry_id=''
    while IFS= read -r line; do
        case "$line" in
            '  - id: '*) registry_id="${line#'  - id: '}" ;;
            '    short_name: '*)
                if [[ $registry_id =~ $index_ids ]]; then
                    index_names[${BASH_REMATCH[1]}]="${line#'    short_name: '}"
                fi ;;
        esac
    done < "$index_registry"
fi
for f in CLAUDE.md AGENTS.md; do
    fp="$WORKSPACE/$f"
    checkable "$fp" || continue
    if [ "$f" = "CLAUDE.md" ]; then
        # Through the import, CLAUDE.md's naming rule and index are AGENTS.md's:
        # they are checked once, below, against the file that holds them.
        if [ "$CLAUDE_IMPORTS_AGENTS" = "1" ]; then
            ok "CLAUDE.md takes the naming rule and Short-name index from AGENTS.md through its import"
            continue
        fi
        if [ -n "$CLAUDE_UNCHECKED" ]; then
            echo "  [skip] CLAUDE.md naming rule and index not checked ($CLAUDE_UNCHECKED)"
            continue
        fi
    fi

    # 9a. Naming rule present (the binding instruction in prose)
    if grep -qE "use the .*Name \(Pn\). form" "$fp" 2>/dev/null; then
        ok "$f restates the Name (Pn) naming rule"
    else
        gap "$f missing the Name (Pn) naming rule in prose" \
            "add §Naming convention paragraph (see bstack/SKILL.md naming-convention block)"
    fi

    # 9b. Check the fixed-format index line against the installed registry.
    if ! idx_line="$(grep -m1 -E '^\*\*Short-name index\*\*' "$fp")"; then
        gap "$f missing **Short-name index** line" \
            "add the canonical short-name index after the naming rule"
        continue
    fi
    if [[ $idx_line != "$index_prefix"* ]]; then
        gap "$f has a malformed Short-name index line" \
            "start the line with '$index_prefix' followed by Name (Pn) entries separated by ' · '"
        continue
    fi

    index_start_gaps=$GAPS
    entries="${idx_line#"$index_prefix"}"
    entries="${entries%.}"
    seen=()
    while IFS= read -r entry; do
        if [[ ! $entry =~ $index_entry ]]; then
            gap "$f Short-name index has malformed entry '$entry'" \
                "write each entry as Name (Pn) and separate entries with ' · '"
            continue
        fi
        name="${BASH_REMATCH[1]}"
        id="${BASH_REMATCH[2]}"
        if [[ ! $id =~ $index_ids ]]; then
            gap "$f Short-name index includes unexpected $id" \
                "remove $entry and list only P1–P20"
            continue
        fi
        n="${BASH_REMATCH[1]}"
        canonical="${index_names[n]:-}"
        if [ -z "$canonical" ]; then
            gap "Short-name index registry lacks a canonical name for $id" \
                "restore $id's short_name in $index_registry"
        else
            if [ "${seen[n]:-}" ]; then
                gap "$f Short-name index duplicates $id" "keep one $canonical ($id) entry"
            fi
            if [ "$name" != "$canonical" ]; then
                gap "$f Short-name index names $id '$name'" "use $canonical ($id)"
            fi
        fi
        seen[n]=1
    done <<< "${entries// · /$'\n'}"
    for n in {1..20}; do
        if [ -z "${seen[n]:-}" ]; then
            gap "$f Short-name index is missing P$n" \
                "add ${index_names[n]:-the canonical short name} (P$n)"
        fi
    done
    if [ "$GAPS" = "$index_start_gaps" ]; then
        ok "$f Short-name index has 20 entries"
    fi
done

# ── Section 10: schema validation (v0.6.0+) ────────────────────────────────
# Validates references/primitives.yaml against schemas/primitives.v1.json and
# workspace .control/policy.yaml against schemas/policy.v1.json (when both
# schemas are present in the bstack install).
#
# Requires python3 + the jsonschema package + PyYAML. Degrades gracefully:
# skipped if dependencies absent (informational message, never a gap).
echo ""
echo "=== Section 10: schema validation ==="
DOCTOR_DIR="$(cd "$(dirname "$0")" && pwd)"
BSTACK_INSTALL_DIR="$(cd "$DOCTOR_DIR/.." && pwd)"
SCHEMAS_DIR="$BSTACK_INSTALL_DIR/schemas"
PRIMITIVES_YAML="$BSTACK_INSTALL_DIR/references/primitives.yaml"

if [ ! -d "$SCHEMAS_DIR" ]; then
    echo "  [skip] no schemas/ directory in this bstack install (pre-v0.6.0?)"
elif ! command -v python3 >/dev/null 2>&1; then
    echo "  [skip] python3 not available — cannot run schema validation"
elif ! python3 -c "import jsonschema, yaml" 2>/dev/null; then
    echo "  [skip] python3 packages jsonschema + PyYAML not installed in $(command -v python3)"
    echo "         pip install jsonschema PyYAML  (then re-run bstack doctor)"
else
    # Validate primitives.yaml against primitives.v1.json
    if [ -f "$PRIMITIVES_YAML" ] && [ -f "$SCHEMAS_DIR/primitives.v1.json" ]; then
        if python3 - "$PRIMITIVES_YAML" "$SCHEMAS_DIR/primitives.v1.json" <<'PYEOF' 2>/dev/null
import json, sys, yaml, jsonschema
data_path, schema_path = sys.argv[1], sys.argv[2]
schema = json.load(open(schema_path))
data = yaml.safe_load(open(data_path))
v = jsonschema.Draft7Validator(schema)
errors = list(v.iter_errors(data))
sys.exit(1 if errors else 0)
PYEOF
        then
            ok "references/primitives.yaml validates against primitives.v1.json"
        else
            gap "references/primitives.yaml fails primitives.v1.json validation" \
                "run \`python3 -c 'import json,yaml,jsonschema; s=json.load(open(\"schemas/primitives.v1.json\")); d=yaml.safe_load(open(\"references/primitives.yaml\")); [print(e.message) for e in jsonschema.Draft7Validator(s).iter_errors(d)]'\`"
        fi
    fi

    # Validate workspace .control/policy.yaml against policy.v1.json (if both exist).
    POLICY_FILE="$WORKSPACE/.control/policy.yaml"
    if checkable "$POLICY_FILE" && [ -f "$SCHEMAS_DIR/policy.v1.json" ]; then
        if python3 - "$POLICY_FILE" "$SCHEMAS_DIR" <<'PYEOF' 2>/dev/null
import json, sys, yaml, jsonschema
from pathlib import Path
policy_path = sys.argv[1]
schemas_dir = Path(sys.argv[2])
store = {}
for f in schemas_dir.glob('*.json'):
    s = json.load(open(f))
    sid = s.get('$id') or f.name
    store[sid] = s
    store[f.name] = s
policy_schema = json.load(open(schemas_dir / 'policy.v1.json'))
resolver = jsonschema.RefResolver(base_uri='', referrer=policy_schema, store=store)
v = jsonschema.Draft7Validator(policy_schema, resolver=resolver)
errors = list(v.iter_errors(yaml.safe_load(open(policy_path))))
sys.exit(1 if errors else 0)
PYEOF
        then
            ok ".control/policy.yaml validates against policy.v1.json"
        else
            gap ".control/policy.yaml fails policy.v1.json validation" \
                "see bstack schemas/policy.v1.json + workspace .control/policy.yaml; \`scripts/migrate.sh\` may be needed"
        fi
    fi
fi

# ── Section 11: gate enforcement type validation (v0.8.0+) ─────────────────
# Every blocking/governed gate must have a `pattern`, `enforcement.spec`,
# or `measurement`. Advisory / soft / warn severities exempt. Catches
# gates declared "blocking" with no mechanism behind them (Gap 4.2.1).
echo ""
echo "=== Section 11: gate enforcement type validation ==="
POLICY_FOR_GATES="$WORKSPACE/.control/policy.yaml"
if ! checkable "$POLICY_FOR_GATES"; then
    echo "  [skip] no readable policy.yaml at $POLICY_FOR_GATES"
elif ! command -v python3 >/dev/null 2>&1 || ! python3 -c "import yaml" 2>/dev/null; then
    echo "  [skip] python3 + PyYAML required for gate-enforcement lint ($(command -v python3 || echo 'no python3'))"
else
    gate_lint=$(python3 - "$POLICY_FOR_GATES" <<'PYEOF'
import sys, yaml
data = yaml.safe_load(open(sys.argv[1]))
gates = data.get("gates", {}) or {}
problems = []
ok_count = 0
for category, items in gates.items():
    if not isinstance(items, list):
        continue
    for g in items:
        if not isinstance(g, dict):
            continue
        gid = g.get("id", "?")
        severity = g.get("severity", "")
        if severity in ("advisory", "soft", "warn"):
            ok_count += 1
            continue
        has_pattern = bool(g.get("pattern"))
        has_enforcement = bool((g.get("enforcement") or {}).get("spec"))
        has_measurement = bool(g.get("measurement"))
        if has_pattern or has_enforcement or has_measurement:
            ok_count += 1
        else:
            problems.append(f"{gid} ({category}): no pattern, no enforcement.spec, no measurement")
if problems:
    print("GAP")
    for p in problems:
        print(p)
else:
    print(f"OK {ok_count}")
PYEOF
)
    if echo "$gate_lint" | head -1 | grep -q "^OK "; then
        n=$(echo "$gate_lint" | head -1 | awk '{print $2}')
        ok "all $n declared gates have enforcement type (pattern / runtime_check / measurement)"
    else
        echo "  [gap] blocking gates without enforcement mechanism:"
        echo "$gate_lint" | tail -n +2 | sed 's/^/         /'
        gap "Section 11 found gates declared blocking with no enforcement" \
            "add 'pattern' / 'enforcement.spec' / 'measurement' to each blocking gate (or downgrade severity to advisory)"
    fi
fi

# ── Section 12: Four Pillars of Self-Operation (informational) ──────────────
# Surface the four canonical agentic-systems pillars and which primitives
# deliver each. PARTIAL / GAP states are KNOWN limitations tracked in
# workspace CLAUDE.md §Four Pillars of Self-Operation; they are informational
# only and do NOT count against doctor's GAP total or fail --strict mode.
# The audit's job is to keep the lens visible during install / SessionStart,
# not to gate compliance.
section "12. Four Pillars of Self-Operation"
# Format: pillar_num|pillar_name|primitives|state
# State values: FULL | PARTIAL | GAP (candidate P21 territory)
FOUR_PILLARS=(
    "1|Recursive self-improvement|P1 P6 P13 P16|FULL"
    "2|Setting its own goals|P1 P5 P6 P9 P12 P16 P19|PARTIAL"
    "3|Acquiring its own resources|P2 P3|GAP"
    "4|Acting autonomously|P4 P5 P7 P8 P9 P10 P11 P12 P14 P15 P17 P18 P19 P20|FULL"
)
for entry in "${FOUR_PILLARS[@]}"; do
    pnum="${entry%%|*}"
    rest="${entry#*|}"
    pname="${rest%%|*}"
    rest="${rest#*|}"
    pprims="${rest%%|*}"
    pstate="${rest#*|}"

    case "$pstate" in
        FULL)
            ok "Pillar $pnum ($pname): $pprims — FULL"
            ;;
        PARTIAL)
            [ "$QUIET" = "0" ] && echo "  [info] Pillar $pnum ($pname): $pprims — PARTIAL (goal-formation implicit; see CLAUDE.md §Four Pillars of Self-Operation)"
            ;;
        GAP)
            [ "$QUIET" = "0" ] && echo "  [info] Pillar $pnum ($pname): $pprims — GAP (candidate P21; see CLAUDE.md §Four Pillars of Self-Operation for promotion gating)"
            ;;
    esac
done

# ── Section 13: P11 Empirical dogfood-readiness (informational) ─────────────
# Detect tech stack from repo signals, then verify a Dogfood Plan section
# exists in workspace AGENTS.md OR docs/dogfood-plan.md OR (acceptable but
# weakest) is just expected per-PR via PR body.
#
# Informational — never blocks (rule-of-three for promotion to blocking gate
# not yet hit). Surfaces stack detection + plan presence so the agent applying
# P11 has the right cookbook entry at hand. References: bstack/references/
# dogfood-patterns.md is the canonical per-stack cookbook.
section "13. P11 Empirical dogfood-readiness"

# Detect stack by repo signals (mirrors dogfood-patterns.md §Detection algorithm).
DETECTED_STACK="unknown"
DETECTION_REASON=""

# Is any code build manifest present? (checked individually — `ls a b c` returns
# non-zero if ANY one is missing, so it can't answer "are they all absent".)
CODE_MANIFEST=0
for _m in Cargo.toml package.json go.mod pyproject.toml setup.py pom.xml build.gradle Gemfile composer.json; do
    [ -f "$WORKSPACE/$_m" ] && CODE_MANIFEST=1 && break
done

if [ -f "$WORKSPACE/Cargo.toml" ] && [ -d "$WORKSPACE/src-tauri" ]; then
    DETECTED_STACK="tauri-sidecar"
    DETECTION_REASON="Cargo.toml + src-tauri/ present"
elif [ -d "$WORKSPACE/app/src-tauri" ] || ls "$WORKSPACE"/*/src-tauri 2>/dev/null | head -1 | grep -q . ; then
    DETECTED_STACK="tauri-sidecar"
    DETECTION_REASON="nested src-tauri/ present (multi-package repo)"
elif ls "$WORKSPACE"/next.config.* 2>/dev/null | head -1 | grep -q . ; then
    DETECTED_STACK="nextjs"
    DETECTION_REASON="next.config.* present"
elif [ -f "$WORKSPACE/app.json" ] && grep -q '"expo"' "$WORKSPACE/app.json" 2>/dev/null; then
    DETECTED_STACK="expo-rn"
    DETECTION_REASON="app.json with expo block"
elif [ -f "$WORKSPACE/Cargo.toml" ]; then
    DETECTED_STACK="rust-cli"
    DETECTION_REASON="Cargo.toml without src-tauri/"
elif ls "$WORKSPACE"/openapi.* 2>/dev/null | head -1 | grep -q . ; then
    DETECTED_STACK="rest-api"
    DETECTION_REASON="openapi.* spec present"
elif [ -f "$WORKSPACE/mcp.json" ] || [ -f "$WORKSPACE/mcp.yaml" ]; then
    DETECTED_STACK="mcp-server"
    DETECTION_REASON="mcp.{json,yaml} present"
elif [ -f "$WORKSPACE/package.json" ] && grep -qE '"(fastapi|hono|axum|express)"' "$WORKSPACE/package.json" 2>/dev/null; then
    DETECTED_STACK="rest-api"
    DETECTION_REASON="REST framework dep in package.json"
elif [ "$CODE_MANIFEST" = "0" ] && { [ -d "$WORKSPACE/entities" ] || [ -d "$WORKSPACE/.obsidian" ] || [ -d "$WORKSPACE/vault" ] \
        || [ "$(find "$WORKSPACE" -maxdepth 3 -name '*.md' -not -path '*/.git/*' -not -path '*/.control/*' 2>/dev/null | wc -l | tr -d ' ')" -ge 5 ]; }; then
    # Non-code repo: a knowledge vault / document repo (markdown-dominant, no code
    # build manifest). The dogfood predicate is content integrity, not a test suite.
    DETECTED_STACK="knowledge-vault"
    DETECTION_REASON="markdown/document repo (no code build manifest; Pattern H)"
fi

if [ "$DETECTED_STACK" = "unknown" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] stack: unknown (no detection signal matched; agent declares stack in Dogfood Plan)"
else
    ok "stack detected: $DETECTED_STACK ($DETECTION_REASON)"
fi

# Verify a Dogfood Plan anchor exists at one of three accepted locations.
DOGFOOD_PLAN_FOUND=0
DOGFOOD_LOCATION=""
if checkable "$AGENTS" && grep -qiE '^## Dogfood Plan' "$AGENTS"; then
    DOGFOOD_PLAN_FOUND=1
    DOGFOOD_LOCATION="AGENTS.md"
elif [ -f "$WORKSPACE/docs/dogfood-plan.md" ]; then
    DOGFOOD_PLAN_FOUND=1
    DOGFOOD_LOCATION="docs/dogfood-plan.md"
fi

if [ "$DOGFOOD_PLAN_FOUND" = "1" ]; then
    ok "Dogfood Plan section present at $DOGFOOD_LOCATION"
elif [ -f "$AGENTS" ] && ! checkable "$AGENTS"; then
    echo "  [skip] Dogfood Plan anchor not checked (AGENTS.md cannot be read)"
else
    [ "$QUIET" = "0" ] && echo "  [info] no Dogfood Plan anchor in AGENTS.md or docs/dogfood-plan.md"
    [ "$QUIET" = "0" ] && echo "         → for substantive feature PRs, include plan in PR body OR run \`bstack onboard\` to stub one"
    [ "$QUIET" = "0" ] && echo "         → reference: bstack/references/dogfood-patterns.md for the per-stack cookbook (informational; not blocking until rule-of-three)"
fi

# ── Section 14: RCS stability budget (compute lambda) ───────────────────────
# Recompute lambda_i from the workspace's .control/rcs-parameters.toml (or
# fallback to research/rcs/data/parameters.toml or bstack's template). Report
# per-level lambda + drift vs cached values + composite omega. A level with
# lambda <= 0 is a HARD gap (counts against doctor's gap total). Drift > 1e-4
# is a soft warning unless --strict is set.
section "14. RCS stability budget"

COMPUTE_LAMBDA="$BSTACK_REPO/scripts/compute-lambda.sh"
if [ ! -x "$COMPUTE_LAMBDA" ] && [ -f "$COMPUTE_LAMBDA" ]; then
    chmod +x "$COMPUTE_LAMBDA" 2>/dev/null || true
fi

if [ ! -f "$COMPUTE_LAMBDA" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] scripts/compute-lambda.sh missing — RCS check skipped"
elif ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 missing — RCS lambda computation skipped"
else
    LAMBDA_OUT=$(BROOMVA_WORKSPACE="$WORKSPACE" bash "$COMPUTE_LAMBDA" --json 2>/dev/null)
    LAMBDA_EXIT=$?
    if [ "$LAMBDA_EXIT" = "2" ]; then
        [ "$QUIET" = "0" ] && echo "  [info] no parameters.toml in workspace — install with: bash $BSTACK_REPO/scripts/install-l3-stability.sh"
    elif [ "$LAMBDA_EXIT" = "0" ]; then
        # All stable — report compactly
        omega=$(echo "$LAMBDA_OUT" | python3 -c "import json,sys;print(json.load(sys.stdin)['composite_omega'])" 2>/dev/null)
        ok "RCS composite stability ω = ${omega:-?} (min λᵢ; all levels stable)"
        # Drift check (informational unless --strict)
        if [ "$STRICT" = "1" ]; then
            DRIFT_OUT=$(BROOMVA_WORKSPACE="$WORKSPACE" bash "$COMPUTE_LAMBDA" --json --strict 2>&1 >/dev/null)
            DRIFT_EXIT=$?
            if [ "$DRIFT_EXIT" = "3" ]; then
                gap "RCS lambda drift > 1e-4 (--strict)" \
                    "recompute and commit cached values: bash $COMPUTE_LAMBDA --human"
            fi
        fi
    else
        # Unstable — hard gap
        gap "RCS lambda <= 0 at some level (composite system unstable)" \
            "review .control/rcs-parameters.toml; run: bash $COMPUTE_LAMBDA --human"
    fi
fi

# ── Section 15: L3 stability gate-flow wiring ───────────────────────────────
# Verify the four-gate flow (G0 Claude Code, G1 git pre-commit, G2 GH Actions,
# G3 doctor §14 which we just ran) is wired into this workspace. Each missing
# gate is an INFORMATIONAL gap (not blocking) — the install command is
# surfaced as the fix.
section "15. L3 stability gate-flow wiring"

INSTALL_CMD="bash $BSTACK_REPO/scripts/install-l3-stability.sh"

# G0 — Claude Code PreToolUse hook in .claude/settings.json
SETTINGS_FILE="$WORKSPACE/.claude/settings.json"
if [ -f "$SETTINGS_FILE" ] && grep -q '"_bstack_primitive": *"L3-G0"' "$SETTINGS_FILE"; then
    ok "G0 Claude Code PreToolUse hook wired (.claude/settings.json)"
else
    [ "$QUIET" = "0" ] && echo "  [info] G0 Claude Code PreToolUse hook missing (.claude/settings.json)"
    [ "$QUIET" = "0" ] && echo "         → fix: $INSTALL_CMD"
fi

# G1 — git pre-commit hook
PRE_COMMIT_HOOK="$WORKSPACE/.githooks/pre-commit"
if [ -x "$PRE_COMMIT_HOOK" ] && grep -q "L3 rate gate" "$PRE_COMMIT_HOOK"; then
    if (cd "$WORKSPACE" && test "$(git rev-parse --git-path hooks/pre-commit)" -ef "$PRE_COMMIT_HOOK"); then
        ok "G1 git pre-commit hook wired (.githooks/pre-commit)"
    else
        [ "$QUIET" = "0" ] && echo "  [info] G1 hook installed; run bash scripts/setup-project.sh if available, or chain .githooks/pre-commit in your Git hook manager"
    fi
elif [ -f "$PRE_COMMIT_HOOK" ] && grep -q "L3 rate gate" "$PRE_COMMIT_HOOK"; then
    [ "$QUIET" = "0" ] && echo "  [info] G1 hook needs execute permission: chmod +x .githooks/pre-commit"
else
    [ "$QUIET" = "0" ] && echo "  [info] G1 git pre-commit hook missing (.githooks/pre-commit)"
    [ "$QUIET" = "0" ] && echo "         → fix: $INSTALL_CMD"
fi

# G2 — GitHub Actions workflow
GH_WORKFLOW="$WORKSPACE/.github/workflows/l3-stability.yml"
if [ -f "$GH_WORKFLOW" ]; then
    ok "G2 GitHub Actions workflow wired (.github/workflows/l3-stability.yml)"
else
    [ "$QUIET" = "0" ] && echo "  [info] G2 GitHub Actions workflow missing (.github/workflows/l3-stability.yml)"
    [ "$QUIET" = "0" ] && echo "         → fix: $INSTALL_CMD"
fi

# G3 — workspace parameters.toml (the data the other gates read)
PARAMS_FILE="$WORKSPACE/.control/rcs-parameters.toml"
PAPER_PARAMS="$WORKSPACE/research/rcs/data/parameters.toml"
if [ -f "$PARAMS_FILE" ]; then
    ok "RCS parameters config present (.control/rcs-parameters.toml)"
elif [ -f "$PAPER_PARAMS" ]; then
    ok "RCS parameters config present (research/rcs/data/parameters.toml — paper canonical)"
else
    [ "$QUIET" = "0" ] && echo "  [info] no .control/rcs-parameters.toml in workspace"
    [ "$QUIET" = "0" ] && echo "         → fix: $INSTALL_CMD"
fi

# ── Section 16: L0 plant audit (tool calls) ─────────────────────────────────
# SUPERSEDED (v0.31.0; sensor since v0.30.0): the L0 plant metrics now come from
# the transcript-derived leverage-sensor (§23), not the retired PostToolUse
# l0-tools.jsonl (which logged latency_ms — a field Claude Code never emits →
# 100% null). Surface m2/m3/m4 from .control/leverage-state.json. Informational.
section "16. L0 plant audit (tool calls)"

LEV_STATE="$WORKSPACE/.control/leverage-state.json"
INSTALL_RCS="bash $BSTACK_REPO/scripts/install-rcs-stability.sh"

if [ ! -f "$LEV_STATE" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] no leverage-state yet — L0 metrics appear after the Stop sensor runs (see §23)"
    [ "$QUIET" = "0" ] && echo "         → fix: $INSTALL_RCS"
elif ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 missing — L0 summary skipped"
else
    L0_SUMMARY=$(python3 - "$LEV_STATE" <<'PYEOF'
import sys, json
try:
    m = json.load(open(sys.argv[1])).get("metrics", {})
    print("tool_error_rate=%s read_before_edit_rate=%s permission_bypass/session=%s" % (
        m.get("m2_tool_error_rate"), m.get("m3_read_before_edit_rate"),
        m.get("m4_permission_bypass_per_session")))
except Exception:
    print("unreadable")
PYEOF
)
    ok "L0 (leverage-sensor §23): $L0_SUMMARY"
fi

# ── Section 17: L1 autonomic reflex health ──────────────────────────────────
# SUPERSEDED (v0.31.0; sensor since v0.30.0): the retired Stop hook inferred reflex
# compliance by grepping the agent's own prose (h correlated with U). The
# leverage-sensor's L1 signal — m1 continue_nudges_per_session — is transcript-
# structural instead. Informational.
section "17. L1 autonomic reflex health"

if [ ! -f "$LEV_STATE" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] no leverage-state yet — L1 signal appears after the Stop sensor runs (see §23)"
    [ "$QUIET" = "0" ] && echo "         → fix: $INSTALL_RCS"
elif ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 missing — L1 summary skipped"
else
    L1_SUMMARY=$(python3 - "$LEV_STATE" <<'PYEOF'
import sys, json
try:
    d = json.load(open(sys.argv[1]))
    m = d.get("metrics", {})
    print("continue_nudges/session=%s over %s sessions/%sd" % (
        m.get("m1_continue_nudges_per_session"),
        d.get("sessions_analyzed"), d.get("window_days")))
except Exception:
    print("unreadable")
PYEOF
)
    ok "L1 (leverage-sensor §23): $L1_SUMMARY"
fi

# ── Section 18: L2 EGRI promotion throttle ─────────────────────────────────
# Reads .control/audit/l2-promotions.jsonl. Counts promotions in last τ_a_2
# window (default 1h); reports vs budget. Hard gap if over budget.
section "18. L2 EGRI promotion throttle"

L2_LOG="$WORKSPACE/.control/audit/l2-promotions.jsonl"

if [ ! -f "$L2_LOG" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] no L2 audit log (bookkeeping not yet wired to l2-promotion-audit-hook)"
    [ "$QUIET" = "0" ] && echo "         → fix: $INSTALL_RCS (audit dir created) + bookkeeping.py promote step calls scripts/l2-promotion-audit-hook.sh"
elif ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 missing — L2 audit summary skipped"
else
    # Read tau_a_2 from parameters.toml
    PARAMS_FOR_TAU=""
    if [ -f "$WORKSPACE/.control/rcs-parameters.toml" ]; then
        PARAMS_FOR_TAU="$WORKSPACE/.control/rcs-parameters.toml"
    elif [ -f "$WORKSPACE/research/rcs/data/parameters.toml" ]; then
        PARAMS_FOR_TAU="$WORKSPACE/research/rcs/data/parameters.toml"
    fi
    L2_SUMMARY=$(python3 - "$L2_LOG" "$PARAMS_FOR_TAU" <<'PYEOF'
import sys, json, time
log = sys.argv[1]
params_path = sys.argv[2]

tau_a = 3600.0
budget = 5
if params_path:
    try:
        import tomllib
        with open(params_path, "rb") as f:
            data = tomllib.load(f)
        for lvl in data.get("levels", []):
            if lvl.get("id") == "L2":
                tau_a = float(lvl.get("tau_a", tau_a))
                break
    except Exception:
        pass

now_ms = int(time.time() * 1000)
cutoff_ms = now_ms - int(tau_a * 1000)
rows = []
try:
    with open(log) as f:
        for line in f:
            try:
                r = json.loads(line)
                if r.get("ts", 0) >= cutoff_ms:
                    rows.append(r)
                    if isinstance(r.get("budget"), (int, float)):
                        budget = int(r["budget"])
            except Exception:
                pass
except Exception:
    pass

count = len(rows)
status = "OK" if count <= budget else "OVER_BUDGET"
print(f"promotions={count}/{budget} window={int(tau_a)}s status={status}")
PYEOF
)
    if echo "$L2_SUMMARY" | grep -q "OVER_BUDGET"; then
        gap "L2 promotion throttle: $L2_SUMMARY" \
            "defer promotions until window resets; or raise budget in policy.yaml after rule-of-three"
    else
        ok "L2 audit: $L2_SUMMARY"
    fi
fi

# ── Section 19: Multi-layer composite health (the unifier) ─────────────────
# Calls compute-budget-status.sh; reports composite verdict + per-layer
# verdicts. Hard gap only if any layer is "unstable"; warn on "stable_warn".
section "19. Multi-layer composite health"

BUDGET_STATUS="$BSTACK_REPO/scripts/compute-budget-status.sh"
if [ ! -f "$BUDGET_STATUS" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] scripts/compute-budget-status.sh missing"
elif ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 missing — composite health skipped"
else
    STATUS_JSON=$(BROOMVA_WORKSPACE="$WORKSPACE" bash "$BUDGET_STATUS" --json 2>/dev/null)
    STATUS_EXIT=$?
    if [ -z "$STATUS_JSON" ]; then
        [ "$QUIET" = "0" ] && echo "  [info] compute-budget-status produced no output"
    else
        ALL_STABLE=$(echo "$STATUS_JSON" | python3 -c "import sys,json;d=json.load(sys.stdin);print(d.get('all_layers_stable'))" 2>/dev/null)
        VERDICTS=$(echo "$STATUS_JSON" | python3 -c "import sys,json;d=json.load(sys.stdin);print(' '.join(l['id']+'='+l['verdict'] for l in d.get('layers',[])))" 2>/dev/null)
        WARN_COUNT=$(echo "$STATUS_JSON" | python3 -c "import sys,json;d=json.load(sys.stdin);print(len(d.get('warnings',[])))" 2>/dev/null)
        if [ "$STATUS_EXIT" = "0" ] && [ "$ALL_STABLE" = "True" ]; then
            ok "composite health: $VERDICTS (all stable; ${WARN_COUNT:-0} warnings)"
        else
            gap "composite health: $VERDICTS (warnings=$WARN_COUNT, exit=$STATUS_EXIT)" \
                "review: bash $BUDGET_STATUS --human"
        fi
    fi
fi

# ── Section 20: Workspace federation registry (Phase 8, v0.18.0) ───────────
# Reports whether the host-level federation registry at
# ~/.broomva/global/registry.yaml exists, how many workspaces are registered,
# and (if any) flags entries whose last_seen_at is > 30 days old.
#
# Federation is OPT-IN — a missing registry is INFORMATIONAL, never a gap.
# The only hard gap is schema_version drift (registry file exists but the
# header says schema_version != 1) — that's a corrupt/mismatched registry
# the user installed by hand or with a future bstack version.
section "20. Workspace federation registry"

REGISTRY_DEFAULT="$HOME/.broomva/global/registry.yaml"
REGISTRY_PATH="${BSTACK_REGISTRY:-$REGISTRY_DEFAULT}"
WORKSPACE_BIN="$BSTACK_REPO/bin/bstack-workspace"

if [ ! -x "$WORKSPACE_BIN" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] bin/bstack-workspace not present (federation not installed)"
elif [ ! -f "$REGISTRY_PATH" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] no registry present (federation not in use)"
    [ "$QUIET" = "0" ] && echo "         → fix: bash $WORKSPACE_BIN register"
elif ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 missing — federation registry summary skipped"
else
    FED_SUMMARY=$(BSTACK_REGISTRY="$REGISTRY_PATH" BSTACK_DIR="$BSTACK_REPO" \
        bash "$WORKSPACE_BIN" list --json 2>/dev/null)
    FED_EXIT=$?
    # Exit 3 = schema mismatch / parse error (per bstack-workspace contract).
    if [ "$FED_EXIT" = "3" ]; then
        gap "workspace registry schema_version mismatch or parse error ($REGISTRY_PATH)" \
            "inspect: cat $REGISTRY_PATH; fix header to 'schema_version: 1' or re-create with 'bstack workspace register'"
    elif [ -z "$FED_SUMMARY" ]; then
        [ "$QUIET" = "0" ] && echo "  [info] registry present but list --json produced no output"
    else
        SCHEMA_OK=$(echo "$FED_SUMMARY" | python3 -c "import sys,json;d=json.load(sys.stdin);print('1' if d.get('count') is not None else '0')" 2>/dev/null)
        if [ "$SCHEMA_OK" != "1" ]; then
            gap "workspace registry malformed JSON output ($REGISTRY_PATH)" \
                "inspect: bash $WORKSPACE_BIN list --json"
        else
            FED_COUNT=$(echo "$FED_SUMMARY" | python3 -c "import sys,json;print(json.load(sys.stdin).get('count', 0))" 2>/dev/null)
            # SC2259-safe: pass payload via env var instead of pipe + heredoc.
            FED_STALE=$(BSTACK_FED_SUMMARY="$FED_SUMMARY" python3 - "$REGISTRY_PATH" <<'PYEOF' 2>/dev/null
import json, os, sys
from datetime import datetime, timedelta, timezone
data = json.loads(os.environ.get("BSTACK_FED_SUMMARY", "{}"))
cutoff = datetime.now(timezone.utc) - timedelta(days=30)
stale = []
for ws in data.get("workspaces", []):
    raw = ws.get("last_seen_at") or ws.get("registered_at")
    if not raw:
        continue
    try:
        # Accept 'Z' suffix as UTC.
        ts = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:
        continue
    if ts < cutoff:
        stale.append(ws.get("name", "?"))
print(",".join(stale))
PYEOF
)
            if [ -n "$FED_STALE" ]; then
                [ "$QUIET" = "0" ] && echo "  [info] federation: $FED_COUNT workspace(s); stale (>30d): $FED_STALE"
                [ "$QUIET" = "0" ] && echo "         → fix: refresh with 'bstack workspace register' from each stale workspace"
            fi
            ok "workspace registry present: $FED_COUNT workspace(s) at $REGISTRY_PATH"
        fi
    fi
fi

# ── Section 21: Closure-Contract arcs (v0.19.0+) ───────────────────────────
# Reads workspace .control/arcs.yaml (if present) and reports:
#   - Count of declared arcs
#   - Count of arcs with all 5 components present (id, plant_surfaces, sensor,
#     actuator, termination, tau_a)
#   - Last termination event timestamp per arc (informational only)
# Hard gap only if .control/arcs.yaml is present AND schema_version != 1.
# Missing arcs.yaml is informational (workspaces opt in by writing the file).
section "21. Closure-Contract arcs (.control/arcs.yaml)"

ARCS_FILE="$WORKSPACE/.control/arcs.yaml"
COMPUTE_ARC_STATUS="$BSTACK_REPO/scripts/compute-arc-status.sh"

if [ ! -f "$ARCS_FILE" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] no .control/arcs.yaml (workspace has not declared closure arcs)"
    [ "$QUIET" = "0" ] && echo "         → see bstack/assets/templates/arcs.yaml.template for the 5-tuple shape"
elif ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 missing — arcs validation skipped"
else
    ARC_SUMMARY=$(python3 - "$ARCS_FILE" <<'PYEOF' 2>/dev/null
import sys, json
from pathlib import Path

path = Path(sys.argv[1])
text = path.read_text()
try:
    import yaml
    data = yaml.safe_load(text) or {}
except ImportError:
    # Defer to the minimal parser inside compute-arc-status; here we only need
    # schema_version + arc count, which fit a simpler shape.
    data = {}
    lines = text.splitlines()
    arcs = []
    in_arcs = False
    current = None
    for line in lines:
        s = line.lstrip()
        if s.startswith("#") or not s:
            continue
        if line.startswith("schema_version:"):
            try:
                data["schema_version"] = int(line.split(":", 1)[1].strip())
            except Exception:
                pass
        elif line.startswith("arcs:"):
            in_arcs = True
        elif in_arcs and s.startswith("- "):
            if current:
                arcs.append(current)
            current = {"id": "?"}
            rest = s[2:]
            if rest.startswith("id:"):
                current["id"] = rest.split(":", 1)[1].strip()
        elif in_arcs and current and s.startswith("id:"):
            current["id"] = s.split(":", 1)[1].strip()
    if current:
        arcs.append(current)
    data["arcs"] = arcs

sv = data.get("schema_version")
arcs = data.get("arcs") or []

# Count arcs with all 5 components present.
def complete(a):
    if not isinstance(a, dict):
        return False
    have_id = bool(a.get("id"))
    have_ps = bool(a.get("plant_surfaces"))
    have_sensor = isinstance(a.get("sensor"), dict) and bool(a["sensor"].get("kind"))
    have_act = isinstance(a.get("actuator"), dict) and bool(a["actuator"].get("kind"))
    have_term = isinstance(a.get("termination"), dict) and bool(a["termination"].get("kind"))
    have_tau = isinstance(a.get("tau_a"), (int, float))
    return have_id and have_ps and have_sensor and have_act and have_term and have_tau

complete_count = sum(1 for a in arcs if complete(a))
print(json.dumps({"schema_version": sv, "arc_count": len(arcs), "complete_count": complete_count, "ids": [a.get("id") for a in arcs if isinstance(a, dict)]}))
PYEOF
)
    if [ -z "$ARC_SUMMARY" ]; then
        gap "arcs.yaml parse failed (workspace .control/arcs.yaml malformed?)" \
            "validate against schemas/arcs.v1.json"
    else
        SV=$(echo "$ARC_SUMMARY" | python3 -c "import sys,json;print(json.load(sys.stdin).get('schema_version'))" 2>/dev/null)
        AC=$(echo "$ARC_SUMMARY" | python3 -c "import sys,json;print(json.load(sys.stdin).get('arc_count'))" 2>/dev/null)
        CC=$(echo "$ARC_SUMMARY" | python3 -c "import sys,json;print(json.load(sys.stdin).get('complete_count'))" 2>/dev/null)
        if [ "$SV" != "1" ]; then
            gap "arcs.yaml schema_version = $SV (expected 1)" \
                "bump arcs.yaml schema_version to 1 or migrate to current shape"
        else
            ok "arcs.yaml: schema_version=1, arcs=$AC, complete=$CC"
            # Surface most-recent termination event per arc (informational).
            if [ -n "$AC" ] && [ "$AC" -gt 0 ]; then
                IDS=$(echo "$ARC_SUMMARY" | python3 -c "import sys,json;print(' '.join((d:=json.load(sys.stdin)).get('ids') or []))" 2>/dev/null)
                for aid in $IDS; do
                    LOG="$WORKSPACE/.control/audit/arc-$aid.jsonl"
                    if [ -f "$LOG" ]; then
                        LAST_TS=$(tail -1 "$LOG" 2>/dev/null | python3 -c "import sys,json;
try:
    print(json.loads(sys.stdin.read()).get('ts','-'))
except Exception:
    print('-')
" 2>/dev/null)
                        [ "$QUIET" = "0" ] && echo "         arc $aid: last termination ts=$LAST_TS"
                    else
                        [ "$QUIET" = "0" ] && echo "         arc $aid: no termination events yet (.control/audit/arc-$aid.jsonl absent)"
                    fi
                done
            fi
        fi
    fi
fi
# ── Section 22: Composite-ω drift trend (v0.19.0+) ─────────────────────────
# Reads .control/audit/composite-omega-history.jsonl (written by
# `compute-budget-status.sh --trend`). Reports last value, baseline, slope,
# verdict. Hard gap only when verdict == drift_down (composite ω is shrinking
# — the system is losing stability over time).
section "22. Composite-ω drift trend"

OMEGA_HISTORY="$WORKSPACE/.control/audit/composite-omega-history.jsonl"
BUDGET_TREND="$BSTACK_REPO/scripts/compute-budget-status.sh"

if [ ! -f "$OMEGA_HISTORY" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] no composite-omega-history.jsonl (run \`bash scripts/compute-budget-status.sh --trend\` periodically to populate)"
elif [ ! -f "$BUDGET_TREND" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] scripts/compute-budget-status.sh missing — trend skipped"
elif ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 missing — trend skipped"
else
    TREND_JSON=$(BROOMVA_WORKSPACE="$WORKSPACE" bash "$BUDGET_TREND" --json --trend 2>/dev/null)
    if [ -z "$TREND_JSON" ]; then
        [ "$QUIET" = "0" ] && echo "  [info] --trend produced no output"
    else
        TREND_VERDICT=$(echo "$TREND_JSON" | python3 -c "import sys,json;d=json.load(sys.stdin).get('trend',{});print(d.get('verdict','-'))" 2>/dev/null)
        TREND_LAST=$(echo "$TREND_JSON" | python3 -c "import sys,json;d=json.load(sys.stdin).get('trend',{});print(d.get('last','-'))" 2>/dev/null)
        TREND_BASELINE=$(echo "$TREND_JSON" | python3 -c "import sys,json;d=json.load(sys.stdin).get('trend',{});print(d.get('baseline','-'))" 2>/dev/null)
        TREND_SLOPE=$(echo "$TREND_JSON" | python3 -c "import sys,json;d=json.load(sys.stdin).get('trend',{});print(d.get('slope_per_second','-'))" 2>/dev/null)
        TREND_POINTS=$(echo "$TREND_JSON" | python3 -c "import sys,json;d=json.load(sys.stdin).get('trend',{});print(d.get('points','-'))" 2>/dev/null)
        if [ "$TREND_VERDICT" = "drift_down" ]; then
            gap "composite-ω drift_down: last=$TREND_LAST baseline=$TREND_BASELINE slope=$TREND_SLOPE (n=$TREND_POINTS)" \
                "review .control/rcs-parameters.toml; investigate which layer's λ is shrinking"
        else
            ok "composite-ω trend: last=$TREND_LAST baseline=$TREND_BASELINE slope=$TREND_SLOPE verdict=$TREND_VERDICT (n=$TREND_POINTS)"
        fi
    fi
fi

# ── Section 23: Control-loop closure verdict (the "is it wired + running?") ─
# The single verdict answering: is the RCS control loop wired, connected, and
# running on this workspace? Distinct from §19 (the budget/stability lens, which
# already hard-gates a wired-but-diverging loop). §23 composes three signals:
#   W (wired)   — .claude/settings.json OR settings.local.json carries the
#                 L0-audit + L1-audit hook markers AND .control/audit/ exists.
#   R (running) — an L0/L1 audit log exists, is non-empty, and was written in
#                 the last 7 days (multi-session cadence).
#   C (closing) — closure arcs are declared/resolvable AND composite-ω is
#                 computable (compute-budget-status.sh present).
# Three states: (a) substrate absent (!W) → info; (b) wired-but-idle (W && !R)
# → SOFT by default, hard gap only under BSTACK_LOOP_STRICT=1 (audit logs are
# empty until the first hook fires, so a hard default would redden every fresh
# bootstrap for purely temporal reasons); (c) W && R → ok.
section "23. Control-loop closure verdict"

# CONTENT-AWARE closure verdict. The prior §23 checked only that an audit log
# EXISTED and was recent — so a 100%-null / 100%-zero fake sensor passed as
# "wired + running + closing." This reads the sensor's OWN per-RCS-level verdict
# in .control/leverage-state.json (written by leverage-sensor.py) and FAILS on a
# dead sensor or a level with no live signal. The verifier is now causally
# independent of what it grades — it inspects row content, not file existence.
LOOP_STRICT="${BSTACK_LOOP_STRICT:-0}"
STATE_FILE="$WORKSPACE/.control/leverage-state.json"

# W — wired: settings carries the real sensor marker (loop-sensor @ Stop). Legacy
# L0-audit / L1-audit markers = the FAKE sensors → wired-but-fake (a migration gap).
W_OK=0; W_LEGACY=0
for _s in "$WORKSPACE/.claude/settings.json" "$WORKSPACE/.claude/settings.local.json"; do
    [ -f "$_s" ] || continue
    grep -q '"loop-sensor"' "$_s" 2>/dev/null && W_OK=1
    { grep -q '"L0-audit"' "$_s" 2>/dev/null || grep -q '"L1-audit"' "$_s" 2>/dev/null; } && W_LEGACY=1
done
# BRO-1929: the enabled bstack@skills-dir plugin provides the loop-sensor Stop
# hook globally — count it wired even when it's not in a workspace settings.json.
if [ "$W_OK" = "0" ] && [ "$BSTACK_PLUGIN_ON" = "1" ]; then
    W_OK=1
    [ "$QUIET" = "0" ] && echo "  [info] loop-sensor provided by the bstack@skills-dir plugin (not hand-wired)"
fi

if [ "$W_OK" = "0" ] && [ "$W_LEGACY" = "1" ]; then
    gap "control loop wired to the FAKE l0/l1 sensors (latency_ms 100% null; tool_call_count 100% zero)" \
        "migrate: bash $BSTACK_REPO/scripts/install-rcs-stability.sh  (wires the real leverage-sensor)"
elif [ "$W_OK" = "0" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] control loop NOT wired (no loop-sensor Stop hook)"
    [ "$QUIET" = "0" ] && echo "         → fix: bash $BSTACK_REPO/scripts/install-rcs-stability.sh  (or re-run \`bstack bootstrap\` without BSTACK_SKIP_RCS=1)"
elif [ ! -f "$STATE_FILE" ]; then
    # wired but idle — the sensor has not run yet (normal on a fresh workspace)
    if [ "$LOOP_STRICT" = "1" ]; then
        gap "control loop WIRED but IDLE (no .control/leverage-state.json yet)" \
            "exercise a session so the Stop sensor fires; or unset BSTACK_LOOP_STRICT"
    else
        [ "$QUIET" = "0" ] && echo "  [info] control loop WIRED but IDLE (sensor has not run yet; normal on a fresh bootstrap)"
        [ "$QUIET" = "0" ] && echo "         → CI lanes: run with BSTACK_LOOP_STRICT=1 to fail on idle"
    fi
else
    # W_OK + state present — read the sensor's OWN closure verdict (content-aware)
    _fresh=1; [ -z "$(find "$STATE_FILE" -mtime -7 2>/dev/null)" ] && _fresh=0
    _verdict=$(python3 -c "
import json
c=json.load(open('$STATE_FILE')).get('closure',{})
openlv=','.join(k for k,v in c.get('levels',{}).items() if not v.get('live')) or '-'
print('%d %d %d %s' % (int(bool(c.get('sensor_live'))), int(bool(c.get('levels_closed'))), int(bool(c.get('reference_authored'))), openlv))
" 2>/dev/null)
    read -r _sensor_live _levels_closed _ref_authored _open_lv <<EOF_V
$_verdict
EOF_V

    if [ -z "$_verdict" ]; then
        gap "control loop state unreadable ($STATE_FILE has no closure block)" \
            "re-run the sensor: python3 $BSTACK_REPO/scripts/leverage-sensor.py"
    elif [ "$_sensor_live" != "1" ]; then
        # THE un-blinding: a fake/dead sensor (all metrics null/zero) now FAILS
        gap "control loop sensor is DEAD — all metrics null/zero over 0 sessions (a fake sensor certifying itself as running)" \
            "verify leverage-sensor.py resolves the transcript path; this is exactly the failure §23 used to pass as 'closing'"
    elif [ "$_levels_closed" != "1" ]; then
        gap "control loop OPEN at RCS level(s): $_open_lv (no live metric there)" \
            "add/verify a metric at each level in .control/leverage-setpoints.yaml"
    elif [ "$_fresh" = "0" ] && [ "$LOOP_STRICT" = "1" ]; then
        gap "control loop closed but STALE (leverage-state.json > 7d old)" \
            "exercise a session so the Stop sensor refreshes"
    elif [ "$_ref_authored" = "1" ]; then
        ok "control loop: CLOSED across L0–L3 (sensor live, every level live, reference r0 authored)"
    else
        ok "control loop: closed across L0–L3 (sensor live, every level live)"
        [ "$QUIET" = "0" ] && echo "         ⚠ reference r0 is bstack-default (endogenous r=g(x)) — author + sign .control/leverage-setpoints.yaml (causal priority)"
    fi
fi

# ── 24. Loop-stall rejection hooks (BRO-1700) ──────────────────────────────
section "24. Loop-stall rejection hooks (P19)"
SETTINGS="$WORKSPACE/.claude/settings.json"
LOOPSTALL_HOOKS=(
    "autonomous-posture-hook.sh"
    "arc-continuation-hook.sh"
)
LOOPSTALL_LABELS=(
    "UserPromptSubmit — sticky posture + /autonomous self-bootstrap (disturbance #5)"
    "Stop — no-op-terminal → block, the m1 machine-checkable core (disturbances #3/#4)"
)
if [ -f "$SETTINGS" ]; then
    for i in "${!LOOPSTALL_HOOKS[@]}"; do
        hk="${LOOPSTALL_HOOKS[$i]}"
        label="${LOOPSTALL_LABELS[$i]}"
        if grep -q "$hk" "$SETTINGS"; then
            ok "$hk wired — $label"
        elif [ "$BSTACK_PLUGIN_ON" = "1" ]; then
            ok "$hk provided by the bstack@skills-dir plugin — $label"
        else
            gap "$hk not wired in .claude/settings.json — $label" \
                "run 'bstack repair' or 'bstack bootstrap' to wire from assets/templates/settings.json.snippet"
        fi
    done
else
    [ "$QUIET" = "0" ] && echo "         (no .claude/settings.json — skipping loop-stall wiring check)"
fi
# arc-file health — informational, never a gap
ARC_HOME="${BROOMVA_AUTONOMOUS_HOME:-$HOME/.config/broomva/autonomous}"
if [ -d "$ARC_HOME" ] && [ "$QUIET" = "0" ]; then
    _active=$(grep -l '"active": true' "$ARC_HOME"/*.arc 2>/dev/null | wc -l | tr -d ' ')
    echo "         arc state: ${_active:-0} active arc(s)"
fi

# ── Section 25: Wired hook command resolution (BRO-1715) ───────────────────
# §24 (and every wiring check) greps that a hook is WIRED by name — it never
# checks the command PATH resolves. That let 5 bstack hooks dangle at a
# ${BROOMVA_HOME}/.claude/skills/bstack/scripts/ dir no install step creates
# (bstack installs by git-clone, never as a global skill), silently dead while
# doctor stayed green. This resolves EVERY wired command: a bstack-shipped one
# that dangles is a HARD gap; a not-yet-installed companion skill
# (~/.{claude,agents}/skills/<name>, name != bstack) is a SOFT info, not a gap
# (fresh-aware, mirrors §23's soft-vs-hard nuance — a workspace can be audited
# before `npx skills@latest add` has run).
section "25. Wired hook command resolution"
_HOOK_SETTINGS=()
for _s in "$WORKSPACE/.claude/settings.json" "$WORKSPACE/.claude/settings.local.json"; do
    [ -f "$_s" ] && _HOOK_SETTINGS+=("$_s")
done
if [ ${#_HOOK_SETTINGS[@]} -eq 0 ]; then
    [ "$QUIET" = "0" ] && echo "  [info] no .claude/settings.json — skipping hook-resolution check"
elif ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 unavailable — skipping hook-resolution check"
else
    _HOOK_REPORT=$(python3 - "$HOME" "$WORKSPACE" "${_HOOK_SETTINGS[@]}" <<'PYEOF'
import json, os, shlex, sys
home = sys.argv[1]
roots = (os.path.join(home, ".claude", "skills") + os.sep,
         os.path.join(home, ".agents", "skills") + os.sep)

def script_path(cmd):
    # The absolute script a hook runs — skipping a leading interpreter
    # (python3/bash/node), flags (-x), and env-assignments (VAR=val). Without
    # this, 'python3 /a/b.py' would check isfile("python3") → false-dangle.
    #
    # Deliberately CONSERVATIVE: only a single absolute-path command is verified.
    # We bias to false-NEGATIVE over false-positive — a spurious HARD gap would
    # break 'doctor --strict' on a hook that actually resolves, which is worse
    # than silently not-verifying an exotic form. So: shlex-parse (handles
    # quotes/spaces), bail on shell composites we can't statically resolve
    # (&&/||/;/pipes, 'sh -c <code>'), and return only an absolute path.
    # NB: no literal backticks anywhere in this heredoc body — it lives inside
    # $( ... ) and bash 3.2's pre-parser dies on them even though the delimiter
    # is quoted (BRO-1718). The operator tuple uses chr(96) for the same reason.
    try:
        toks = shlex.split(cmd)
    except ValueError:
        return None   # unbalanced quotes etc — don't guess
    # BRO-2021: the composite bail used to compare tokens EXACTLY, but plain
    # shlex glues trailing punctuation to the preceding word — an inline
    # self-guarding conditional tokenizes as [..., "];", "then", "/p/x.sh;", ...]
    # so no token equals ";" and the bail never fired. It then returned the path
    # from inside the guard as a HARD gap: a false positive on a command whose
    # missing target is INTENDED. Now: any token CONTAINING a shell operator, or
    # naming a shell keyword, is a composite this resolver refuses to guess at.
    # §26 (hook liveness) resolves these forms properly, guard-aware.
    _ops = (";", "|", "&", ">", "<", chr(96))
    _kw = ("if", "then", "else", "elif", "fi", "for", "while", "do", "done", "case", "esac")
    if any(any(o in t for o in _ops) or t in _kw for t in toks):
        return None
    for i, t in enumerate(toks):
        if t.startswith("-"):
            continue
        if "=" in t and not t.startswith("/"):
            continue   # env assignment VAR=val
        if t in ("sh", "bash", "zsh", "dash") and i + 1 < len(toks) and toks[i + 1] == "-c":
            return None   # sh -c '<code>' — the next token is code, not a path
        for prefix in ("$CLAUDE_PROJECT_DIR/", "${CLAUDE_PROJECT_DIR}/"):
            if t.startswith(prefix):
                return os.path.join(sys.argv[2], t[len(prefix):])
        if t.startswith("/"):
            return t
        # otherwise a bare command/interpreter (python3, make, node) — keep scanning
    return None   # no absolute script path to verify

dangling, softmiss, seen = [], [], set()
for path_file in sys.argv[3:]:
    try:
        data = json.load(open(path_file))
    except Exception:
        continue
    for event, blocks in (data.get("hooks") or {}).items():
        for b in blocks or []:
            for h in b.get("hooks", []):
                cmd = h.get("command", "")
                p = script_path(cmd) if cmd else None
                if not p or p in seen:
                    continue
                seen.add(p)
                if os.path.isfile(p):
                    continue
                companion = None
                for r in roots:
                    if p.startswith(r):
                        name = p[len(r):].split(os.sep)[0]
                        if name != "bstack":   # bstack is NOT a companion skill — no hiding here
                            companion = name
                if companion:
                    softmiss.append((companion, p))
                else:
                    dangling.append(p)
for c, p in softmiss:
    print("SOFT\t%s\t%s" % (c, p))
for p in dangling:
    print("HARD\t-\t%s" % p)   # "-" name placeholder: an empty field collapses under IFS=$'\t'
PYEOF
)
    if [ -z "$_HOOK_REPORT" ]; then
        ok "every wired hook command resolves to an existing file"
    else
        while IFS=$'\t' read -r _kind _name _p; do
            [ -z "${_kind:-}" ] && continue
            if [ "$_kind" = "HARD" ]; then
                gap "wired hook command dangles: $_p" \
                    "re-run 'bstack repair' to restore managed hook paths; if custom, fix its path in .claude/settings.json"
            else
                [ "$QUIET" = "0" ] && echo "  [info] companion skill '$_name' not installed yet (hook $_p) — 'npx skills@latest add broomva/skills --skill $_name -g'"
            fi
        done <<< "$_HOOK_REPORT"
    fi
fi

# ── Section 26: Hook liveness across all three surfaces (BRO-2021) ─────────
# §25 answers a narrower question than the harness poses: it resolves the FIRST
# absolute-path token of hooks wired in the WORKSPACE settings.json. Claude Code
# loads hooks from THREE registration surfaces —
#   1. project  <workspace>/.claude/settings.json (+ .local)
#   2. user     ~/.claude/settings.json
#   3. plugin   <plugin-root>/hooks/hooks.json  (${CLAUDE_PLUGIN_ROOT}-rooted —
#               how bstack ships its own six since 0.35.0)
# — and a single command is often a WRAPPER carrying two scripts
# (`bash GUARD.sh python3 SENSOR.py`), of which §25 verifies neither (the
# ${CLAUDE_PLUGIN_ROOT} form is not an absolute path until expanded).
#
# The failure class this closes: a Stop hook whose OWN path resolved fine, but
# whose internal bookkeeping.py reference had moved during a monorepo reorg. It
# burned ~136ms at every session end doing nothing, for 8 days, silently, with
# doctor green throughout.
#
# Resolution + the self-guarding-command carve-out live in the resolver header
# (scripts/lib/hook-liveness.py) — read that before changing severities.
# Severity mirrors §25: a missing script is a HARD gap (a dead hook is dead on
# every surface); a not-yet-installed companion skill is SOFT info; a
# self-guarding `if [ -f X ] ... then X` command is NOT a defect (its absence is
# the intended no-op); an unresolvable ${VAR} is counted, never guessed at.
# Inner-reference findings are advisory only — heuristic static resolution must
# never fail --strict.
section "26. Hook liveness (three registration surfaces)"
_LIVENESS_PY="$BSTACK_REPO/scripts/lib/hook-liveness.py"
if ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 unavailable — skipping hook-liveness check"
elif [ ! -f "$_LIVENESS_PY" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] scripts/lib/hook-liveness.py missing — skipping hook-liveness check"
else
    _LIVE_ARGS=(--home "$HOME" --inner-root "$WORKSPACE" --inner-root "$BSTACK_REPO")
    # Surface 1 — project. Both files: Claude Code merges them at runtime and a
    # shared repo legitimately keeps machine-local hooks in settings.local.json
    # (same reasoning as §23).
    _LIVE_ARGS+=(--surface "project|project .claude/settings.json|$WORKSPACE/.claude/settings.json|")
    _LIVE_ARGS+=(--surface "project|project .claude/settings.local.json|$WORKSPACE/.claude/settings.local.json|")
    # Surface 2 — user. BSTACK_DOCTOR_USER_SETTINGS overrides for tests, which
    # must never touch the operator's live personal settings.
    _LIVE_ARGS+=(--surface "user|user ~/.claude/settings.json|${BSTACK_DOCTOR_USER_SETTINGS:-$HOME/.claude/settings.json}|")
    # Surface 3 — plugin. The bstack repo under audit AND, if different, the
    # installed skills-dir plugin that Claude Code actually loads. Third-party
    # plugin roots are deliberately out of scope: bstack cannot repair them and a
    # gap it cannot fix is noise.
    _PLUGIN_ROOTS=("$BSTACK_REPO")
    _pm="$(bstack_plugin_manifest_path 2>/dev/null || true)"
    if [ -n "$_pm" ]; then
        _proot="$(cd "$(dirname "$_pm")/.." 2>/dev/null && pwd -P)"
        _canon_repo="$(cd "$BSTACK_REPO" 2>/dev/null && pwd -P)"
        if [ -n "$_proot" ] && [ "$_proot" != "$_canon_repo" ]; then
            _PLUGIN_ROOTS+=("$_proot")
        fi
    fi
    for _root in "${_PLUGIN_ROOTS[@]}"; do
        [ -f "$_root/hooks/hooks.json" ] || continue
        _disp="$_root"
        case "$_disp" in "$HOME"/*) _disp="~${_disp#"$HOME"}" ;; esac
        _LIVE_ARGS+=(--surface "plugin|plugin $_disp/hooks/hooks.json|$_root/hooks/hooks.json|$_root")
    done

    _LIVE_REPORT=$(python3 "$_LIVENESS_PY" "${_LIVE_ARGS[@]}" 2>/dev/null)
    if [ -z "$_LIVE_REPORT" ]; then
        [ "$QUIET" = "0" ] && echo "  [info] no hook registration surface found — nothing to resolve"
    else
        while IFS=$'\t' read -r _k _a _b _c _d _e; do
            case "${_k:-}" in
                STAT)
                    # _a label · _b entries · _c scripts · _d guarded · _e unresolved+dead
                    _sfx=""
                    [ "${_d:-0}" != "0" ] && _sfx="$_sfx, $_d self-guarded (intended no-op)"
                    _unres="${_e%%:*}"; _ndead="${_e##*:}"
                    [ "${_unres:-0}" != "0" ] && _sfx="$_sfx, $_unres unresolvable \${VAR}"
                    if [ "${_ndead:-0}" = "0" ]; then
                        ok "$_a — $_b hook entries, $_c script(s), all live$_sfx"
                    else
                        [ "$QUIET" = "0" ] && echo "  [info] $_a — $_b hook entries, $_c script(s)$_sfx"
                    fi
                    ;;
                NONE)
                    # Absence of a surface is normal — not every workspace or host
                    # carries all three.
                    [ "$QUIET" = "0" ] && echo "  [info] $_a — not registered on this host (normal)"
                    ;;
                DEAD)
                    gap "dead hook on $_a [$_c]: $_b ($_d)" \
                        "fix the path or drop the entry; for bstack-shipped hooks run 'bstack repair'"
                    ;;
                SOFT)
                    [ "$QUIET" = "0" ] && echo "  [info] companion skill '$_d' not installed yet (hook $_b on $_a) — 'npx skills@latest add broomva/skills --skill $_d -g'"
                    ;;
                INFO)
                    [ "$QUIET" = "0" ] && echo "  [info] $_a [$_c]: $_b — $_d"
                    ;;
                INNER)
                    # The 8-day-silent class: hook resolves, its own dependency does not.
                    [ "$QUIET" = "0" ] && echo "  [info] live hook $_b references a dead path via \$$_c → $_d — the hook likely no-ops silently; repoint it or drop the hook"
                    ;;
            esac
        done <<< "$_LIVE_REPORT"
    fi
fi

# ── 27. Skill deployment drift (advisory) ───────────────────────────────────
# A merge to skills/main does not deploy a skill. An installed skill is a symlink
# into a checkout, and what runs is whatever branch that checkout is parked on —
# so a merged fix can sit inert with nothing reporting it (BRO-2368: 89 skills
# running 3 commits behind main, three merged lint/bookkeeping GATE fixes dead).
#
# Advisory only, like §4b/§4c/§12: drift is a deployment fact, not a contract
# violation, and a doctor that failed on it would block unrelated work. Read-only
# and offline — it reads the origin/main ref the last fetch left and never fetches.
section "27. Skill deployment drift (advisory)"
_DRIFT_PY="$BSTACK_REPO/scripts/lib/skill-drift.py"
if ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 unavailable — skipping skill-drift check"
elif [ ! -f "$_DRIFT_PY" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] scripts/lib/skill-drift.py missing — skipping skill-drift check"
elif [ "$QUIET" = "0" ]; then
    # Never allowed to fail the run: the check reports a fact about deployment,
    # and its own breakage must not read as a workspace gap.
    python3 "$_DRIFT_PY" --home "$HOME" 2>/dev/null \
        || echo "  [info] skill-drift check could not complete"
fi

# ── Section 28: Unreclaimed fleets (BRO-2473) ──────────────────────────────
# `bstack fleet down` deletes a fleet's state directory only when every peer was
# removed or was already gone — UNLESS `--force` was passed, which deletes the
# record regardless (scripts/fleet.py `deleted = (not remaining) or force`). So
# the contrapositive holds in one direction only, and that is the direction this
# section uses: a surviving fleet_* directory is a fleet that was never fully
# reclaimed. The converse does NOT hold — a forced teardown leaves nothing to
# find, so absence of a record is not proof of reclamation, and the clean line
# says so rather than claiming every fleet was reclaimed
# — one still in flight, or an orphan whose peers keep burning budget with
# nothing watching them.
#
# Why this earns a section: /arc §7 promises "every peer this session raised is
# stopped", and until now nothing observed it — zero fleet-aware hooks on any of
# the three registration surfaces, zero mentions of fleet in this file. The
# tests/fleet suite gates the TOOL's correctness, never the AGENT's cleanup, so
# "peers reclaimed" was prose. CLAUDE.md §Ritual vs Substance says a discipline
# with no machine-checkable behaviour is not a discipline.
#
# The root is resolved by IMPORTING fleet.state_root() rather than re-deriving
# `~/.cache/bstack/fleet` here: the ontology is flag > BSTACK_FLEET_STATE_DIR >
# config `fleet_state_dir` > default, and a second enumeration of it would drift
# from the tool the day someone sets the config key.
#
# Advisory only, deliberately: a fleet mid-flight is the expected state during
# an arc, not a defect. Age plus the remedy is the signal; a GAP here would fire
# on healthy work and teach the operator to skip the section. An unreadable
# fleet.json reports `unknown` rather than clean — a check that cannot tell must
# say so, which is the same rule `fleet status` follows for an unreadable agent
# listing.
section "28. Unreclaimed fleets (bstack fleet)"
if ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 unavailable — skipping fleet-state check"
elif [ ! -f "$BSTACK_REPO/scripts/fleet.py" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] scripts/fleet.py absent (bstack < 0.40.0) — no fleet mechanism to check"
else
    # The trust boundary, stated: everything INSIDE the python process is total
    # (see the header there), and the process ITSELF is guarded here. The
    # command -v test above proves presence, not that it runs — a pyenv shim for an
    # uninstalled version is +x and exits 127, and a broken PYTHONHOME aborts
    # before the first line executes. Either way the substitution used to yield
    # nothing, and nothing is the empty body that reads as clean. So: stderr is
    # redirected (every other python block in this file already does that), the
    # exit status is captured, and an empty or failed run is turned into an
    # honest row rather than silence.
    _FLEET_REPORT="$(python3 - "$BSTACK_REPO/scripts" 2>/dev/null <<'PY'
import json, os, stat, sys, time
from pathlib import Path

# TOTALITY BY STRUCTURE, not by enumeration. Four review rounds each found one
# more input that emptied this report — a wrong-shape record, an untraversable
# parent, an undecodable byte, a NUL in a config path — and each was closed by
# adding one more guard at one more print site. That trades a round per hazard,
# so the shape is wrong, not the guards. Three properties now hold for ANY
# input, and each is provable by deleting one thing:
#   1. stdout cannot raise on an unencodable character (reconfigure below);
#   2. every record goes through emit(), which sanitises EVERY field, so no
#      value can shift a column or forge a row;
#   3. anything that still escapes lands in one outer handler that emits a
#      single honest UNKNOWN row. SystemExit is a BaseException, so the early
#      returns below are unaffected.
# An empty body is the signature that reads as clean. Inside this process it is
# unreachable; the process itself is guarded at the shell layer above, because a
# claim of totality is only as wide as the scope it names — and this one was
# asserted three times at a scope narrower than the failure surface before that
# was true.
try:
    sys.stdout.reconfigure(errors="backslashreplace")
except Exception:                         # noqa: BLE001 - older/odd streams
    pass

def clean(text):
    """Structural, not a blocklist. A record is tab-delimited and line-based, so
    a tab or newline shifts every column or forges a row; a NUL truncates; and
    an ESC is worse than either, because erase-line plus cursor-up can overwrite
    an orphan already printed above it — forging a row by erasing one. Listing
    the characters to reject means learning them one incident at a time, so
    invert it: keep what is printable, replace everything else. str.isprintable
    is False for control characters and for Unicode separators such as U+2028,
    and True for the ASCII space and for accented letters."""
    return "".join(c if c.isprintable() or c == " " else "?" for c in str(text))


def emit(kind, name="-", detail="", age=""):
    """The ONLY way this section prints. One choke point means a new field or a
    new branch cannot forget the sanitiser."""
    print(clean(kind) + "\t" + clean(name) + "\t" + clean(detail) + "\t" + clean(age))


def scan():
    # INSIDE the guard, deliberately. This prologue touches the environment, and
    # anything outside try: scan() that can raise reintroduces the empty-body
    # failure the whole section is built to prevent — os.getcwd() raises
    # FileNotFoundError when the invoking directory has been deleted, which is
    # routine here (make janitor removes worktrees while sessions are live).
    # The rule is structural: nothing outside the guard touches the filesystem
    # or the environment.
    #
    # Why the path is scrubbed at all: python3 - puts the CWD at sys.path[0],
    # and fleet.py's own "from scripts import peer" finds no scripts package
    # beside it — so without this, resolution falls through to the audited
    # workspace's cwd and doctor would EXECUTE a foreign scripts/peer.py.
    # bstack doctor is documented to run from an arbitrary directory, so that
    # cwd is not trusted input.
    try:
        cwd = os.getcwd()
    except Exception:                     # noqa: BLE001 - deleted cwd
        cwd = None
    sys.path[:] = [q for q in sys.path if q not in ("", ".", cwd)]
    sys.path.insert(0, sys.argv[1])

    try:
        from fleet import state_root      # one source of truth for the ontology
    except Exception as exc:              # noqa: BLE001 - report, never guess
        emit("UNKNOWN", "-", "cannot import fleet.state_root (" + type(exc).__name__ + ")")
        return

    try:
        root = state_root()
    except Exception as exc:              # noqa: BLE001
        emit("UNKNOWN", "-", "cannot resolve the fleet state root (" + type(exc).__name__ + ")")
        return

    # os.stat, not Path.is_dir(). is_dir() only became total in CPython 3.13: on
    # 3.12 and earlier it RE-RAISES PermissionError, and this sits upstream of
    # every per-entry guard, so a root whose PARENT is not traversable killed the
    # interpreter. On 3.13+ the same input silently returned False and reported
    # the root absent, a different wrong answer. os.stat raises on every version,
    # so one code path classifies the same way everywhere. The handler is
    # Exception, not OSError: a NUL in a config path raises ValueError here.
    try:
        st = os.stat(root)
    except (FileNotFoundError, NotADirectoryError):
        emit("NOROOT", root)
        return
    except Exception as exc:              # noqa: BLE001
        emit("UNKNOWN", root, "state root cannot be read (" + type(exc).__name__ + ")")
        return
    if not stat.S_ISDIR(st.st_mode):
        emit("UNKNOWN", root, "state root is not a directory")
        return

    # pathlib.glob SWALLOWS PermissionError: an unreadable root would yield zero
    # entries and render as the most confident clean line the section can print.
    # scandir surfaces it, so an unreadable root reports unknown instead.
    try:
        entries = sorted(os.scandir(root), key=lambda e: e.name)
    except Exception as exc:              # noqa: BLE001
        emit("UNKNOWN", root, "state root is not readable (" + type(exc).__name__ + ")")
        return

    found = False
    for e in entries:
        if not e.name.startswith("fleet_"):
            continue
        found = True
        # Per-entry isolation, on top of the outer guard: one malformed
        # directory must never suppress the fleets that sort after it.
        try:
            if not e.is_dir():
                emit("UNKNOWN", e.name, "a fleet_* entry that is not a directory")
                continue
            d = Path(e.path)
            f = d / "fleet.json"
            try:
                fst = os.stat(f)
            except OSError:
                emit("UNKNOWN", e.name, "no fleet.json in the directory")
                continue
            # A FIFO passes exists() and then BLOCKS at open() until a writer
            # appears — doctor would hang forever, and it runs from a
            # SessionStart hook with no timeout anywhere above it. Non-
            # termination is not an exception, so no handler can catch it;
            # the only defence is to refuse to open anything but a regular file.
            if not stat.S_ISREG(fst.st_mode):
                emit("UNKNOWN", e.name, "fleet.json is not a regular file")
                continue
            data = json.loads(f.read_text(encoding="utf-8"))
            # Valid JSON of the wrong SHAPE is the trap: a peers list of strings,
            # or a bare [], parses fine and then raises on .get(). Coerce.
            # fleet.py refuses a schema it does not know; reading v1 fields out of
            # it and printing a count would be guessing, and the remedy line
            # would name a command that errors. It can tell, so it says.
            # Compared against 1 directly, NOT via a tuple that also admits
            # None: an ABSENT key reads as None, and fleet.py rejects that too
            # (unknown schema_version=None), so the old form whitelisted the one
            # value it was written to catch, and every remedy it printed for
            # such a record errored. fleet.py always writes the key, so no
            # bstack-written record reaches this branch.
            # No backticks anywhere in this heredoc: bash 3.2 parses them inside
            # a $()-nested quoted heredoc and the file stops being valid.
            if isinstance(data, dict) and data.get("schema_version") != 1:
                emit("UNKNOWN", e.name,
                     "fleet.json schema_version=" + str(data.get("schema_version"))
                     + " is not one this check reads")
                continue
            peers = data.get("peers") if isinstance(data, dict) else None
            if not isinstance(peers, list) or not all(isinstance(q, dict) for q in peers):
                emit("UNKNOWN", e.name, "fleet.json is not a fleet record")
                continue
            open_peers = [q for q in peers if not q.get("removed")]
            try:
                age_h = "%.1f" % ((time.time() - d.stat().st_mtime) / 3600.0)
            except Exception:             # noqa: BLE001
                age_h = "?"
            emit("FLEET", e.name,
                 str(len(open_peers)) + "/" + str(len(peers)) + " peer(s) unreclaimed",
                 age_h)
        except Exception as exc:          # noqa: BLE001 - report, never die
            emit("UNKNOWN", e.name, "unreadable fleet record (" + type(exc).__name__ + ")")

    if not found:
        emit("CLEAN", root)


try:
    scan()
except Exception as exc:                  # noqa: BLE001 - the last line of defence
    emit("UNKNOWN", "-", "the fleet scan failed (" + type(exc).__name__ + ")")
PY
)"
    _FLEET_RC=$?
    # Two DISTINCT process-level failures, deliberately not folded into one
    # `||`: a single fixture that exits non-zero AND prints nothing satisfies
    # both halves, so either could be deleted with the suite still green. Split,
    # each branch owns a message no other input produces, and each is pinned by
    # its own case. The empty-stdout branch is the load-bearing one — a silent
    # python3 exiting 0 is exactly the header-with-no-body signature.
    if [ "$_FLEET_RC" != "0" ]; then
        _FLEET_REPORT="$(printf 'UNKNOWN\t-\tthe fleet probe did not run (python3 exited %s)\t' "$_FLEET_RC")"
    elif [ -z "$_FLEET_REPORT" ]; then
        _FLEET_REPORT="$(printf 'UNKNOWN\t-\tthe fleet probe printed nothing (python3 exited 0)\t')"
    fi
    while IFS=$'\t' read -r _k _name _detail _age; do
        [ -z "$_k" ] && continue
        case "$_k" in
            NOROOT)
                [ "$QUIET" = "0" ] && echo "  [info] no fleet state root at $_name — nothing to check here (a --state-dir flag doctor cannot see would live elsewhere)"
                ;;
            CLEAN)
                [ "$QUIET" = "0" ] && echo "  [info] no fleet record survives under $_name — nothing outstanding here (note: bstack fleet down --force deletes the record even with peers unreclaimed, and leaves nothing to find)"
                ;;
            UNKNOWN)
                [ "$QUIET" = "0" ] && echo "  [info] $_name — $_detail; state is unknown, not clean"
                ;;
            FLEET)
                [ "$QUIET" = "0" ] && echo "  [info] $_name — $_detail, ${_age}h since last write; if it is not in flight: bstack fleet status --fleet $_name, then bstack fleet down --fleet $_name (the id is shown sanitised, so copy it from the state dir if it does not resolve; --force if a peer's id was never captured)"
                ;;
            *)
                # emit() is total on the python side, so this is unreachable
                # today. It exists because the read side enumerating four kinds
                # and dropping the rest is the same silence the section exists
                # to prevent, one layer down.
                [ "$QUIET" = "0" ] && echo "  [info] unrecognised fleet report row ($_k): $_name $_detail"
                ;;
        esac
    done <<< "$_FLEET_REPORT"
fi

# ── Section 29: Context ledger (shadow) ────────────────────────────────────
# leverage-sensor.py writes a `context_ledger` block into leverage-state.json: the
# bytes each injected source (hooks, CLAUDE.md / MEMORY.md, harness listings) put
# into context, whether the pointers they carried were followed, and the retrieval
# reflexes each session showed. It is SHADOW, so nothing here grades a value.
#
# What this section DOES fail on is a dead ledger. BRO-1696 was a sensor whose every
# value was null or zero passing as a quiet reading, so these are all gaps: a ledger
# that read sessions and billed no byte (`blind`); one that billed nothing from a
# record Claude Code says the model was shown (`partial`: one source dark while the
# others keep the total up); one that raised (`error`); one that says `live` with
# every headline value null; a dead subagent block; and a status this check does not
# know. No block at all means the sensor that wrote the state predates the ledger.
# That is info, like §27's deployment advisories: doctor cannot tell which install the
# Stop hook runs, so it cannot tell "written before this upgrade, the next unthrottled
# Stop run adds it" from "the Stop hook runs an older install". File times cannot
# settle it either (a tarball keeps commit-time mtimes; an upgrade re-stamps files), so
# the message names both causes and the check. A state older than 7 days is reported
# as stale, as §23 does.
section "29. Context ledger (shadow)"
_CL_STATE="$WORKSPACE/.control/leverage-state.json"
if [ ! -f "$_CL_STATE" ]; then
    [ "$QUIET" = "0" ] && echo "  [info] no leverage-state yet — the context ledger appears after the Stop sensor runs (see §23)"
elif ! command -v python3 >/dev/null 2>&1; then
    [ "$QUIET" = "0" ] && echo "  [info] python3 unavailable — skipping the context-ledger check"
else
    _CL_REPORT="$(python3 -I - "$_CL_STATE" 2>/dev/null <<'PY'
import json, sys

def emit(kind, detail=""):
    print(kind + "\t" + " ".join(str(detail).split())[:300])

try:
    with open(sys.argv[1]) as f:
        st = json.load(f)
    cl = st.get("context_ledger") if isinstance(st, dict) else None
    if not isinstance(st, dict):
        emit("UNREADABLE", "leverage-state.json is a " + type(st).__name__ + ", not an object")
    elif cl is None:
        emit("NOBLOCK", st.get("measured_at"))
    elif not isinstance(cl, dict):
        emit("UNREADABLE", "context_ledger is a " + type(cl).__name__)
    else:
        status = cl.get("status")
        reason = cl.get("status_reason") or ""
        head = cl.get("headline") if isinstance(cl.get("headline"), dict) else {}
        if status == "live":
            if not head or all(v is None for v in head.values()):
                emit("ALLNULL", "status live but every headline value is null: " + json.dumps(head))
            else:
                tot = cl.get("totals") or {}
                ps = (tot.get("per_session") or {}).get("median")
                pt = (tot.get("per_turn") or {}).get("median")
                kg = ((cl.get("follow_through") or {}).get("by_kind") or {}).get("kg") or {}
                sub = (cl.get("subagents") or {}).get("totals") or {}
                emit("LIVE", "%s sessions / %s turns; injected median %s B/session, %s B/turn "
                     "(~bytes/4 tokens), +%s B in subagents; KG pointer follow-through %s/%s "
                     "(%s without shell reads); measured %s" % (
                         cl.get("sessions"), cl.get("turns"), ps, pt, sub.get("bytes", 0),
                         kg.get("followed"), kg.get("injected"), kg.get("followed_tools_only"),
                         st.get("measured_at")))
        elif status in ("blind", "partial", "error", "no_data"):
            emit(status.upper(), reason)
        else:
            emit("UNKNOWN", "status " + repr(status) + " is not one this check reads")
        sub = cl.get("subagents") if isinstance(cl.get("subagents"), dict) else {}
        if sub.get("status") in ("blind", "partial"):
            emit("SUB" + sub["status"].upper(), sub.get("status_reason") or "")
        if status in ("live", "partial"):
            cov = (cl.get("drift_check_coverage") or {}).get("share")
            unknown = sorted((cl.get("unknown_visible") or {}).keys())
            emit("NOTE", "renamed or new attachment types are NOT detected (reported, not alarmed); "
                 "rendered-field drift-check coverage %s; unknown shown types: %s" % (
                     cov, ", ".join(unknown) or "none"))
except Exception as exc:  # noqa: BLE001 - report, never die
    emit("UNREADABLE", type(exc).__name__ + ": " + str(exc))
PY
)"
    _CL_RC=$?
    if [ "$_CL_RC" != "0" ] || [ -z "$_CL_REPORT" ]; then
        _CL_REPORT="$(printf 'UNREADABLE\tthe context-ledger probe did not run (python3 exited %s)' "$_CL_RC")"
    fi
    if [ -z "$(find "$_CL_STATE" -mtime -7 2>/dev/null)" ]; then
        [ "$QUIET" = "0" ] && echo "  [info] leverage-state.json is older than 7 days — the ledger below is stale (see §23)"
    fi
    while IFS=$'\t' read -r _cl_kind _cl_detail; do
        [ -z "$_cl_kind" ] && continue
        case "$_cl_kind" in
            LIVE)
                ok "context ledger (shadow, not graded): $_cl_detail" ;;
            NOTE)
                [ "$QUIET" = "0" ] && echo "  [info] context ledger: $_cl_detail" ;;
            NOBLOCK)
                [ "$QUIET" = "0" ] && echo "  [info] leverage-state.json (measured $_cl_detail) has no context_ledger block: a sensor older than the ledger (bstack < 0.42.0) wrote it"
                [ "$QUIET" = "0" ] && echo "         → if that was before this install was upgraded, the next Stop run past its 6h throttle adds it; if the Stop hook runs an older bstack install (a vendored copy), upgrade that one"
                ;;
            NO_DATA)
                [ "$QUIET" = "0" ] && echo "  [info] context ledger: no session read this window ($_cl_detail) — nothing to measure, not a defect"
                ;;
            PARTIAL)
                gap "context ledger is PARTIALLY BLIND — $_cl_detail" \
                    "a source the model was shown bills 0 bytes, or part of a record is unreadable; compare the named records against scripts/context_ledger.py" ;;
            BLIND)
                gap "context ledger is BLIND — $_cl_detail" \
                    "compare a recent transcript's attachment records against scripts/context_ledger.py (hook_success / instructions); a ledger that reads 0 injected bytes is the BRO-1696 dead sensor" ;;
            SUBBLIND|SUBPARTIAL)
                gap "context ledger's subagent block is ${_cl_kind#SUB} — $_cl_detail" \
                    "the subagent transcripts under <session>/subagents/ bill wrong; compare one against scripts/context_ledger.py" ;;
            ERROR)
                gap "context ledger FAILED — $_cl_detail" \
                    "run python3 -I $BSTACK_REPO/scripts/leverage-sensor.py --workspace $WORKSPACE --json and fix scripts/context_ledger.py" ;;
            ALLNULL)
                gap "context ledger is DEAD — $_cl_detail" \
                    "an all-null reading is a failure, not a quiet window (BRO-1696); re-run the sensor and inspect the block" ;;
            *)
                gap "context ledger state unreadable — $_cl_detail" \
                    "re-run the sensor: python3 -I $BSTACK_REPO/scripts/leverage-sensor.py --workspace $WORKSPACE" ;;
        esac
    done <<< "$_CL_REPORT"
fi

# ── Section 30: Path registry (BRO-3216) ───────────────────────────────────
# The registry (references/paths.toml) is embedded in its generated readers (Python,
# shell, and the Rust module Maestro vendors, BRO-3265). A
# reader the generator would not write today is stale: with Python 3.11+ the
# generator's own --check proves it (a hand edit that kept the hash line fails
# too); without it, only the embedded hash is compared. The rest are the layout
# rules of the unified-layout ADR, decision 1, that the readers cannot see:
# a git repo at $HOME, a name under both roots, ~/.control, and a repo-scope
# name at the top of ~/.broomva. A check that cannot run is a gap, never an ok.
section "30. Path registry (BRO-3216)"
_PR_PY="$BSTACK_REPO/scripts/broomva_paths.py"
_PR_SH="$BSTACK_REPO/scripts/lib/broomva-paths.sh"
_PR_RS="$BSTACK_REPO/scripts/lib/broomva_paths.rs"
_PR_TOML="$BSTACK_REPO/references/paths.toml"
_PR_GEN="$BSTACK_REPO/scripts/gen_paths.py"
if [ ! -f "$_PR_TOML" ] || [ ! -f "$_PR_PY" ] || [ ! -f "$_PR_SH" ] || [ ! -f "$_PR_RS" ]; then
    gap "path registry incomplete (references/paths.toml and the three generated readers)" \
        "reinstall bstack, or run python3 scripts/gen_paths.py in the bstack repo"
elif ! command -v python3 >/dev/null 2>&1; then
    gap "python3 unavailable: the path registry cannot be checked" "install python3 (3.9+)"
else
    if [ -f "$_PR_GEN" ] && python3 -I -c 'import tomllib' >/dev/null 2>&1; then
        if _pr_out="$(python3 -I "$_PR_GEN" --check 2>&1)"; then
            ok "path registry readers are what gen_paths.py writes from the table"
        else
            gap "path registry readers are stale or hand-edited: $(printf '%s' "$_pr_out" | tr '\n' ' ')" \
                "run python3 scripts/gen_paths.py in the bstack repo"
        fi
    else
        _pr_want="$(python3 -I -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$_PR_TOML" 2>/dev/null)"
        _pr_py="$(python3 -I "$_PR_PY" hash 2>/dev/null)"
        _pr_sh="$(sed -n 's/^BROOMVA_REGISTRY_SHA256="\([0-9a-f]*\)"$/\1/p' "$_PR_SH")"
        _pr_rs="$(sed -n 's/^pub const REGISTRY_SHA256: &str = "\([0-9a-f]*\)";$/\1/p' "$_PR_RS")"
        if [ -n "$_pr_want" ] && [ "$_pr_py" = "$_pr_want" ] && [ "$_pr_sh" = "$_pr_want" ] && [ "$_pr_rs" = "$_pr_want" ]; then
            ok "path registry readers carry the table's hash (${_pr_want:0:12}; a deep check needs Python 3.11+)"
        else
            gap "path registry readers are stale (table ${_pr_want:0:12}, python ${_pr_py:0:12}, shell ${_pr_sh:0:12}, rust ${_pr_rs:0:12})" \
                "run python3 scripts/gen_paths.py in the bstack repo"
        fi
    fi
    # Two workspaces can matter: the one doctor audits, and the one the readers resolve
    # (BROOMVA_WORKSPACE, MAESTRO_WORKSPACE, BSTACK_WORKSPACE, ~/broomva). Every check
    # runs on each that exists; one that does not exist is reported, never passed.
    _pr_roots="$WORKSPACE"
    if _pr_ws="$(python3 -I "$_PR_PY" root workspace 2>&1)"; then
        if [ ! -d "$_pr_ws" ]; then
            [ "$QUIET" = "0" ] && echo "  [info] the readers' workspace $_pr_ws does not exist (workspace.* names point there)"
        elif [ ! "$_pr_ws" -ef "$WORKSPACE" ]; then
            _pr_roots="$WORKSPACE
$_pr_ws"
        fi
    else
        gap "the readers' workspace root does not resolve: $_pr_ws" "set BROOMVA_WORKSPACE to an absolute path that is not \$HOME"
    fi
    while IFS= read -r _pr_root; do
        [ -n "$_pr_root" ] || continue
        if _pr_out="$(python3 -I "$_PR_PY" check --root "$_pr_root" 2>&1)"; then
            ok "every registry name resolves in $_pr_root"
        else
            gap "a registry name does not resolve in $_pr_root: $_pr_out" "run python3 $_PR_PY check --root $_pr_root"
        fi
        _pr_shadow="$(python3 -I "$_PR_PY" shadowed --root "$_pr_root" 2>&1)"
        case $? in
            0) ok "no name is under both .broomva/ and .control/ in $_pr_root" ;;
            1) gap "names under both .broomva/ and .control/ in $_pr_root: $(printf '%s' "$_pr_shadow" | tr '\n' ' ')" \
                   "keep one copy of each; the readers prefer .broomva/ and would hide the other" ;;
            *) gap "could not check $_pr_root for names under both roots: $_pr_shadow" \
                   "make .broomva/ and .control/ readable" ;;
        esac
        _pr_split="$(python3 -I "$_PR_PY" split --root "$_pr_root" 2>&1)"
        case $? in
            0) ok "$_pr_root is not partially moved" ;;
            1) gap "$_pr_root has moved to .broomva/ but these are still under .control/: $(printf '%s' "$_pr_split" | tr '\n' ' ')" \
                   "finish the move (git mv them), or remove the stray .broomva/ entry that marked the repo moved" ;;
            *) gap "could not check whether $_pr_root is partially moved: $_pr_split" "make .broomva/ and .control/ readable" ;;
        esac
        if [ "$QUIET" = "0" ] && [ -d "$_pr_root/.control" ]; then
            echo "  [info] $_pr_root/.control still holds governance: expected until the move (ADR step 4)"
        fi
    done <<EOF_ROOTS
$_pr_roots
EOF_ROOTS
    _pr_top="$(env -u GIT_DIR -u GIT_WORK_TREE git -C "$HOME" rev-parse --show-toplevel 2>/dev/null || true)"
    if [ -n "$_pr_top" ] && [ "$_pr_top" -ef "$HOME" ]; then
        gap "\$HOME is a git top level: the repo and machine scopes coincide" \
            "move the repository out of \$HOME (unified-layout ADR, decision 1)"
    else
        ok "\$HOME is not a git top level"
    fi
    if [ -e "$HOME/.control" ]; then
        gap "\$HOME/.control exists: a tool fell back to \$HOME instead of a repo" \
            "find the writer (ADR decision 1 lists the tools with a cwd fallback), then move its files to the repo or ~/.broomva/state"
    else
        ok "no ~/.control"
    fi
    _pr_mroot="$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import broomva_paths as b; print(b.machine_root())' "$BSTACK_REPO/scripts" 2>/dev/null)"
    _pr_stray=""
    for _pr_n in $(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import broomva_paths as b; print(" ".join(b.REPO_NAMES_NEVER_IN_MACHINE_ROOT))' "$BSTACK_REPO/scripts" 2>/dev/null); do
        [ -e "$_pr_mroot/$_pr_n" ] && _pr_stray="$_pr_stray $_pr_n"
    done
    if [ -z "$_pr_mroot" ]; then
        gap "could not resolve the machine root" "run python3 $_PR_PY resolve machine.config"
    elif [ -n "$_pr_stray" ]; then
        gap "repo-scope names at the top of $_pr_mroot:$_pr_stray" \
            "these belong to a repo's .broomva/; a tool wrote them with \$HOME as its repo"
    else
        ok "no repo-scope name at the top of the machine root"
    fi
fi

# ── Machine folder ratchet (BRO-3769) ───────────────────────────────────────
# Legacy machine paths and the explicit machine-local baseline are recognized.
# Once a baseline exists, a new folder or a broken baseline is a hard failure even
# without --strict. Without a baseline the section reports one [info] line only.
section "31. Machine folder ratchet"
_MACHINE_FOLDER_FAILURE=0
_machine_folders="$(python3 -I "$BSTACK_REPO/scripts/doctor-machine-folders.py" 2>&1)"
_machine_status=$?
# Python is already optional for other doctor checks. Preserve their advisory
# behavior on a machine that has not opted in, even when it is unavailable.
if [ "$_machine_status" = "127" ]; then
    _machine_state="$(
        [ -n "${BSTACK_DOCTOR_HOME:-}" ] && export HOME="$BSTACK_DOCTOR_HOME" BROOMVA_HOME="$BSTACK_DOCTOR_HOME/.broomva"
        # shellcheck source=scripts/lib/broomva-paths.sh
        . "$BSTACK_REPO/scripts/lib/broomva-paths.sh" && broomva_machine_path state
    )"
    if [ -n "$_machine_state" ] && [ ! -e "$_machine_state/doctor-machine-folders.json" ] && [ ! -L "$_machine_state/doctor-machine-folders.json" ]; then
        _machine_status=42
    fi
fi
case "$_machine_status" in
    # A passing check has only [info] lines; --quiet hides them like other info.
    0) [ "$QUIET" = "0" ] && [ -n "$_machine_folders" ] && printf '%s\n' "$_machine_folders" ;;
    # Opt-in: a machine without a baseline is informational, never a gap, so the
    # totals and --strict are the same as before this section existed.
    42) [ "$QUIET" = "0" ] && echo "  [info] machine folder ratchet is not enabled on this machine (opt-in; not a gap): bstack doctor --baseline-roots" ;;
    *) printf '%s\n' "$_machine_folders"
       _MACHINE_FOLDER_FAILURE=1
       gap "machine folder ratchet failed" "see the failure above" ;;
esac

# Verification diagnostics are observe-only: no gap/passes increment and no
# changed --strict status. Missing dependencies/receipts are explicitly unknown.
section "32. Verification contracts (advisory)"
if [ "$QUIET" = "0" ]; then
    if ! python3 -I "$BSTACK_REPO/scripts/verification_contracts.py" doctor --workspace "$WORKSPACE"; then
        echo "  [info] verification contracts: inconclusive (checker unavailable)"
    fi
fi

# ── Working-tree entry ratchet (BRO-4084) ───────────────────────────────────
# A scheduled job or hook runs whatever its command names; if that is a file in
# a git working tree, an edit there runs without review. The ratchet is on the
# identity of each WHOLE entry, counted (an injective encoding of the plist
# name and raw bytes; of the hooks file, event, matcher and whole hook object,
# read without loss). An absent source is named, not failed: a new or
# changed entry, or one more copy, fails until it is acknowledged with
# `bstack doctor --baseline-entries --force`; a removed one passes. The
# classifier's annotation (flagged / unresolved / no working-tree file found)
# is shown to help the review; it is best effort and never decides. Sources:
# com.broomva.* LaunchAgents, ~/.claude/settings.json hooks, ~/.codex/hooks.json.
# Same contract as §31: opt-in, one [info] line without a baseline; once a
# baseline exists, a new or changed entry, an unreadable source or a broken
# baseline is a hard failure even without --strict.
section "33. Working-tree entry ratchet"
_TREE_ENTRY_FAILURE=0
_tree_entries="$(python3 -I "$BSTACK_REPO/scripts/doctor-worktree-entries.py" 2>&1)"
_tree_status=$?
if [ "$_tree_status" = "127" ]; then
    _tree_state="$(
        [ -n "${BSTACK_DOCTOR_HOME:-}" ] && export HOME="$BSTACK_DOCTOR_HOME" BROOMVA_HOME="$BSTACK_DOCTOR_HOME/.broomva"
        # shellcheck source=scripts/lib/broomva-paths.sh
        . "$BSTACK_REPO/scripts/lib/broomva-paths.sh" && broomva_machine_path state
    )"
    if [ -n "$_tree_state" ] && [ ! -e "$_tree_state/doctor-worktree-entries.json" ] && [ ! -L "$_tree_state/doctor-worktree-entries.json" ]; then
        _tree_status=42
    fi
fi
case "$_tree_status" in
    0) [ "$QUIET" = "0" ] && [ -n "$_tree_entries" ] && printf '%s\n' "$_tree_entries" ;;
    42) [ "$QUIET" = "0" ] && echo "  [info] working-tree entry ratchet is not enabled on this machine (opt-in; not a gap): bstack doctor --baseline-entries" ;;
    *) printf '%s\n' "$_tree_entries"
       _TREE_ENTRY_FAILURE=1
       gap "working-tree entry ratchet failed" "see the failure above" ;;
esac

# Say what is at the rule registry's name in the workspace audited above, as the correct skill
# reads it (scripts/lib/registry_state.py: the skill's own stat rule, one place). Advisory: no
# skill is started, no path is printed, and the totals and strict mode do not change.
section "34. Rule registry (advisory)"
if [ "$QUIET" = "0" ]; then
    _rules_state="$(python3 -I -B "$BSTACK_REPO/scripts/lib/registry_state.py" "$WORKSPACE" 2>/dev/null)" || _rules_state=""
    case "$_rules_state" in
        "present "*) echo "  [info] rule registry: present (${_rules_state#present })" ;;
        "notfile "*) echo "  [info] rule registry: something that is not a file is at ${_rules_state#notfile }" ;;
        "unknown "*) echo "  [info] rule registry: unknown (${_rules_state#unknown })" ;;
        absent) echo "  [info] rule registry: none" ;;
        *) echo "  [info] rule registry: not checked (python3 could not run the check)" ;;
    esac
fi

# ── summary ─────────────────────────────────────────────────────────────────
echo ""
TOTAL=$((PASSES + GAPS))
if [ "$GAPS" = "0" ]; then
    echo "[bstack doctor] $PASSES/$TOTAL checks passed — workspace fully bstack-compliant."
else
    echo "[bstack doctor] $PASSES/$TOTAL passed, $GAPS gap(s) — see above"
    if [ "$QUIET" = "0" ]; then
        echo "  Run \`bstack revamp\` for full reconfiguration, or fix gaps individually."
    fi
fi

if [ "$_MACHINE_FOLDER_FAILURE" = "1" ] || [ "$_TREE_ENTRY_FAILURE" = "1" ]; then
    exit 1
fi

# Strict mode: exit non-zero if any gap (CI usage)
if [ "$STRICT" = "1" ] && [ "$GAPS" != "0" ]; then
    exit 1
fi

# Default: other gaps do not block a session
exit 0
