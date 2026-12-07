---
name: bstack
description: "bstack — the Broomva Stack. Twenty irreducible primitives (P1-P20) plus 30 curated skills that turn an agent-driven workspace into a self-operating system. Each primitive closes one specific failure mode (session amnesia, destructive ops, invisible work, dirty-tree drift, context rot, ritual phrases without substance, single-model echo chambers). The canonical operating mode is broomva/autonomous (fires every reflex without prompting). Use when: (1) bootstrapping a new agent-driven workspace, (2) verifying primitive compliance via 'bstack doctor', (3) repairing missing governance/hooks/policy via 'bstack repair', (4) listing installed-vs-missing skills via 'bstack status', (5) validating skill frontmatter health via 'bstack validate', (6) full reconfiguration via 'bstack revamp'. NOT FOR: incident or ticket severity labels — a 'P1 outage' or a P2 bug is not primitive P1 or P2; scaffolding an app or framework (bootstrap here is the governance metalayer, not a Next.js or Cargo template); editing bstack's own scripts, tests or docs (ordinary repo work on the bstack product, not an invocation of it); or a passing mention of bstack in a request whose imperative names a different skill. Triggers on 'bstack', 'broomva stack', 'bootstrap project', 'install all skills', 'P1' through 'P20', 'agent harness', 'self-operating workspace'."
---

