#!/usr/bin/env bash
# bstack onboard — first-time setup wizard for the Broomva Stack.
#
# Runs in two modes:
#   - Interactive (default when invoked from a terminal or Claude Code shell):
#     prompts the user through 4 questions via `read -r`.
#   - Flag-driven (--skip-prompts + explicit values): no interaction; useful
#     for agent-driven onboarding via SKILL.md ## Onboarding, automated
#     scripts, or CI bootstrapping.
#
# Either mode collects the same 4 choices, persists them to
# ~/.bstack/config.yaml via `bin/bstack-config set`, runs bootstrap.sh
# with the collected values, and writes the init marker at
# ~/.config/broomva/bstack/initialized so subsequent SessionStart loads
# skip the wizard.
#
# Idempotent: if the marker already exists, onboard.sh exits 0 immediately
# (unless --force is passed). This is the same shape as install.sh's
# "already installed" check.
#
# Usage:
#   bash scripts/onboard.sh                                # interactive
#   bash scripts/onboard.sh --workspace=$HOME/broomva \
#                           --profile=personal \
#                           --life=skip \
#                           --auto-merge=human-required \
#                           --skip-prompts                 # non-interactive
#   bash scripts/onboard.sh --force                        # re-run even if initialized
#   bash scripts/onboard.sh --dry-run                      # print what would happen
#
# Profile values:
#   personal           — relaxed gates, ideal for solo + experimentation
#   enterprise         — strict gates, blocking on G1-G6, audit-friendly
#   autonomous-strict  — gates-are-trust principle fully wired; L3 auto-merge
#                        ENABLED (requires L3 trust gates in CI — see
#                        broomva/workspace G-L3-1..G-L3-5 work)
#
# Auto-merge policy values:
#   human-required     — current default; governance paths block on require_human
#                        until L3 trust gates are wired into GitHub Actions
#   trust-gates        — gates-are-trust principle; L3 paths auto-merge when
#                        gates pass (requires CI workflow to run bstack-l3-trust)

set -euo pipefail

# ─── Paths ────────────────────────────────────────────────────────────────
BSTACK_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE_DIR="${BROOMVA_STATE_DIR:-$HOME/.config/broomva/bstack}"
MARKER_FILE="$STATE_DIR/initialized"
BSTACK_CONFIG_BIN="$BSTACK_REPO/bin/bstack-config"
BOOTSTRAP_SCRIPT="$BSTACK_REPO/scripts/bootstrap.sh"

# ─── Flag parsing ─────────────────────────────────────────────────────────
WORKSPACE=""
PROFILE=""
LIFE=""
AUTO_MERGE=""
SKIP_PROMPTS=0
FORCE=0
DRY_RUN=0

for arg in "$@"; do
    case "$arg" in
        --workspace=*)    WORKSPACE="${arg#*=}" ;;
        --profile=*)      PROFILE="${arg#*=}" ;;
        --life=*)         LIFE="${arg#*=}" ;;
        --auto-merge=*)   AUTO_MERGE="${arg#*=}" ;;
        --skip-prompts)   SKIP_PROMPTS=1 ;;
        --force)          FORCE=1 ;;
        --dry-run)        DRY_RUN=1 ;;
        --help|-h)
            sed -n '/^# Usage:/,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \?//'
            exit 0 ;;
        *)
            echo "[onboard] unknown flag: $arg" >&2
            echo "Run: bash scripts/onboard.sh --help" >&2
            exit 2 ;;
    esac
done

# ─── Idempotency check ────────────────────────────────────────────────────
if [ -f "$MARKER_FILE" ] && [ "$FORCE" = "0" ]; then
    echo "[onboard] already initialized at $MARKER_FILE"
    echo "          → re-run with --force to redo onboarding"
    echo "          → or run 'bstack repair' to fix specific gaps"
    exit 0
fi

# ─── Banner ───────────────────────────────────────────────────────────────
echo ""
echo "  ┌──────────────────────────────────────────────────────┐"
echo "  │   bstack onboarding — first-time setup wizard       │"
echo "  │   Sixteen primitives. Twenty-nine skills. One mode. │"
echo "  └──────────────────────────────────────────────────────┘"
echo ""

# ─── Validators ───────────────────────────────────────────────────────────
valid_profile() {
    case "$1" in
        personal|enterprise|autonomous-strict) return 0 ;;
        *) return 1 ;;
    esac
}
valid_life() {
    case "$1" in
        install|skip) return 0 ;;
        *) return 1 ;;
    esac
}
valid_auto_merge() {
    case "$1" in
        human-required|trust-gates) return 0 ;;
        *) return 1 ;;
    esac
}

# ─── Q1: Workspace path ───────────────────────────────────────────────────
DEFAULT_WORKSPACE="$HOME/broomva"
if [ -z "$WORKSPACE" ]; then
    if [ "$SKIP_PROMPTS" = "1" ]; then
        WORKSPACE="$DEFAULT_WORKSPACE"
    else
        echo "  [1/4] Workspace path"
        printf "        Where should bstack scaffold the workspace? [%s] " "$DEFAULT_WORKSPACE"
        read -r WORKSPACE
        WORKSPACE="${WORKSPACE:-$DEFAULT_WORKSPACE}"
    fi
fi
# Expand ~ if user typed it
WORKSPACE="${WORKSPACE/#\~/$HOME}"

# ─── Q2: Profile ──────────────────────────────────────────────────────────
DEFAULT_PROFILE="personal"
if [ -z "$PROFILE" ]; then
    if [ "$SKIP_PROMPTS" = "1" ]; then
        PROFILE="$DEFAULT_PROFILE"
    else
        echo ""
        echo "  [2/4] Profile"
        echo "        personal           — relaxed gates (solo dev, experimentation)"
        echo "        enterprise         — strict gates, audit-friendly"
        echo "        autonomous-strict  — gates-are-trust; L3 auto-merge enabled"
        printf "        Choose [%s]: " "$DEFAULT_PROFILE"
        read -r PROFILE
        PROFILE="${PROFILE:-$DEFAULT_PROFILE}"
    fi
fi
if ! valid_profile "$PROFILE"; then
    echo "[onboard] invalid profile: $PROFILE (must be personal|enterprise|autonomous-strict)" >&2
    exit 2
fi

# ─── Q3: Life Agent OS integration ────────────────────────────────────────
DEFAULT_LIFE="skip"
if [ -z "$LIFE" ]; then
    if [ "$SKIP_PROMPTS" = "1" ]; then
        LIFE="$DEFAULT_LIFE"
    else
        echo ""
        echo "  [3/4] Life Agent OS integration"
        echo "        install            — also installs life-os + arcan CLI binaries"
        echo "        skip               — bstack only; can install later via cargo"
        printf "        Choose [%s]: " "$DEFAULT_LIFE"
        read -r LIFE
        LIFE="${LIFE:-$DEFAULT_LIFE}"
    fi
fi
if ! valid_life "$LIFE"; then
    echo "[onboard] invalid life: $LIFE (must be install|skip)" >&2
    exit 2
fi

# ─── Q4: Auto-merge policy ────────────────────────────────────────────────
DEFAULT_AUTO_MERGE="human-required"
if [ -z "$AUTO_MERGE" ]; then
    if [ "$SKIP_PROMPTS" = "1" ]; then
        AUTO_MERGE="$DEFAULT_AUTO_MERGE"
    else
        echo ""
        echo "  [4/4] Auto-merge policy for governance paths (CLAUDE.md/AGENTS.md/.control/)"
        echo "        human-required     — safe default; humans approve L3 PRs"
        echo "        trust-gates        — gates-are-trust; L3 auto-merges when"
        echo "                             G-L3-1 + G-L3-2 pass (needs CI wiring)"
        printf "        Choose [%s]: " "$DEFAULT_AUTO_MERGE"
        read -r AUTO_MERGE
        AUTO_MERGE="${AUTO_MERGE:-$DEFAULT_AUTO_MERGE}"
    fi
fi
if ! valid_auto_merge "$AUTO_MERGE"; then
    echo "[onboard] invalid auto-merge: $AUTO_MERGE (must be human-required|trust-gates)" >&2
    exit 2
fi

# ─── Receipt ──────────────────────────────────────────────────────────────
echo ""
echo "  ─── Choices ─────────────────────────────────────────"
echo "    workspace:  $WORKSPACE"
echo "    profile:    $PROFILE"
echo "    life:       $LIFE"
echo "    auto-merge: $AUTO_MERGE"
echo "  ─────────────────────────────────────────────────────"
echo ""

if [ "$DRY_RUN" = "1" ]; then
    echo "[onboard] --dry-run set; not writing config or bootstrapping"
    exit 0
fi

# Onboarding can create a new directory. Check again after creating it, before
# persisting the selection or changing any workspace content.
source "$BSTACK_REPO/scripts/lib/broomva-paths.sh" || exit 2
if ! resolved="$(broomva_workspace_for -- "$WORKSPACE" && printf '.')"; then
    if [ "$resolved" != none ] || [ -e "$WORKSPACE" ] || [ -L "$WORKSPACE" ] ||
       ! mkdir -p -- "$WORKSPACE" ||
       ! resolved="$(broomva_workspace_for -- "$WORKSPACE" && printf '.')"; then
        echo "bstack onboard: workspace refused ($resolved)" >&2
        exit 2
    fi
fi
WORKSPACE=${resolved%$'\n.'}