<!-- SELF-WARNING BANNER (BRO-1633) — do not remove; tests/skill-selfwarn-banner.test.sh asserts it. -->
> [!CAUTION]
> **Is this `SKILL.md` the only bstack file you have? Then you have a BROKEN partial install.**
> If you ran `npx skills add broomva/bstack`, skills.sh copied only this file and **dropped `bin/`, `scripts/`, `schemas/`, and the templates** — the repo-root-`SKILL.md` case of [vercel-labs/skills#1523](https://github.com/vercel-labs/skills/issues/1523). There is **no `bstack` CLI, no `bstack bootstrap`, no `bstack doctor`.** bstack is a CLI + governance substrate, *not* a skill.
>
> **Fix — install the real thing:**
> ```bash
> git clone https://github.com/broomva/bstack.git && cd bstack && ./bin/bstack bootstrap
> ```
> Just want the primitives primer for an agent (no CLI)? `npx skills add broomva/skills --skill bstack`.

# bstack — The Broomva Stack

**Twenty irreducible primitives. Thirty curated skills. One canonical operating mode. One self-operating workspace.**

bstack is a *portable harness metalayer* — it composes existing skills into a binding primitive contract that the agent enforces by reasoning, the doctor enforces by checking, the bootstrap enforces by scaffolding, and the **canonical operating mode** (`broomva/autonomous`) enforces in execution.

## Substrate vs Mode

bstack ships two complementary layers:

- **Substrate** (this skill, `/bstack`): the 20 primitives + 30 skills + governance + hooks + `.control/policy.yaml`. This is what `/bstack bootstrap` installs. The substrate is the *capability* — what's available in the workspace.
- **Mode** (`broomva/autonomous`): the canonical *behavior* that runs on top of the substrate. When the user says "go" / "proceed" / "be autonomous", `/autonomous` fires the 20-reflex pipeline that uses every primitive in sequence.

Installing the substrate without the mode = the workspace has primitives but no entry point to engage them. Invoking the mode without the substrate = wishful thinking. Compounded: `/bstack bootstrap` installs the substrate, then `/autonomous` is the standing operating mode for substantive work units.

Bootstrap itself is **two-flow** — a deterministic structured scaffold (the floor) plus an agent-authored generative tailoring pass (the bespoke layer). See [Two-flow workspace setup](#two-flow-workspace-setup-structured--generative).

## Quick start

Install (bstack is a CLI/substrate — clone + bootstrap, NOT `npx skills add`, which
would drop `bin/`/`scripts/` per vercel-labs/skills#1523):
```bash
git clone https://github.com/broomva/bstack.git && cd bstack && ./bin/bstack bootstrap
```

Then, in your agent session:
```
/bstack bootstrap     → install 30 skills + scaffold governance + wire hooks + run doctor
/bstack doctor        → verify primitive contract compliance (always exits 0)
/bstack repair        → fix specific gaps surfaced by doctor (asks before writing)
/bstack status        → show which skills are installed vs missing
/bstack validate      → check skill SKILL.md frontmatter health
/bstack revamp        → full reconfiguration (force-reinstall + rewire + re-doctor)
/bstack wave dispatch <plan...>   → atomic parallel-agent dispatch from N plan files
/bstack wave status <wave-id>     → forensic per-wave state table
/bstack wave list                 → all waves with summary state
/bstack fleet up <roster>         → launch N coordinating peers into ONE worktree
/bstack fleet status [--fleet id] → per-peer liveness (pid-keyed) + suggestions
/bstack fleet list                → all fleets with counts by liveness class
/bstack fleet down --fleet <id>   → stop + remove a fleet's peers, reclaim state
/bstack bench run                 → two-phase skill-evolution benchmark (P11)
/bstack bench compare             → Phase 1 vs Phase 2 REPORT.md
/bstack bench tasks list          → registered task sets
/bstack bench run --runner live --provider databricks --model ...
                                  → real LLM via OpenAI-compatible provider (≥ 0.11.0)
/bstack workspace register        → add this workspace to ~/.broomva/global/registry.yaml (≥ 0.18.0)
/bstack workspace list            → list all registered workspaces (Federation, Phase 8)
/bstack workspace info            → is the current workspace registered?
/bstack workspace deregister      → remove a workspace by --name or --path
/bstack status --aggregate        → federation rollup: name × bstack_version × composite_ω × verdict
/bstack cross-review <pr> --repo <owner/name>
                                  → P20 cross-model adversarial review via remote
                                    git fetch (≥ 0.20.0, BRO-1227 Fix B)
```

## What bstack enforces

The twenty primitives. Each closes one specific failure mode that drifts into entropy in unsupervised sessions:

| # | Primitive | Closes |
|---|---|---|
| **P1** | Conversation Bridge | session amnesia |
| **P2** | Control Gate | destructive ops the model didn't authorize |
| **P3** | Linear Tickets | invisible work; duplicate, unowned, or unverifiable agent backlog spam |
| **P4** | PR Pipeline | merging unreviewed code |
| **P5** | Parallel Agents | sequential bottleneck; unaddressable sessions colliding in the same files |
| **P6** | Knowledge Bookkeeping | knowledge graph rot |
| **P7** | Skill Freshness Check | silent rot of `npx skills add` snapshots |
| **P8** | Branch + Worktree Janitor | squash-merge accumulation |
| **P9** | CI Watcher + Productive Wait (`broomva/p9` skill — name matches number) | sleep-on-wait dead time (CI, deploys, builds — PR CI is the reference impl) |
| **P10** | Worktree Hygiene Discipline | dirty-tree drift across the PR lifecycle |
| **P11** | Empirical Feedback Loop | shipping code that compiles but doesn't work |
| **P12** | Persistent Loop Discipline (`broomva/persist` skill) | long-horizon work decaying as the context window rots |
| **P13** | Dream Cycle Discipline | tier-crossing consolidation corrupting upper-tier rules without replay (the *shadow dream* failure mode) |
| **P14** | Dependency-Chain Reasoning Discipline | "think deeply through chain of dependencies" becoming a ritual phrase without concrete upstream/downstream enumeration |
| **P15** | State-Snapshot Before Action | plans built on stale or single-session state (uncommitted work, in-flight PRs, stale deploys, another session's worktree) |
| **P16** | Crystallization Discipline (the Bstack Engine) | recurring valuable patterns living only in the user's head — never promoted to skill/primitive/policy infrastructure |
| **P17** | Lens-Routed Request Articulation (`broomva/role-x` skill, planned) | flat-dispatch fan-out failing to load domain context; agents performing tasks without the typed lens (legal review vs design vs research) that shapes the correct quality_bar |
| **P18** | Format-Follows-Audience Discipline | markdown-by-default for everything regardless of audience; long specs nobody reads; ASCII pseudo-diagrams + unicode-color-approximation when SVG-in-HTML is the correct primitive |
| **P19** | Orchestration-Mechanism Selection Discipline | implicit between-reflex handoffs ("continue please"); using wrong mechanism for work shape (/goal on work that must outlive the session, persist on work that fits in one session, /loop on event wait); the autonomous arc broken by missing-mechanism failure |
| **P20** | Cross-Model Adversarial Review Gate (`broomva/cross-review` skill, v2.1 Live) | same-model echo chamber; writer self-validates own work; unverified changes merged without independent blinded cross-vendor P20 v2.1 `APPROVE` (majority quorum, reproduced-BLOCKER bypass, reviewed SHA; legacy v1 ≥7/10 still accepted) |

Full reference: see [references/primitives.md](references/primitives.md). The operating rule for one primitive: `bstack primitive <Pn>`, from [references/primer-rules.md](references/primer-rules.md).

**Primitive operationalization references** (loaded on demand by the agent applying the primitive):

- **Tickets (P3) — Linear as a shared context & orchestration layer**: [references/linear-agent-orchestration.md](references/linear-agent-orchestration.md). Git-owns-why vs Linear-owns-now split, Linear AIG accountability (human Assignee vs agent Delegate, explicit `Triage` quarantine), Guarded Issue Creation Contract (search-first dedup, `## Agent brief` + executable `## Verify`, active project/parent, verified labels, anti-spam budgets), Tickets-as-Hypotheses verification, Fanout (P5) sub-issue DAGs, and read-only fanout → single-writer portfolio hygiene.

- **Empirical (P11) — dogfood patterns cookbook**: [references/dogfood-patterns.md](references/dogfood-patterns.md). Per-tech-stack interaction surfaces matrix (Tauri+sidecar / Next.js / Expo RN / Rust CLI / REST API / MCP server). Names the skill toolkit (Interceptor mandatory for visual deploy verification; gstack / cliclick / screencapture / curl+jq compose per stack), the canonical arc per stack, the gotchas, the Dogfood Plan contract, and the receipt template. `bstack doctor` §13 enforces stack-keyed plan presence (informational until rule-of-three).
- **Tiered delegation** (≥ 0.47.0): [references/delegation.md](references/delegation.md). Which model does a piece of work, what it is given, how it is verified, and how the plan moves as the work reveals itself. Computed tiers (mechanical · standard · frontier · apex), frontier-written specs and agent graphs that standard executors work from, reviewers pinned, raises allowed at any depth and measured. Refines Fanout (P5) and Orchestrate (P19); no new primitive.
- **AI-native SDLC — twelve plays on the twenty primitives** (≥ 0.41.0): [references/ai-native-sdlc.md](references/ai-native-sdlc.md). Maps Anthropic's *AI-native SDLC playbook* onto existing primitives, with no new primitive. Mechanisms: `bstack intent` (Stage-1 artifact), `bstack plan-drift` (P4 plan sync), `bstack test-lock` (P11: the fix may not edit its failing test), `bstack evals` (P11: configuration regression-tested by behavior, each eval proven to discriminate), `bstack bands` (P11: deterministic control bands → the next intent), `bstack managed-hooks` (P2: which gates survive `allowManagedHooksOnly`). Templates in `references/templates/`.
- **Dep-Chain (P14) applied to people — the ask ledger**: the human half of the dependency chain lives in the workspace at `.control/asks/<arc>.yaml`, checked by `python3 scripts/ask_ledger.py validate <ledger>`. **An ask is created with both halves or it is not well-formed.** The *audit* half (`class`, `gates`, `exhausted`, `preanswerable`) proves the autonomy ladder was climbed before a person was interrupted — it justifies the ask. The *decision* half (`headline`, `stakes`, `why_you`, `options`) is what makes it answerable, on a phone, in ten seconds. `headline` is ≤100 chars, ends in `?`, and carries no `P<n>` primitive reference, `BRO-<n>` ticket id, session slug (`cowardly-shark-43`) or backticked command — a bare PR number is fine, the reader knows what a PR is. `options` is 2–4 entries of `id`/`label`/`consequence`/`reversible` with exactly one `recommended: true`; recommending an irreversible option while a reversible one exists is **rejected**, not warned, because that quietly spends the operator's authority. Write the layer when the ask is written (next to `stamp`, while the session is still alive to receive the answer); `validate <ledger> --require-decision` is the gate, and it belongs both at ask creation and wherever the ledger is served to a human — the closing handback, arc CI. An optional `liveness: {kind: pr-open, ref: owner/repo#N}` lets `ask_ledger.py archive` retire an ask once that PR closes, except for an ask mentioning a secret: an exposed key outlives the PR that revealed it. Spec: `.control/asks/DECISION-LAYER.md`. The corpus that forced it — 37 open asks, 0 blocking, median 13 days old, 0 offering options, 11 whose every referenced PR was already merged — read to the operator on a phone as "I can't understand a thing". Two further fields make the inbox navigable once it has more than a handful of rows: `project` (whose inbox this is; defaults to the arc slug) and `topics` (1–5 tags from the controlled vocabulary in `DECISION-LAYER.md`). They are what collapse a recurring ask into one group — `#linear-tickets` returned 5 asks across 5 separate ledgers that had read as five unrelated rows. **Decision layer v2 (BRO-3167)** adds what it takes to *decide* an ask, scaled by the asking agent to the decision: `summary` (2–4 plain sentences), `tradeoffs` (option × cost, risk, time, reversibility), `sources` (tickets, PRs, specs, docs, URLs, sessions you read), `media` on the ask and on each option (pictures or clips Maestro shows side by side) and `details` (markdown behind a disclosure). A yes/no needs none of them. An open ask raised on or after 2026-10-17 with three or more options, or about a spec or a design, must carry a `summary`, and every `docs/specs/` path it names must be a source; the rubric for everything above that floor, with worked examples, is in `DECISION-LAYER.md`. The owner's verdict on the ask that forced it, a spec approval with no link and no picture: "I cant really tell or make a decision."

**Roadmap to v1.0.0** — the architectural contracts, gap catalog, and 9-phase closure plan from v0.3.1 onwards live in [`specs/2026-05-18-substrate-completion.md`](specs/2026-05-18-substrate-completion.md) (canonical) and [`references/substrate-completion-overview.md`](references/substrate-completion-overview.md) (agent-readable summary). Every future bstack release through v1.0.0 references this spec for "what does done look like".

### Naming convention for agent prose (binding on every agent)

Each primitive carries a **short name** for use in agent prose. When referencing a primitive in responses, PR bodies, commit messages, code comments, knowledge-graph entries, or any human-readable surface, use the **`Name (Pn)`** form — *"applying Snapshot (P15)"*, *"via Dep-Chain (P14)"*, *"running Bookkeeping (P6)"* — not bare `P15` / `P14` / `P6`. The number is the canonical identifier (stable across renames); the name is the human-readable handle. First mention in a response uses the full form; subsequent mentions in the same response may drop to bare `Name` ("Snapshot showed clean state") but never to bare `Pn`. Anchors, section IDs (`#p15-state-snapshot-before-action`), and primitive-count headers ("Twenty irreducible primitives") stay numeric — URL stability and arithmetic respectively. Failure mode: bare `Pn` makes responses read as numeric soup; cross-session readers can't decode the reference without a lookup. The Short-name index below is the recall key.

**Short-name index** (canonical numbering): Bridge (P1) · Gate (P2) · Tickets (P3) · Pipeline (P4) · Fanout (P5) · Bookkeeping (P6) · Freshness (P7) · Janitor (P8) · Wait (P9) · Hygiene (P10) · Empirical (P11) · Persist (P12) · Dream (P13) · Dep-Chain (P14) · Snapshot (P15) · Crystallize (P16) · Lens (P17) · Audience (P18) · Orchestrate (P19) · Cross-Review (P20).

**Canonical statement** lives in workspace `CLAUDE.md` §Bstack Core Automation Primitives and workspace `AGENTS.md` near line 93. This SKILL.md restates the rule so it's visible at the entry point where `/bstack` loads.

**Skill-name ↔ primitive-number alignment**: when a skill carries a numeric name (e.g., `p9` for Wait at P9), the primitive numbering commits to keeping that name stable — renaming it would break every `npx skills add broomva/skills --skill p9` install. Skills with functional names (`bookkeeping` = P6, `persist` = P12) take their name from the function, not the number. (All are vendored in the broomva/skills monorepo; the `--skill <name>` handle is the stable identifier.)

> **`bstack wave` (new in this version).** Fills the N>1 × across-session × external-trigger cell of Orchestrate (P19)'s mechanism cube. Use it when you have N independent plan files that can run in parallel without shared mutable file writes (Fanout (P5)). Each plan's frontmatter declares its `worktree` and `branch`; the wrapper validates atomically, creates worktrees, and launches one `claude --bg` per plan. State lives in `~/.cache/bstack/wave/<wave-id>/` (Persist (P12) filesystem-as-state). See the design at `docs/superpowers/specs/2026-05-13-bstack-wave-design.md` (workspace repo) for the full primitive coalescence map. Since 0.39.1 each plan's peer is spawned through `scripts/peer.py`: named `<worktree>-<ticket>-<slug>` (Fanout P5), with `--strict-mcp-config` and `crossSessionInbound: accept` so it runs unattended, and joined to its live session in `wave status` (`LIVE` column, keyed on the real `claude agents --json --all` schema). A plan that needs the project's MCP servers sets `mcp: inherit` under `wave:` (or `BSTACK_PEER_MCP=inherit`); unknown `wave:` keys are rejected by name.

> **`bstack fleet` (≥ 0.40.0).** The other half of the same cell: N peers coordinating in **one** worktree, from a roster. **The routing rule — decide on the worktree axis, and say which cell you picked:** each peer needs its own branch and worktree → `bstack wave dispatch <plan...>`; peers coordinate in one worktree → `bstack fleet up <roster>`; independent in-session subtasks → Fanout (P5) `Agent` calls in one message. A roster entry declares `slug`, optional `ticket`/`prompt`/`role`/`model`/`mcp`, and `owns` (the path globs that peer owns — its lane, quoted into the brief). The ontology the mechanism used to hardcode is declared config, resolved CLI flag > `BSTACK_FLEET_<KEY>` > `~/.bstack/config.yaml` `fleet_<key>` > default: `base`, `peer_contract`, `allowed_tools`, `state_dir`, `ticket_pattern`, `mcp`. State and per-peer briefs live under `~/.cache/bstack/fleet/<fleet-id>/`; `down` never deletes a fleet's directory while any peer is unreclaimed, and `status` renders `unknown` rather than clean when the agent listing cannot be read. Both commands share `scripts/peer.py` — the Fanout (P5) name grammar (`<worktree>-<ticket>-<slug>`), the two unattended-spawn flags (`--strict-mcp-config`, `--settings '{"crossSessionInbound":"accept"}'`), and pid-keyed liveness.

**Canonical operating mode**: `broomva/autonomous` — when the user says "go" / "proceed" / "be autonomous" / "automerge" / any bare execution directive, `/autonomous` fires the 20-reflex pipeline that exercises every primitive above in the right sequence. Substrate without mode is dormant; mode without substrate is wishful. Compounded, they produce a self-operating workspace.

## Preamble (run first, every session)

Detect skill installation state, update overdue skills, and check for first-time setup.

```bash
# ─── Update check ────────────────────────────────────────────
_BSTACK_ROOT=""
[ -d "$HOME/.claude/skills/bstack" ] && _BSTACK_ROOT="$HOME/.claude/skills/bstack"
[ -z "$_BSTACK_ROOT" ] && [ -d "$HOME/.agents/skills/bstack" ] && _BSTACK_ROOT="$HOME/.agents/skills/bstack"
_UPD=""
if [ -n "$_BSTACK_ROOT" ] && [ -x "$_BSTACK_ROOT/bin/bstack-update-check" ]; then
  _UPD=$("$_BSTACK_ROOT/bin/bstack-update-check" 2>/dev/null || true)
fi
[ -n "$_UPD" ] && echo "$_UPD" || true
_BRANCH=$(git branch --show-current 2>/dev/null || echo "unknown")
echo "BRANCH: $_BRANCH"

# ─── First-time setup check ──────────────────────────────────
# If the init marker is missing, bstack hasn't been onboarded on this
# machine. Recommend the wizard. In Claude Code, the agent should follow
# the `## Onboarding` section below to ask the user the 4 wizard
# questions interactively via the AskUserQuestion tool.
_BSTACK_MARKER="${BROOMVA_STATE_DIR:-$HOME/.config/broomva/bstack}/initialized"
if [ ! -f "$_BSTACK_MARKER" ]; then
  echo "ONBOARDING: bstack not yet initialized on this machine."
  echo "  → In Claude Code: agent will guide you (see ## Onboarding section)."
  echo "  → In a shell: run \`bash $_BSTACK_ROOT/scripts/onboard.sh\`"
fi
```

If output shows `UPGRADE_AVAILABLE <old> <new>`: read `bstack-upgrade/SKILL.md` and follow the inline upgrade flow. If `JUST_UPGRADED <from> <to>`: tell the user "Running bstack v{to}" and continue.

If the preamble printed `ONBOARDING: bstack not yet initialized`: jump to the **`## Onboarding`** section below before running any other bstack command. New users get a guided 4-question wizard; returning users skip this automatically once the marker exists.

```bash
# ─── Skill roster check ──────────────────────────────────────
AGENTS_DIR="${HOME}/.agents/skills"
CLAUDE_DIR="${HOME}/.claude/skills"
ROSTER=(autonomous cross-review agentic-control-kernel control-metalayer-loop harness-engineering-playbook p9 agent-consciousness knowledge-graph-memory prompt-library symphony symphony-forge autoany deep-dive-research-orchestrator skills skills-showcase arcan-glass next-forge alkosto-wait-optimizer content-creation finance-substrate seo-llmeo brand-icons pre-mortem braindump morning-briefing drift-check strategy-critique stakeholder-update decision-log weekly-review role-x correct)
INSTALLED=0; MISSING=()
for s in "${ROSTER[@]}"; do
  if [ -d "$AGENTS_DIR/$s" ] || [ -d "$CLAUDE_DIR/$s" ]; then
    INSTALLED=$((INSTALLED + 1))
  else
    MISSING+=("$s")
  fi
done
echo "bstack: $INSTALLED/${#ROSTER[@]} skills of this list installed"
[ ${#MISSING[@]} -gt 0 ] && echo "Missing: ${MISSING[*]}"
```

Report the count. If none is missing, say "bstack fully installed." If any is missing, list them and offer the `bootstrap` command. (The list above is a snapshot; `references/companion-skills.yaml` is the roster, and `bstack skills status` reads it.)

After skill check, run the harness validation:

```bash
cd ~/broomva && make bstack-check 2>&1
```

Report results. If any checks fail, fix them before proceeding.

## Onboarding (first-time setup wizard)

When the preamble reports `ONBOARDING: bstack not yet initialized`, run the guided wizard. There are **two paths** — same underlying script (`scripts/onboard.sh`), different drivers.

### Path A: In Claude Code (agent-driven via AskUserQuestion)

When in a Claude Code session, the agent collects the 4 wizard inputs through `AskUserQuestion` calls (so the user answers in chat), then invokes `scripts/onboard.sh` with the collected flags. **No `read -r` prompts in the user's terminal** — the agent IS the input mechanism.

The 4 questions (with defaults shown to the user):

1. **Workspace path** — `$HOME/broomva` (default). Where bstack scaffolds governance files.
2. **Profile** — `personal` / `enterprise` / `autonomous-strict`. Determines gate strictness:
   - `personal` — relaxed; solo dev / experimentation
   - `enterprise` — strict, audit-friendly
   - `autonomous-strict` — gates-are-trust principle; L3 auto-merge **enabled** (requires G-L3-* gates in CI)
3. **Life Agent OS integration** — `install` / `skip`. Whether to also install `life-os` + `arcan` binaries.
4. **Auto-merge policy for governance paths** — `human-required` / `trust-gates`:
   - `human-required` — safe default until G-L3-1/G-L3-2 are wired into CI
   - `trust-gates` — L3 paths auto-merge when L3 trust gates pass

After collecting the four answers, the agent invokes:

```bash
bash "$_BSTACK_ROOT/scripts/onboard.sh" \
  --workspace="$A1" \
  --profile="$A2" \
  --life="$A3" \
  --auto-merge="$A4" \
  --skip-prompts
```

The script persists choices to `~/.bstack/config.yaml` via `bin/bstack-config`, runs `scripts/bootstrap.sh` against the chosen workspace, and writes the init marker at `~/.config/broomva/bstack/initialized`. The agent then reports the onboarding receipt (workspace + profile + life + auto-merge + bootstrap status) to the user and recommends `/autonomous` as the next move.

**If `AskUserQuestion` is unavailable** (running outside Claude Code): fall through to Path B.

### Path B: In a shell (interactive `read -r` prompts)

```bash
bash $_BSTACK_ROOT/scripts/onboard.sh
```

The script prompts for the same 4 questions via `read -r`. Same downstream effect: config persisted, bootstrap run, marker written.

### Idempotency + re-running

- Once `~/.config/broomva/bstack/initialized` exists, subsequent `onboard.sh` invocations exit 0 immediately (no prompts, no bootstrap).
- Re-run with `--force` to redo the wizard.
- Run `--dry-run` to preview choices without persisting.

### Receipt schema (the marker file)

The init marker is a YAML-style flat file at `~/.config/broomva/bstack/initialized`:

```yaml
# bstack initialization marker
onboarded_at: 2026-05-12T22:49:44Z
workspace: /Users/foo/broomva
profile: personal
life: skip
auto_merge: human-required
bstack_repo: /Users/foo/.agents/skills/bstack
bootstrap_status: ok           # ok | failed | skipped
```

Future sessions inspect this for state. `bootstrap_status: failed` is captured transparently — the user knows bootstrap needs follow-up without losing the wizard answers.

## Commands

### `bootstrap` — full install + system wire-up

`scripts/bootstrap.sh` is the install/wire path. It:

1. Installs the companion-skills roster by delegating to `bin/bstack-skills install` (reads `references/companion-skills.yaml`, installs each as `npx skills add broomva/skills --skill <name>`) — `autonomous` is the canonical operating mode
2. **Scaffolds missing governance files** from `assets/templates/`:
   - `CLAUDE.md` (workspace invariants + RCS hierarchy + primitive table P1–P20 + §Ritual vs Substance)
   - `AGENTS.md` (operational rules + per-primitive sections + reflexive triggers for all reasoning-enforced primitives)
   - `.control/policy.yaml` (ci_watch / ci_heal / auto_merge / gates G1–G11)
   - `.claude/settings.json` (P1, P2, P7 hook wiring)
3. Adds `make` targets to existing Makefile (or creates one): `bstack-check`, `control-audit`, `janitor`, `bstack-primitive-lint` (G-L3-1), `bstack-rule-of-three` (G-L3-2), `bstack-l3-trust` (combined L3 gates)
4. Installs pre-commit hook (`.githooks/pre-commit`) via `git config core.hooksPath .githooks`
   - Then **replays the control gate it wired**: `scripts/rules-registry.sh` finds the `correct` skill and runs its `init --pack references/rules-pack.yaml`, which writes a rule registry in the governance folder (the skill's starter rule plus bstack's rows) and runs every proof and control through the hook entry the harness would run. The starter rule comes with a hook that refuses edits on `main` and `master` where the harness runs it; the replay checks that it is registered. In a workspace that already has a registry, phase 3.7 writes no registry, policy or hook file (bootstrap's earlier phases work as before and scaffold what is missing); the workspace is replayed and told which of bstack's rows it lacks. A replay runs the workspace's own hooks and the registry's own commands (`proof_test`, `applies`) with the caller's environment, so replaying a registry trusts it (the starter hook leaves `scripts/__pycache__`). To replay later, run `bstack rules check`. Two of bstack's enforcing hooks have gap rows and are not replayed, and with the bstack plugin enabled the replay does not see the plugin's own hooks (BRO-3811). For a workspace bootstrapped before 0.55.0 whose policy file has no `gates.hard` list, see "Upgrading a workspace" in the 0.55.0 entry of `CHANGELOG.md`: the first replay there exits 1. Bootstrap needs `python3` before it reaches this phase, as it did before 0.55.0. The copy of the skill it finds runs as the user's own code, with the user's environment. Skip with `BSTACK_SKIP_RULES=1`
5. Runs `bstack doctor` to verify primitive contract compliance + `make bstack-l3-trust` to verify L3 gates pass
6. Reports a *bootstrap receipt* — what was installed, what was scaffolded, what was already present
7. **Recommends invoking `/autonomous` for the user's next substantive work unit** — the substrate is installed; the canonical mode is ready to engage

**Idempotent**: never overwrites existing user customizations. If a file already exists, the bootstrap appends only the missing primitive sections / blocks / hooks, never the whole file.

**Self-application**: when `/bstack bootstrap` is invoked in an existing workspace, the bootstrap itself runs under `/autonomous` discipline — state snapshot, dep-chain trace, validation plan, PR pipeline. The bootstrap that installs the discipline embodies the contract it ships.

**Two-flow**: bootstrap is not a single deterministic pass. The structured scaffold above is the *floor*; the agent then runs a generative tailoring pass on top of it. See [Two-flow workspace setup](#two-flow-workspace-setup-structured--generative) below for the full model and canonical sequence.

### Two-flow workspace setup (structured + generative)

`bstack bootstrap` is a *two-flow* operation, not a single deterministic pass. This mirrors the Audience (P18) split bstack already applies to documents — a deterministic Category-B *projection floor* plus a context-aware Category-C *bespoke authoring* layer — now applied to workspace setup itself.

```
bstack bootstrap  =  STRUCTURED flow      →   GENERATIVE flow            →   VERIFY
                     (deterministic, no LLM)    (agent-authored, contextual)   (deterministic)
                     scripts + templates        tailoring of THIS workspace    bstack doctor
                     + shipped+deployed hooks
                     + gates + .control
```

**1. Structured flow (the floor — reproducible, no LLM).** `bstack bootstrap` runs the idempotent scaffold: installs skills; scaffolds governance from `assets/templates/*` (CLAUDE.md, AGENTS.md, METALAYER.md, `.control/policy.yaml`, `.control/arcs.yaml`, `.control/rcs-parameters.toml`, `schemas/`); **deploys** the hook scripts into the workspace (control-gate / skill-freshness / conversation-bridge — which carries the P6 catalog refresh since 0.37.2 — plus the L0/L1 audit hooks); wires `.claude/settings.json`; installs the L3 rate gate + CI gate. This flow must be COMPLETE and CORRECT — every wired hook must have a backing script deployed (no dangling references). It is the lossless baseline: same inputs → same workspace, every time.

**2. Generative flow (the bespoke layer — agent-authored, to-the-ceiling).** After the structured scaffold, the agent does a context-aware pass that templates cannot produce. Concretely the agent:

   a. **Detects the stack + project intent** — signals: language/build files, existing code, README, the user's stated goal.
   b. **Tailors the scaffolded governance prose to THIS project** — rewrites the generic CLAUDE.md / AGENTS.md placeholders into project-specific invariants, conventions, and architecture notes (not generic template text).
   c. **Authors a project-specific CI workflow** — the structured flow ships the L3-stability gate; the agent generates the test/lint/build job that matches the detected stack.
   d. **Fills the Dogfood Plan (Empirical, P11)** with the real entry surfaces + evidence anchors for this project's stack (per [references/dogfood-patterns.md](references/dogfood-patterns.md)).
   e. **For RCS/RSI or control-systems repos** — optionally lays down a runnable L0–L3 substrate + a HIERARCHY/instantiation map, so the workspace doesn't merely DESCRIBE a control system, it RUNS one. For ordinary repos, this step is skipped.
   f. **Files the initial knowledge-graph entities / decision log (Bookkeeping, P6)** for the new workspace — proactively, never asking permission.

**3. Verify (deterministic).** `bstack doctor` gates BOTH flows: the structured contract (governance files, hooks wired+deployed, gates, schemas) AND the generative output (the doctor surfaces gaps if the agent's tailoring left a hole). Generative output is always checked by the structured contract — never trusted blind.

**Key principles:**

- This mirrors the established Audience (P18) discipline: the STRUCTURED flow is the Category-B *projection floor* (deterministic, lossless, reproducible); the GENERATIVE flow is Category-C *bespoke authoring* (context-aware, to-the-ceiling). The same structured-vs-generative split bstack already applies to documents, now applied to workspace setup.
- The structured flow must never wire a hook whose script isn't deployed — the *dangling-hook* failure mode this work fixes. "Wired but dangling" is forbidden: every hook reference resolves to a real, executable, deployed script.
- The agent runs **structured FIRST** (idempotent floor), **THEN generative** (bespoke), **THEN doctor** (verify). Never generative-without-structured (no floor) or structured-without-generative (generic, untailored workspace).

### `doctor` — verify primitive contract

`scripts/doctor.sh`. Eight check sections:

1. Governance files exist (CLAUDE.md, AGENTS.md, .control/policy.yaml)
2. CLAUDE.md primitives table has all P1–P20 rows + correct count header ("Twenty irreducible…"), read through its `@AGENTS.md` import when it has one
3. AGENTS.md has an entry per primitive: a table row, or a section (`### P1:` or `### P1 — Short: Long`) as earlier templates wrote it
4. Reflexive Trigger Rules present for P6, P9, P10, P11, P12, P13, P14, P15, P16, P17, P18, P19, P20 (the reasoning-enforced primitives)
5. `.control/policy.yaml` has required blocks (`ci_watch:`, `ci_heal:`, `auto_merge:`)
6. `.claude/settings.json` wires the expected hook scripts (P1, P2, P7)
7. Each primitive's mechanism is reachable on disk
8. **L3 trust gates pass** — runs `make bstack-l3-trust` if the target exists; reports G-L3-1 + G-L3-2 results; surfaces any structural/ rule-of-three violations as gaps

Modes: default (full report), `--quiet` (only gaps), `--strict` (exit 1 on gap, for CI lanes). **Always exits 0 by default.** Each gap includes an actionable `→ fix:` hint.

`bootstrap` invokes `doctor --quiet` automatically as its final step. The L3 trust gate (check 8) is the *substrate-level* equivalent of the new mode's anti-rationalization layer — both close the failure mode where governance evolves without machine-checkable evidence behind it.

The rule registry section of `bstack doctor` says what is at the registry's name in the
workspace it audited (present, not a file, none, or unknown), read as the correct skill reads
it. `bstack rules status` compares a registry with bstack's pack. The section prints no path,
starts no skill, is advisory and is hidden by `--quiet`.

### `rules` — inspect or replay the rule registry

Run `bstack rules` or `bstack rules status` in a workspace (or name it in
`BROOMVA_WORKSPACE`) to read its registry and see which parts of bstack's pack are missing
or differ; the configured default workspace is not read (BRO-4267). This starts no hooks. Run `bstack rules check` to replay the registry. The registry is
written by `bstack bootstrap`; `bstack rules init` is refused and points there. The CLI passes through the `correct` skill's exit status.

### `repair` — apply targeted fixes

`scripts/repair.sh`. Reads the doctor's gap list, asks the user before each fix, then applies the specific repair (add missing primitive section from template, add missing policy block, wire missing hook). Idempotent. Never destructive.

### `status` — installed vs missing + harness health

Re-run the preamble. For each skill show: name, layer, installed/missing. Then run `make bstack-check` and report harness health.

### `validate` — skill frontmatter health

`scripts/validate.sh`. Verifies each skill has a valid SKILL.md with proper frontmatter. Then runs the full bstack-check harness validation.

### `revamp` — full agent reconfiguration

`scripts/revamp.sh`. Triggers complete workspace reconfiguration:

1. Reinstall all 30 skills (force mode)
2. Regenerate governance files from templates (asks before overwriting)
3. Rewire hooks (git pre-commit + Claude Code Stop/Notification/PreToolUse/SessionStart)
4. Force-run conversation bridge across all projects
5. Run full control audit
6. Update AGENTS.md with current state

### `workspace` — multi-workspace federation registry (≥ 0.18.0, Phase 8)

`bin/bstack-workspace` + `scripts/workspace.py`. Maintains the host-level
roster at `~/.broomva/global/registry.yaml` of bstack-governed workspaces
on this machine. Federation is **opt-in** and **read-only** — each
workspace remains the source of truth for its own state. The registry is
the index `bstack status --aggregate` walks to rollup composite-ω health.

```bash
bstack workspace register             # registers $PWD (name = basename)
bstack workspace register --path ~/projects/foo --tag client-x
bstack workspace list --json          # machine-readable for scripts
bstack workspace info                 # is this workspace registered?
bstack workspace deregister --name foo
```

Exit codes: `0` ok, `2` invalid args, `3` schema/parse error, `4` target
not found, `5` name conflict at different path. SLO: register/list p50 <
100ms.

Federation is **not a new primitive** — no P21. It composes existing
primitives: Snapshot (P15) emits the per-workspace audit signal; the
multi-layer composite-ω from v0.16.0 §19 feeds the per-workspace verdict.
Doctor §20 surfaces registry health (informational unless the registry
file's `schema_version != 1`).

## Stack layers (30 skills)

For the full skill roster + descriptions, see [references/skills-roster.md](references/skills-roster.md). For the layered architecture, see [references/stack-architecture.md](references/stack-architecture.md). For the full primitive contract with reflexive triggers, see [references/primitives.md](references/primitives.md).

## Metalayer integration

bstack is the *measurement substrate* for the agentic-control-kernel. The harness records:

| Metric | Target | How |
|--------|--------|-----|
| Skills installed | 28/28 | preamble roster |
| Governance files | 4/4 | CLAUDE.md, AGENTS.md, METALAYER.md, .control/policy.yaml |
| Hooks wired | 4/4 | Stop, PreToolUse safety, PreToolUse regression, pre-commit |
| Status line | active | `~/.claude/statusline-command.sh` |
| Bridge operational | fresh < 24h | `~/.cache/broomva-bridge-stamp` mtime |
| Control audit | 5/5 sections | `make control-audit` exit code |
| Conversations indexed | ≥1 session | `docs/conversations/Conversations.md` exists |
| **Primitive contract** | **20/20** | **`bstack doctor` exit code** |

## When to use bstack

- **Setting up a new project with Broomva conventions** → `bootstrap`
- **Validating an existing project meets the primitive contract** → `doctor`
- **Fixing a specific gap doctor reports** → `repair`
- **Checking skill freshness or roster completeness** → `status` or `validate`
- **Major workspace cleanup** → `revamp`

## Prompts as a shared knowledge surface

bstack treats the broomva.tech prompts library as a *shared knowledge surface across agents*, not a private repository. Two things every bstack workspace gets from it:

1. **Reusable directives** — versioned, parameterized prompts (`code-review-agent`, `deep-research-agent`, `ai-native-platform-architect`, `bstack-control-harness-bootstrap`, etc.) that any agent can pull and apply.
2. **An evaluation engine** — every pull and every completion writes a typed row to `prompt_invocation`. Source attribution (`web|cli|skill|api`), latency, tokens, cost, and explicit user feedback all flow into the eval surface at `broomva.tech/api/metrics/*`.

### Reflexive rule (mandatory)

When the user asks for a known pattern (code review, deep research, platform redesign, harness bootstrap, etc.) **AND** the pattern exists in the library, reach for it instead of writing from scratch. The five-step mandate is non-negotiable:

```bash
# 1. Tag the session
export BROOMVA_SOURCE=skill

# 2. Pull — captures invocation_id on stderr
broomva prompts pull <slug> --json 2>&1 | tee /tmp/broomva-last.json

# 3. Use the prompt body as instructions for the work

# 4. MANDATORY after completing the work
broomva prompts complete <invocation_id> \
  --status completed --model <name> \
  --latency-ms <ms> --tokens-in <n> --tokens-out <m>

# 5. Optional — capture explicit user feedback
broomva prompts feedback <invocation_id> --slug <slug> --signal up --text "..."
```

Skipping step 4 means the row stays `pulled` and the eval engine can't learn from your run. The 24h sweeper eventually flips it to `abandoned` — a quality signal, not a useful run.

### Discovery

```bash
broomva prompts list --metrics --sort skill_invokes   # most-invoked first
broomva prompts list --category agent-instructions    # filtered
broomva prompts get <slug> --raw                      # body only
```

### Composition with the primitive contract

- **P1** captures the invocation id in the conversation log — backpointer from the session to the eval engine.
- **P4** ties PR-review prompt invocations to merge outcomes — measurable pass rates per prompt version.
- **P6** promotes synthesis-worthy prompts to entity pages in `research/entities/` (the library is the runtime registry; the knowledge graph is the crystallized form).
- **P11** completing the invocation with real `tokens_in/out`, `latency_ms`, `error_message` is the same discipline as P11: validate with measurable outcomes.
- **P13** the eval engine's evolving rankings are a dream-tier substrate; per-run telemetry is the dense lower-tier signal.

Full integration guide with discovery patterns, traps, and per-primitive composition: [references/prompts-integration.md](references/prompts-integration.md).

## Self-evolution

When the agent improves a primitive, the workflow is:

1. Pattern observed across multiple sessions (L3 stability budget; rapid changes destabilize the system)
2. Captured in conversation log (Stop hook — automatic via P1)
3. Crystallized in AGENTS.md (one PR, deliberate)
4. Enforced in `.control/policy.yaml` if mechanically gateable (one PR, deliberate)
5. Doctor extended to check the new rule (one PR, deliberate)
6. Future agents inherit the improvement

This is the f₃ dynamics function at L3 of the RCS hierarchy. See [references/primitives.md](references/primitives.md) for the formal stability constraint.

## See also

- [references/primitives.md](references/primitives.md) — full P1–P20 reference with reflexive triggers
- [references/primer-rules.md](references/primer-rules.md) — the operating rule for each primitive, as an agent applies it (`bstack primitive <Pn>`)
- [references/primer-chain.md](references/primer-chain.md) — which primer files each harness loads, and the size each keeps
- [references/ai-native-sdlc.md](references/ai-native-sdlc.md) — the AI-native SDLC playbook's twelve plays mapped onto the primitives, with the mechanisms and templates that hold them
- [references/orchestrator-tick.md](references/orchestrator-tick.md) — the shared base protocol every standing orchestrator runs (tick contract, tiers, census, close-out, guards, backlog); each orchestrator adds a per-repo overlay
- [references/prompts-integration.md](references/prompts-integration.md) — when/how to leverage the broomva.tech prompts library (5-step auto-tracing mandate, discovery, common traps)
- [references/skills-roster.md](references/skills-roster.md) — all 30 skills with install commands
- [references/stack-architecture.md](references/stack-architecture.md) — layer dependency diagram
- [references/quickstart.md](references/quickstart.md) — 5-minute install walkthrough
- [bstack-upgrade/SKILL.md](bstack-upgrade/SKILL.md) — version-upgrade flow

## Verification contracts

`bstack verify <review-result|claim-review|measurement|capability-plan> <file|->`
checks a versioned record. Read [references/verification-contracts.md](references/verification-contracts.md)
before integrating it into an evaluator or planner: schema success is not a
subject verdict, proof of agent isolation or execution authority. Bootstrap
preserves existing schema copies; doctor diagnostics are advisory. The review
CLI checks findings, settling observations and score consistency before exit 0.