# ─── Persist choices to ~/.bstack/config.yaml ─────────────────────────────
if [ -x "$BSTACK_CONFIG_BIN" ]; then
    "$BSTACK_CONFIG_BIN" set workspace "$WORKSPACE"
    "$BSTACK_CONFIG_BIN" set profile "$PROFILE"
    "$BSTACK_CONFIG_BIN" set life "$LIFE"
    "$BSTACK_CONFIG_BIN" set auto_merge "$AUTO_MERGE"
    "$BSTACK_CONFIG_BIN" set onboarded_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "[onboard] choices persisted to \$HOME/.bstack/config.yaml"
else
    echo "[onboard] warn: bstack-config binary not executable at $BSTACK_CONFIG_BIN"
    echo "                skipping config persist; choices used for this run only"
fi

# ─── Run bootstrap with collected choices ─────────────────────────────────
# bootstrap.sh accepts an optional TARGET_DIR arg + reads env vars.
# Bootstrap failures are reported but do NOT block onboarding completion —
# onboarding's job is to persist the user's choices and mark initialization;
# bootstrap fixes (e.g., bash 4+ requirement on macOS) are reported via the
# receipt so the user can re-run `bash scripts/bootstrap.sh` after fixing
# their environment without losing their answered questions.
BOOTSTRAP_STATUS="ok"
BOOTSTRAP_DETAIL=""
if [ -x "$BOOTSTRAP_SCRIPT" ] || [ -f "$BOOTSTRAP_SCRIPT" ]; then
    echo ""
    echo "[onboard] running bootstrap.sh against $WORKSPACE"
    # Disable set -e for the bootstrap subprocess; capture status explicitly.
    set +e
    BSTACK_PROFILE="$PROFILE" \
    BSTACK_LIFE="$LIFE" \
    BSTACK_AUTO_MERGE="$AUTO_MERGE" \
        bash "$BOOTSTRAP_SCRIPT" "$WORKSPACE"
    BOOTSTRAP_EXIT=$?
    set -e
    if [ "$BOOTSTRAP_EXIT" != "0" ]; then
        BOOTSTRAP_STATUS="failed"
        BOOTSTRAP_DETAIL="bootstrap.sh exited $BOOTSTRAP_EXIT"
        echo ""
        echo "[onboard] warn: bootstrap.sh exited $BOOTSTRAP_EXIT — onboarding will mark initialized,"
        echo "                but you'll need to re-run 'bash $BOOTSTRAP_SCRIPT $WORKSPACE' after fixing."
        echo "                Common cause on macOS: stock bash is 3.2; install bash 4+ via"
        echo "                  brew install bash"
    fi
else
    BOOTSTRAP_STATUS="skipped"
    BOOTSTRAP_DETAIL="not found at $BOOTSTRAP_SCRIPT"
    echo "[onboard] warn: bootstrap.sh not found at $BOOTSTRAP_SCRIPT"
fi

# ─── Detect tech stack + stub Dogfood Plan (P11 operationalization) ──────
# AGENTS.md.template already contains a `## Dogfood Plan (Stack: TBD)` block.
# Auto-fill the detected stack so the agent has a concrete pattern to follow.
# Mirrors detection logic in bstack/scripts/doctor.sh §13 + references/dogfood-patterns.md.
DETECTED_STACK="unknown"
# Is any code build manifest present? (checked individually — `ls a b c` fails if
# ANY one is missing, so it can't answer "are they all absent".)
CODE_MANIFEST=0
for _m in Cargo.toml package.json go.mod pyproject.toml setup.py pom.xml build.gradle Gemfile composer.json; do
    [ -f "$WORKSPACE/$_m" ] && CODE_MANIFEST=1 && break
done
if [ -f "$WORKSPACE/Cargo.toml" ] && [ -d "$WORKSPACE/src-tauri" ]; then
    DETECTED_STACK="tauri-sidecar"
elif [ -d "$WORKSPACE/app/src-tauri" ] || ls "$WORKSPACE"/*/src-tauri 2>/dev/null | head -1 | grep -q . ; then
    DETECTED_STACK="tauri-sidecar"
elif ls "$WORKSPACE"/next.config.* 2>/dev/null | head -1 | grep -q . ; then
    DETECTED_STACK="nextjs"
elif [ -f "$WORKSPACE/app.json" ] && grep -q '"expo"' "$WORKSPACE/app.json" 2>/dev/null; then
    DETECTED_STACK="expo-rn"
elif [ -f "$WORKSPACE/Cargo.toml" ]; then
    DETECTED_STACK="rust-cli"
elif ls "$WORKSPACE"/openapi.* 2>/dev/null | head -1 | grep -q . ; then
    DETECTED_STACK="rest-api"
elif [ -f "$WORKSPACE/mcp.json" ] || [ -f "$WORKSPACE/mcp.yaml" ]; then
    DETECTED_STACK="mcp-server"
elif [ -f "$WORKSPACE/package.json" ] && grep -qE '"(fastapi|hono|axum|express)"' "$WORKSPACE/package.json" 2>/dev/null; then
    DETECTED_STACK="rest-api"
elif [ "$CODE_MANIFEST" = "0" ] && { [ -d "$WORKSPACE/entities" ] || [ -d "$WORKSPACE/.obsidian" ] || [ -d "$WORKSPACE/vault" ] \
        || [ "$(find "$WORKSPACE" -maxdepth 3 -name '*.md' -not -path '*/.git/*' -not -path '*/.control/*' 2>/dev/null | wc -l | tr -d ' ')" -ge 5 ]; }; then
    DETECTED_STACK="knowledge-vault"
fi

if [ -f "$WORKSPACE/AGENTS.md" ] && grep -q '^## Dogfood Plan (Stack: TBD)' "$WORKSPACE/AGENTS.md" 2>/dev/null; then
    # Portable sed -i: BSD (macOS) needs '' arg, GNU doesn't. Use a temp file
    # round-trip to stay portable.
    tmpfile=$(mktemp)
    sed "s/^## Dogfood Plan (Stack: TBD)$/## Dogfood Plan (Stack: $DETECTED_STACK)/" "$WORKSPACE/AGENTS.md" > "$tmpfile"
    mv "$tmpfile" "$WORKSPACE/AGENTS.md"
    echo "[onboard] Dogfood Plan stub auto-keyed to detected stack: $DETECTED_STACK"
    echo "          → fill the plan rows in $WORKSPACE/AGENTS.md before first substantive feature work"
    echo "          → cookbook: $BSTACK_REPO/references/dogfood-patterns.md"
fi

# ─── Install RCS multi-layer stability gate flow (v0.15.0+) ──────────────
# Deploys L3 (PreToolUse + git pre-commit + GH Actions + rcs-parameters.toml)
# AND L0 PostToolUse audit hook AND L1 Stop hook reflex audit + audit dir.
# Composes via install-rcs-stability.sh (which internally calls
# install-l3-stability.sh for L3-specific pieces). Idempotent.
RCS_INSTALLER="$BSTACK_REPO/scripts/install-rcs-stability.sh"
L3_INSTALLER="$BSTACK_REPO/scripts/install-l3-stability.sh"
if [ -x "$RCS_INSTALLER" ] || [ -f "$RCS_INSTALLER" ]; then
    echo "[onboard] installing RCS multi-layer stability gate flow"
    BROOMVA_WORKSPACE="$WORKSPACE" bash "$RCS_INSTALLER" 2>&1 | sed 's/^/  /' || true
elif [ -x "$L3_INSTALLER" ] || [ -f "$L3_INSTALLER" ]; then
    # Fallback to v0.14.0 installer if multi-layer one isn't present
    echo "[onboard] installing L3 stability gate flow (v0.14.0 fallback)"
    BROOMVA_WORKSPACE="$WORKSPACE" bash "$L3_INSTALLER" 2>&1 | sed 's/^/  /' || true
fi

# ─── Mark initialized ─────────────────────────────────────────────────────
mkdir -p "$STATE_DIR"
{
    echo "# bstack initialization marker"
    echo "onboarded_at: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "workspace: $WORKSPACE"
    echo "profile: $PROFILE"
    echo "life: $LIFE"
    echo "auto_merge: $AUTO_MERGE"
    echo "bstack_repo: $BSTACK_REPO"
    echo "bootstrap_status: $BOOTSTRAP_STATUS"
    echo "detected_stack: $DETECTED_STACK"
    [ -n "$BOOTSTRAP_DETAIL" ] && echo "bootstrap_detail: $BOOTSTRAP_DETAIL"
} > "$MARKER_FILE"

# ─── Next-step receipt ────────────────────────────────────────────────────
echo ""
echo "  ─── bstack onboarding complete ──────────────────────"
echo ""
echo "  Marker written to: $MARKER_FILE"
echo ""
echo "  Next steps in Claude Code:"
echo "    /bstack             # verify substrate compliance"
echo "    /autonomous         # engage canonical operating mode"
echo ""
echo "  Or in your terminal:"
echo "    cd $WORKSPACE       # cd into your workspace"
echo "    make bstack-check   # run the smoke gate"
echo ""
echo "  Detected stack: $DETECTED_STACK"
echo "  Dogfood Plan stub: $WORKSPACE/AGENTS.md → ## Dogfood Plan (Stack: $DETECTED_STACK)"
echo "  Cookbook:          $BSTACK_REPO/references/dogfood-patterns.md"
echo ""
echo "  Re-run onboarding anytime: bash scripts/onboard.sh --force"
echo "  ─────────────────────────────────────────────────────"
echo ""
