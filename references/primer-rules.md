# Primitive operating rules

The full rule for each of the twenty primitives: what it is, how it runs, the invariant it holds, and when an agent applies it without being asked. A workspace primer (`AGENTS.md`) carries one table row per primitive; this file is what each row summarises.

Print one rule with `bstack primitive <Pn>` (or a short name, such as `bstack primitive snapshot`). `bstack primitive loop` prints how the primitives compose, and `bstack primitive precedence` the plugin-skill rule.

The design record for each primitive is in [primitives.md](primitives.md); the machine-readable registry is [primitives.yaml](primitives.yaml). These sections were part of `AGENTS.md.template` until 0.58.0, when the primer was cut to fit the harness size limits recorded in [primer-chain.md](primer-chain.md). They are as they stood there, apart from two references to "this file" that now name the primer.

## The rules

### P1 — Bridge: Conversation Bridge (Episodic Memory)

**What**: Every Claude Code session is automatically captured as a structured Obsidian doc with YAML frontmatter, tool calls, conversation threads, files touched, and wikilinks.

**How**: Stop hook → `conversation-bridge-hook.sh` → JSONL transcript parsed → written to `*/docs/conversations/` → symlinked into your Obsidian vault.

**Invariant**: Bridge stamp at `~/.cache/broomva-bridge-stamp` < 24h stale. If stale, the agent is silently amnesic — fix immediately.

### P2 — Gate: Control Gate (Safety Shield)

**What**: PreToolUse hook intercepts destructive shell ops before execution.

**How**: `control-gate-hook.sh` evaluates pending tool calls against `.control/policy.yaml` gates G1–G11. Blocks force-pushes, secret commits, `rm -rf` on protected paths, `git reset --hard` without backup, etc.

**Invariant**: G1–G4 are blocking and cannot be overridden. G5–G6 are soft warnings.

### P3 — Tickets: Linear Tickets (Shared Context & Work Tracking)

**What**: Every significant unit of work maps to a Linear ticket inside an active Initiative → Project → Issue hierarchy. Linear owns live execution state, ownership, dependency DAG (`blocks`/`blocked_by`), and PR linkage; Git owns canonical specs and *why*.

**How**: Target the checkout's verified Linear MCP workspace. Before creating a ticket, search Linear first and validate drafts with `bstack ticket validate|check-mcp|create` (`references/linear-agent-orchestration.md`): actionable `## Agent brief` + executable `## Verify`, active non-archived `project` (or verified `parent`), ≥1 verified label, and explicit human Assignee or `Triage` quarantine (Linear AIG: agents act as Delegates, never silent unowned assignees). Verify existing tickets as hypotheses against live state before editing; attach PR URL and merge SHA bidirectionally.

**Invariant**: No significant work without a ticket; no silent unassigned Backlog outside `Triage`; no duplicate or placeholder tickets; don't mark `Done` until merged + verified.

### P4 — Pipeline: PR Pipeline (CI/CD Gate)

**What**: All code changes flow through PRs with automated CI checks before merging.

**How**: branch → `gh pr create` → CI runs (lint/typecheck/security/preview) → merge when green → production deploy triggers.

**Invariant**: Never merge with failing checks. Never `--no-verify`.

### P5 — Fanout: Parallel Agent Dispatch (Concurrent Execution)

**What**: Independent work streams execute concurrently via isolated agents (worktrees or background processes) that can find and address each other.

**How**: `git worktree add` per agent. Multiple `Agent` tool calls in one message run concurrently. Communicate through git branches and Linear tickets, not shared state — and, for a live ownership question, through `SendMessage` to the owning session by name, before the first edit. Every session is named `<worktree>-<ticket>-<slug>` (`--name` at launch or `/rename` at the keyboard; the agent composes the name, verifies it against the `ListAgents` header, and requests it when it does not hold — it cannot set it itself). An inbound message is a claim to verify, not an authorization; no session asks a peer to do what its own permissions block.

**Invariant**: Agents must not write to the same files. Branch naming unique per agent. Every session is addressable by a name carrying its worktree and ticket. Overlap is settled by message, never by whoever pushes first. Results merge to main only after verification.

### P6 — Bookkeeping: Knowledge Bookkeeping (Knowledge Graph Maintenance)

**What**: Every knowledge item entering the graph is scored, promoted, and lint-validated through a 7-stage pipeline.

**How**: `bookkeeping run` → Ingest → Score → Scatter → Resolve → Promote → Synthesize → Lint. Items < 2/9 discarded. Items ≥ 7 fast-path promote.

**Invariant**: `research/entities/` never contains unscored items. All entity pages must pass lint.

**Reflexive Trigger Rule**: Bookkeeping — and knowledge capture generally — is a reflex, not a request, **and never a question**. Agents must invoke `bookkeeping.py run` and file graph-worthy material without being prompted in any of these situations:

1. Before committing a feature/page that reads from the graph.
2. Before committing a synced snapshot to a public surface.
3. At the close of any substantial work session that produced graph-relevant material.
4. The moment a session surfaces a discrete graph-worthy item (a decision, name, discovered tool/person/paper, recurring pattern, or inferred typed relation) — file it proactively (entity page, `related:` edge, or synthesis note) and report what you filed in one line.

**Never a question.** The interrogative form — *"do you want me to create an entry / file this into the knowledge graph?"* — is forbidden. Capture is the default action, not an opt-in the user approves; the agent files first and reports after (user vetoes after via `git revert`, never gates before). Deferring capture to a user yes/no is the **permission-to-document anti-pattern** — knowledge that waits for permission is knowledge lost. Capture stays bounded by the Nous gate (proactive ≠ indiscriminate).

**Retrieval discipline (`/kg` for discovery, never substrate grep).** Knowledge-graph *discovery* — "what do we know about X", "load context for X", finding the relevant entities before reasoning — goes through **`/kg load <topic>`** (add `--terms <synonyms>` for paraphrase/jargon topics); use `Read` only on a slug confirmed present in `docs/knowledge-index.md`. **Never** `find -name "$slug.md"` / `grep` / `cat` over `research/entities/` as a *discovery* mechanism: a guessed slug that doesn't exist returns nothing **silently** (a no-match is silent by default; often further masked by `2>/dev/null` / `if [ -n "$f" ]`), so the agent reasons over a *false-complete* context, and hand-picked slugs miss the relevant entities the catalog routing surfaces. This bans only *discovery* greps — `find`/`grep`/`cat` stay legitimate for operating on a **confirmed known file**, **tooling/skill internals** (the `/kg` loader's own body-grep, `bookkeeping` lint/index), and **bulk edits or counting** — just never as the step that decides what's relevant.

### P7 — Freshness: Skill Freshness Check (Stale-Install Detector)

**What**: Reports stale installed skills at SessionStart so they get refreshed before causing silent failures.

**How**: SessionStart hook → `skill-freshness-hook.sh` checks the timestamp of `~/.config/broomva/p7/last-skill-update-check`. If ≥ 7 days old, prints a one-line nudge. Always exits 0.

**Invariant**: Hook always exits 0. Threshold via `BROOMVA_P7_THRESHOLD_DAYS` env var (default 7). Dismiss with `npx skills update -g` then `touch ~/.config/broomva/p7/last-skill-update-check`.

### P8 — Janitor: Branch + Worktree Janitor (Hygiene)

**What**: Detects merged branches (including squash-merged) and dead worktrees, removes them safely.

**How**: `make janitor` (wraps `scripts/branch-janitor.sh`). Squash-merge detection via `git commit-tree` synthetic + `git cherry`. Worktrees on dead branches pruned.

**Invariant**: Default `--dry-run` — pass `--apply` to actually delete. Never touches main/master/develop/HEAD/gh-pages or branches in `~/.config/broomva/p8-janitor/protected.txt`.

### P9 — Wait: Productive Wait (Wait-Optimizer / Event-Driven Wait Loop)

**What**: A wait optimizer. Convert any blocking external operation (PR CI, push-triggered deploys, builds, long-running indexing) into work on the next priority. PR CI is the canonical implementation; the primitive is broader.

**How (PR CI canonical)**: `python3 skills/p9/scripts/p9.py watch <pr> --background` spawns `gh pr checks --watch` via `run_in_background`. While watcher runs, agent pulls work via `p9 wait-queue pop`. On bg-task notification: `p9 status` then green → `p9 merge-ready` → metalayer authorizes; red → `p9 heal --classify`.

**How (non-PR waits — today: manual)**: For waits without PR (push-triggered deploys, external builds, long index ops), p9 doesn't track yet. Do *one* direct check on completion after kicking off next-priority work; never `sleep`.

**Invariant**: Never `sleep` on a blocking wait. Every failure produces (a) a `state.jsonl` event, (b) a Linear ticket, or (c) both — silent state drops are forbidden. Heal actions scoped to PR diff. Setpoints in `.control/policy.yaml` `ci_watch:` / `ci_heal:` blocks fail closed if missing.

**Reflexive Trigger Rule**: P9 is a reflex. Agents must apply *productive-wait discipline* without being prompted in any of these situations:

1. Immediately after `git push` opening/updating a PR — `p9 watch <pr> --background`.
2. After `git push` triggering a non-PR deploy — single direct check after next-priority work; never sleep.
3. Whenever tempted to `sleep` while a blocking operation runs — hard ban; pull from `p9 wait-queue pop`.
4. When red CI bg-task notification fires — `p9 heal --classify` first.
5. When `p9 status` reports `MERGE_READY` — invoke `p9 auto-merge` rather than `gh pr merge` directly.

### P10 — Hygiene: Worktree Hygiene Discipline (Clean-Tree Reset Point)

**What**: Reflexive discipline binding every agent to (a) make a deliberate worktree-or-not decision before writing the first file, (b) keep `git status` clean throughout the PR lifecycle, (c) run P8 janitor immediately after merge.

**How**: Reasoning-enforced rule, not a hook. P5 provides the *mechanism* (git worktrees); P10 provides the *discipline*.

**Invariant**: After every PR merge, both worktree (if any) and branch are gone. Before new substantial work, `git status` is clean (or explicitly noted).

**Reflexive Trigger Rule**: P10 is a reflex. Agents must apply the following without being prompted:

1. Before writing the first file of any new substantial work — decide worktree-or-not, state the choice.
2. Before pushing to remote — `git status` check; dirty WIP gets committed/stashed/extracted, never pushed past.
3. After PR merge — immediate `make janitor` (P8).
4. At SessionStart — audit `git worktree list` + `git branch`; clean orphans before new work.

### P11 — Empirical: Empirical Feedback Loop (Closed-Loop Validation)

**What**: Reflexive discipline binding every agent to *validate by interacting* with what they build — not just by reasoning + lint + CI exit codes. Multi-modal (logs, screenshots, video, audio), multi-level (smoke, unit, integration, regression, E2E, deploy verification).

**How**: Composition of existing tools and skills:
- Server logs → `run_in_background` tailing dev server output
- Browser E2E → `gstack` (fast headless) / `agent-browser`
- Visual diff → `before-and-after` skill
- Smoke / unit / integration / regression → project test runners + `qa` / `dogfood`
- Deploy verification → Vercel preview URL → screenshot via `gstack`

The agent picks the right subset, runs as parallel watchers, and **captures evidence**.

**Invariant**: Before claiming any work *complete*, the agent has interacted with the deployed/running version (or stated explicitly why interaction wasn't possible). The interaction is captured and surfaced in the response. *Reasoning isn't validation; interaction is.*

**Reflexive Trigger Rule**: P11 is a reflex. Agents must apply the following without being prompted:

1. Before writing the first file of substantial work — identify validation surfaces. State the validation plan as a contract.
2. During development of work touching a running process — keep at least one log-tail or watcher in `run_in_background`.
3. Before claiming complete — exercise the change end-to-end. Capture multi-modal evidence.
4. After deploy — capture deployed-state evidence. *Compile-time success is not deploy-time correctness.*
5. When CI or tests fail — capture full context first before attempting a fix.
6. At session end — produce a *dogfood receipt*.
7. **Dogfood Plan keyed to detected stack** — before substantive feature work, produce a Dogfood Plan (entry surface · driver · evidence · smoke · end-to-end · receipt anchor) in the response and PR body, citing the per-stack pattern from the bstack cookbook (Tauri+sidecar / Next.js / Expo RN / Rust CLI / REST API / MCP server). Interceptor is mandatory for visual deploy verification; gstack / cliclick / screencapture / curl+jq compose per stack. The plan anchors at `## Dogfood Plan (Stack: <pattern>)` in the workspace's AGENTS.md, or `docs/dogfood-plan.md`, or the PR body — `bstack doctor` §13 looks for any of the three.

### P12 — Persist: Persistent Loop Discipline (Cross-Context Restart Loop)

**What**: Reflexive discipline binding every agent to *restart the context window when it rots*, while preserving state in the filesystem. Work that must outlive one session needs state that survives the conversation.

**How**: `python3 skills/persist/scripts/persist.py iterate <PROMPT.md>` substrate. Each iteration spawns a fresh agent context; state persists in PROMPT.md + git tree + state.jsonl. Validation backpressure from compilers/tests/linters, not model self-grading.

**Invariant**: state lives in the filesystem. Each iteration is a fresh subprocess. Budget: default 50 iterations / 14400s wall-clock.

**Reflexive Trigger Rule**: P12 is a reflex. Apply without being prompted:

1. Before starting work that must outlive this session — write PROMPT.md. Call `persist iterate` when it should run unattended (an overnight run); when it is paused for a later session, leave PROMPT.md for the session that resumes it.
2. When the same fix has been attempted ≥3 times without convergence — stop in-context; spawn fresh persist loop.
3. When orchestrating long-horizon work — default to persist + periodic checkpoints; compose with P5 worktrees.
4. When the user says "run this in the background for an hour" — that's persist territory.

### P13 — Dream: Dream Cycle Discipline (Tier-Crossing Consolidation)

**What**: Reflexive discipline binding every agent to apply the **5-phase dream shape** (*gather → replay → prune → consolidate → index*) for any consolidation that crosses a cadence-tier boundary. Closes the *shadow dream* corruption mode.

**How**: Reasoning-enforced. Composes with P6 (`bookkeeping replay` is the canonical reference instance) and future Life primitives (askesis T1→T2, anamnesis T2→T3, when shipped).

**Invariant**: any consolidation that crosses a cadence-tier boundary MUST replay against a frozen substrate before committing. Without replay, dense lower-tier signal corrupts sparse upper-tier rules.

**Reflexive Trigger Rule**: P13 is a reflex. Apply without being prompted:

1. Before any consolidation that promotes lower-tier signal to upper-tier rules — verify the consolidation primitive has a replay phase.
2. For knowledge-graph promotion — use `bookkeeping replay` (not `bookkeeping run`) for substantial promotion runs.
3. For governance changes (L3 tier) — every PR is a dream cycle: gather (PR description), replay (worktree + CI + doctor), prune (CI failures), consolidate (squash merge), index (commit history).
4. When designing a NEW consolidation primitive — implement the 5-phase shape from day 1; don't ship shadow-dream form.
5. When you observe a new dream instance shipping — record it for the rule-of-three counter.

The morpheus crate (shared abstraction across implementations) is deferred per rule-of-three until ≥2 dream instances ship beyond P6.

### P14 — Dep-Chain: Dependency-Chain Reasoning Discipline

**What**: Reflexive discipline binding every agent to *explicitly enumerate dependencies* before any substantive write. Closes the "think deeply" ritual failure mode — the phrase recurs without producing concrete behavior change.

**How**: Before any code/doc edit that affects >1 file or any public surface, the agent surfaces:

- **Upstream**: files, functions, types, contracts, deployed state this write depends on
- **Downstream**: consumers, tests, CI gates, docs, in-flight PRs depending on this

The enumeration is concrete (file paths, function names, contract identifiers) and lives in the response, PR body, or commit message — never the agent's head.

**Invariant**: When the user prompt contains phrases like "think deeply through chain of dependencies", "follow best practices", "consider the implications", the agent's response MUST include a concrete dep-chain block. Phrase acknowledgement without the block is ritual.

**Reflexive Trigger Rule**: P14 is a reflex. Apply without being prompted:

1. Before any write to a file that exports a public API — enumerate downstream callers.
2. Before any refactor — enumerate both directions.
3. Before any cross-project change — enumerate which other projects depend on the touched surface.
4. When user prompt contains a "think deeply"-class phrase — produce the dep-chain block, not the acknowledgement.

### P15 — Snapshot: State-Snapshot Before Action

**What**: Reflexive discipline binding every plan to a *fresh state snapshot* of the workspace — and of the fleet around it. Closes the "help me understand where we stand" failure mode (agents report last-seen state instead of current state) and the single-session failure mode (a snapshot that sees its own worktree while other agents hold branches beside it).

**How**: Before any plan or significant action, the agent surfaces:

- `git status` + branch + ahead/behind vs `origin/<base>` after a fetch (never the local base checkout, which may be stale)
- In-flight PRs (`gh pr list --json number,title,headRefName,state`)
- Linear ticket state for the current work unit
- Bookkeeping / bridge freshness (cache stamps, last pipeline run)
- Last deploy state (relevant project's preview/production URL + commit)
- Own identity: session name (the `ListAgents` header), worktree, branch, ticket
- The fleet: every worktree with branch + HEAD (`git worktree list --porcelain`) joined to open PRs; every peer session with busy/idle state (`ListAgents` — no working-directory column, so the name is the only join to a worktree); the shared root workspace (bare repo, shared stash, shared `.git/config`)
- The overlap: the paths the plan will touch, intersected with `git diff --name-only origin/<base>...<branch>` for every in-flight branch — an ownership question that precedes the scope lock

The snapshot is *part of* the planning response — not deferred to a follow-up call.

**Invariant**: A plan built on stale state fails silently — re-solves solved problems, conflicts with parallel work, misses in-flight PRs. A snapshot that cannot see the other writers is not a snapshot. P15 makes state-checking a cheap reflex, not a request the user has to make.

**Reflexive Trigger Rule**: P15 is a reflex. Apply without being prompted:

1. At session start when reviewing prior context.
2. Before any plan that touches multiple files or cross-project surfaces.
3. When the user asks "where are we" / "what's left" / "is everything committed" — the answer is the snapshot, not a recollection.
4. After any long-running background operation completes — re-snapshot before next plan.
5. Before every scope lock in an unattended loop — re-read the fleet (worktrees, peers, overlap), because the other loops moved while you worked.

### P16 — Crystallize: Crystallization Discipline (the Bstack Engine)

**What**: Meta-primitive — the rule-of-three loop that produces every other primitive. When a pattern recurs ≥3 times across sessions, propose promotion to skill / SKILL.md / AGENTS.md section / `.control/policy.yaml` gate.

**How**: Four gate conditions for promotion:

1. ≥3 distinct instances of the pattern (logged with citations)
2. Concrete mechanism (not just a description)
3. Stated invariant (machine-checkable)
4. Stated failure mode (what goes wrong without it)

Candidates live in `research/entities/pattern/bstack-engine.md` (or equivalent ledger). Promotion is deliberate — L3 stability budget (λ₃ ≈ 0.006) constrains how rapidly governance changes.

**Invariant**: The crystallization loop runs inside the workspace, not in the user's head. Patterns that recur without being named are technical debt at the governance layer.

**Reflexive Trigger Rule**: P16 is a reflex. Apply without being prompted:

1. When you observe the same instruction repeated across ≥3 sessions — log it as a candidate.
2. When a user prompt phrase recurs without producing concrete behavior change — flag as ritual; queue for promotion or carve-out.
3. At session end — survey what was learned; promote candidates with all four gates passing.
4. Before adding any new primitive — verify all four gates, not three.

### P17 — Lens: Lens-Routed Request Articulation (`role/x`)

**What**: Reflexive discipline routing every substantive user input through a typed lens (`role/x` intake). Replaces "act as X" persona prompting (debunked: MMLU drops 71.6% → 66.3% with naive personas) with substantive context loading.

**How**: Lens registry at `roles/<name>.md`. Score signals (paths + prompt keywords + branch + Linear labels) against lens triggers; threshold ≥2 selects. Load substantive context (files, conventions, domain checklist via `extends:` chain). Decide mode: `augment` (default, silent), `rewrite` (surfaced), `decompose` (P5 fan-out, user-approved).

**Invariant**: No `act as X` persona rewrites. Lenses load substantive context only. Lens selection is logged. Mode decision is surfaced unless `augment`.

**Reflexive Trigger Rule**: P17 is a reflex. Apply without being prompted:

1. On every substantive user input — score lens triggers, log the selection (even if `augment`).
2. When user input matches `decompose` criteria — surface composition tree, request approval before P5 dispatch.
3. When lens has `status: candidate` — track outcome to feed rule-of-three promotion.

### P18 — Audience: Format-Follows-Audience Discipline

**What**: Reflexive discipline binding format choice to audience:

- **Agent-readable** (LLM, system-prompt loaded, in-repo reference) → **markdown**
- **Human-readable** (decisions, review, exploration, sharing) → **HTML**
- **Both** (README, CHANGELOG, GitHub-browseable) → markdown (GitHub renders)
- **Throwaway interactive UI** → HTML

**How**: Path conventions for substantive deliverables:

- Specs/plans/ADRs/designs → `docs/{specs,plans,adrs,designs}/<topic>.html`
- PR explainers for substantive PRs → `docs/pr-explainers/PR-<n>.html`
- Knowledge graph entities (LLM-loaded) → `research/entities/{type}/{slug}.md`
- README/CHANGELOG/SKILL.md → markdown

**Anti-patterns**: ASCII pseudo-diagrams, unicode-color approximations, >100-line markdown specs without HTML companion.

**Invariant**: Format follows audience, not habit. Markdown's expressiveness ceiling means humans bounce off agent-produced specs at ~100 lines; HTML's information density (tables, SVG, CSS, interactivity) carries the load. The 2-4× HTML generation cost is paid only on artifacts a human will actually read.

**Reflexive Trigger Rule**: P18 is a reflex. Apply without being prompted:

1. Before producing a spec/plan/ADR/design — default HTML.
2. Before a substantive PR description (>200 LOC OR public API OR multi-file) — produce an HTML PR-explainer at `docs/pr-explainers/PR-<n>.html`.
3. Before a report/retrospective/research synthesis for human consumption — HTML with embedded SVG diagrams.
4. When tempted to ASCII-diagram in markdown — STOP. SVG inside HTML is the correct primitive.
5. When editing `SKILL.md` / `AGENTS.md` / `CLAUDE.md` / `README.md` / `CHANGELOG.md` / entity pages — markdown is correct (LLM-loaded surfaces).
6. When user asks for "a doc explaining X" — apply the audience test, don't default to markdown.

### P19 — Orchestrate: Orchestration-Mechanism Selection Discipline

**What**: Names the autonomous-continuation family (seven mechanisms across the 2×2×2 cube: `/goal` | Wait (P9) | `/loop` | Persist (P12) | Fanout (P5) | `bstack wave` | `bstack fleet`) and the selection discipline. Picks the right mechanism for the work shape; composes dynamically; never returns control mid-arc when a mechanism would keep it closed.

**How**: At pre-flight of substantive autonomous work, apply the **2×2×2 mechanism cube**. Three axes: session-scope (within/across), trigger-source (external-event/internal-condition), agent-count (N=1/N>1).

**N=1 plane** (single-agent work):

|  | Within session | Across sessions |
|---|---|---|
| **External trigger** (event-driven) | **Wait (P9)** `p9 watch --background` (CI/deploy/build blocking) | **Persist (P12)** `persist iterate PROMPT.md` (work that outlives the session) |
| **Internal trigger** (condition or time) | **`/goal <condition>`** (Haiku evaluator per turn) | **`/loop <interval>`** (Claude Code time-trigger) |

**N>1 plane** (parallel-agent work):

|  | Within session | Across sessions |
|---|---|---|
| **External trigger** (event-driven) | **Fanout (P5)** — multiple `Agent` tool calls in one message; each isolated context | **`bstack wave dispatch <plan...>`** — one `claude --bg` per plan, **worktree per plan**, JSONL state in `~/.cache/bstack/wave/<id>/` · **`bstack fleet up <roster>`** — N coordinating peers in **one shared worktree**, per-peer briefs + state in `~/.cache/bstack/fleet/<id>/` |
| **Internal trigger** (condition or time) | Fanout (P5) + `/goal` per agent (rare; expensive) | (speculative — multiple `persist iterate` loops on a `/loop` interval) |

Decision logic:

1. Verifiable end state + bounded session + condition fits 4000 chars → `/goal <pipeline-completion-condition>`
2. External completion event blocking (CI, deploy, build) → Wait (P9) `p9 watch --background` + drain wait-queue
3. Time-triggered recurring routine → `/loop <interval> <slash-command>`
4. Cross-session required, or a fresh-context restart after ≥3 non-converging attempts (P12 trigger 2) → Persist (P12) `persist iterate PROMPT.md` with budget
5. Independent in-session subtasks with no shared mutable writes → Fanout (P5) — multiple `Agent` calls in one message
6. N independent plan files for cross-session parallel fan-out (spec sub-phases, multi-crate work) → `bstack wave dispatch <plan...>` — atomic validate + worktree per plan
7. **Inside the N>1 × across-session × external-trigger cell, the tiebreak is the worktree axis**: each peer needs its own branch and worktree → `bstack wave dispatch <plan...>`; peers coordinate in ONE worktree (parallel PR sweep, several ready tickets, a fixer beside an adversarial reviewer) → `bstack fleet up <roster>` — atomic roster validation, a durable brief per peer, pid-keyed liveness, teardown that never deletes the only record of an unreclaimed fleet. Independent *in-session* subtasks stay at rule 5 (Fanout (P5) `Agent` calls).

Compositions are dynamic: Persist iterations can invoke `/goal` for sub-tasks; `/goal` sessions fire Wait (P9) watchers when CI is blocking; `/loop` schedules can spawn Persist for the long-horizon piece; `bstack wave` and `bstack fleet` are the across-session siblings of Fanout (P5) — escalate when parallel work doesn't fit one in-session message-fan-out, then pick between them on the worktree axis. Both spawn through `scripts/peer.py`: the Fanout (P5) name grammar, the two unattended-spawn flags, liveness keyed on `pid`.

**Invariant**: No autonomous-continuation work without (a) an explicit mechanism choice surfaced in the response, and (b) a one-line justification matched to a cell of the 2×2×2 cube. Returning control mid-arc when a mechanism would keep it closed is the failure mode P19 prevents.

**Reflexive Trigger Rule**: P19 is a reflex. Apply without being prompted:

1. Pre-flight of substantive autonomous work — state chosen mechanism + cite cube cell (session-scope × trigger-source × agent-count).
2. Before returning control mid-arc — verify no mechanism would keep the arc closed.
3. At mechanism boundary crossings (an in-session goal turns out to need more than one session, in-session N>1 work needs across-session fan-out) — explicit transition, not drift.
4. When composing mechanisms — surface the composition tree, don't compose silently.
5. Tempted to type "continue please" or wait for user prompts — STOP. That's the ritual P19 makes impossible.

### P20 — Cross-Review: Cross-Model Adversarial Review Gate

**What**: Names the rule that *the writer cannot be the final judge*. Before substantive PRs merge, fire a cross-model adversarial gate. Single-model planning + implementing + reviewing reproduces the model's systematic biases — what cross-model-agents research calls *slop* (over-engineered abstractions, unnecessary wrappers, template-paste patterns).

**How**: Three strata, ordered by strength:

| Strata | Mechanism (P20 v2.1 Live default; legacy v1 fallback in parentheses) | When |
|---|---|---|
| **A** Cross-vendor (OpenAI) | Blinded OpenAI / Codex evaluator reading the Neutral Review Packet (`p20-review-prompt.v2.1.md`) | Default panel lane A |
| **B** Independent evaluator (Anthropic) | Blinded Anthropic / Claude fresh-context evaluator (v1 fallback: same-model fresh `Agent` subagent under devil's-advocate brief) | Default panel lane B (always available) |
| **C** Independent evaluator (Google / composed) | Blinded Google / Gemini evaluator (v1 fallback: composed adversarial skills) | Default panel lane C (3-vendor majority quorum `2/3`) |

Scoring & Verdict (**P20 v2.1 Live**, cut over 2026-12-04): build a verified Neutral Review Packet (`p20_v2_verify.py packet`), dispatch blinded cross-vendor strata (A OpenAI, B Anthropic, C Google) with `p20-review-prompt.v2.1.md`, and run `p20_v2_verify.py decide --policy majority` to derive the 5-axis profile (`/15`), enforce `majority` quorum with reproduced-`BLOCKER` bypass, post the live `P20-VERDICT: APPROVE|REVISE|STRUCTURAL score=N/15 ... v=2.1` comment read natively by `p9`, and log daily telemetry (`daily-digest`). Legacy v1 (`PASS ≥7/10` + `round-budget.sh`) stays accepted for backward compatibility. Implementation: `broomva/cross-review` skill. The gate fires *before* P4 auto-merge — not after merge as code review.

**Invariant**: Substantive PRs (>200 LOC OR public API change OR multi-file OR governance-class) cannot merge without an independent P20 v2.1 `APPROVE` (or legacy v1 `PASS ≥7/10`) bound to the reviewed SHA (packet digest verified by `p20_v2_verify.py`; marker, SHA, score floor `>= 10/15`, and governance strata enforced by `p9`). Self-review by the writing model is forbidden as the *sole* verdict.

**Reflexive Trigger Rule**: P20 is a reflex. Apply without being prompted:

1. Before pushing substantive PRs — fire the P20 v2.1 3-vendor gate (Strata A/B/C majority `2/3`, or legacy v1 fallback). Score + verdict precede merge.
2. When verdict is `REVISE`/`STRUCTURAL` (or legacy v1 `<7/10`) — fix → re-verify, record the round with `cross-review round record-round`, and ask `cross-review round budget` before starting another. When the budget refuses, it prints why: follow the cross-review skill for the status it returned. It is never a request to the owner for permission to run more rounds.
3. When the writer is the only model in the loop — STOP. Strata B at minimum is mandatory.
4. When tempted to skip P20 because "small PR" — threshold is *substantive* (>200 LOC OR public API OR multi-file OR governance). Trivial (typo, single-file doc) exempt.
5. P20 sits between Empirical (P11) validation and Pipeline (P4) auto-merge — does not replace either.

## Why enforcement strength varies

The primer's Development Philosophy table names the primitive behind each principle. **Enforcement strength varies by principle, and that is the point.** P14/P15 are *hard predicates* — a checker reads the response for a dependency enumeration / state snapshot. P20 is an *independent-judgment* gate that blocks a merge below threshold. Both beat prose, because in neither case is the agent the one grading itself — but only the first kind is a literal yes/no predicate. The goal is to push each principle as far down the gradient toward a hard predicate as it will go.

The governance stack, from invariants to setpoints:

```
CLAUDE.md            ← imports AGENTS.md; adds what applies to Claude Code alone
AGENTS.md            ← the primer: principles, the primitives table, conventions
.control/policy.yaml ← setpoints, gates, profiles (machine-readable)
```

## How the primitives compose

These twenty primitives compose into the full autonomous development loop:

```
User intent → Lens (P17) intake → Snapshot (P15) → Orchestrate (P19) mechanism choice → Tickets (P3) → Fanout (P5) dispatch
  → Prior context via Bridge (P1) [+ Freshness (P7)] [+ Hygiene (P10) audit]
  → Gate (P2) active
  → Dep-Chain (P14) trace → Hygiene (P10) worktree decision → Empirical (P11) validation plan
  → IF long-horizon (per Orchestrate (P19)) → Persist (P12) loop with PROMPT.md + budget
  → Code written + Empirical (P11) parallel watchers → PR via Pipeline (P4)
  → Wait (P9) CI watch + heal loop
  → Empirical (P11) deploy verification (preview URL, screenshots, browser session)
  → Cross-Review (P20) gate (P20 v2.1 `APPROVE >= 10/15` across blinded Strata A/B/C, or legacy v1 `PASS >= 7/10`) → if pass, Pipeline (P4) auto-merge eligible
  → Merge → Hygiene (P10) post-merge cleanup via Janitor (P8) → Deploy
  → Dream (P13) for any consolidation (Bookkeeping (P6) replay first)
  → Empirical (P11) dogfood receipt → Session captured via Bridge (P1) → Knowledge via Bookkeeping (P6)
  → Audience (P18) check: spec/plan/report → HTML; .md/SKILL.md/CHANGELOG → markdown
  → Crystallize (P16) gate: did this session produce a new ≥3-instance pattern? → propose primitive
  → System improved (EGRI)
```

## Plugin Skill Precedence

Plugin skills (`superpowers:*`, `pr-review-toolkit:*`, `codex:*`, etc.) are **subordinate to bstack primitives**. Where they conflict, bstack wins. This is encoded in `superpowers:using-superpowers` itself: *"User's explicit instructions … highest priority. … If CLAUDE.md says X and a skill says Y, follow the user's instructions."* The workspace primer (`CLAUDE.md`, which imports `AGENTS.md`) *is* that explicit instruction.

The most common collision: plugin skills that mandate user interaction before action — most notably `superpowers:brainstorming` (discovery interview), `superpowers:writing-plans` ("plan before touching code" even when the task is mechanical), and the meta-rule that prompts the agent to invoke a skill "even if 1% might apply." The bstack answer is **context-first, user-extract last**:

1. Before any "interview-the-user" plugin skill fires, apply **Dep-Chain (P14)** + **Snapshot (P15)** over:
   - Workspace memory files (auto-memory directory; persona, project state, feedback)
   - `research/entities/{concept,pattern,tool,person,project}/` — knowledge graph (`/kg load <topic>` before asking)
   - `docs/` (per-project) — architecture, specs, plans, conversations
   - Task-mentioned files (CV, spec, ticket body, PR diff)
2. Synthesize what's already known from those sources.
3. **Ask the user only for irreducible residuals** — facts that genuinely cannot be derived from disk.
4. If steps 1–2 fully determine the task, the plugin interview is skipped. Proceed to execution.

### What this kills

The "form-fill ritual" — agent receives an application/CV/intake form, opens with a numbered table of N+ questions about facts that live in workspace memory + knowledge graph + project docs. The workspace's curated context exists precisely to remove ask-the-user-for-context loops; plugin skills that re-introduce those loops are violating the substrate's intent, not augmenting it.

### What this keeps

The disciplines plugin skills bring that DON'T conflict with bstack:

- `superpowers:test-driven-development` — TDD execution discipline
- `superpowers:verification-before-completion` — pairs with Empirical (P11)
- `superpowers:systematic-debugging` — diagnostic flow before proposing fixes
- `superpowers:requesting-code-review` — two-stage review pattern (spec-compliance + code-quality)
- `superpowers:executing-plans`, `subagent-driven-development`, `dispatching-parallel-agents` — subagent dispatch substrate
- `superpowers:using-git-worktrees` — composes with Hygiene (P10)
- `superpowers:finishing-a-development-branch` — composes with `/ship`
- `pr-review-toolkit:*`, `codex:*` — orthogonal toolkits

These run as before. The precedence rule is targeted at *plugin-skill rituals that ask before reading* — nothing else.

### Why this isn't a new primitive

Dep-Chain (P14) + Snapshot (P15) already define the required behavior — context-load before action. This section makes their precedence over plugin-skill rituals explicit but adds no new mechanism. The L3 stability budget favors clarifying existing rules over adding new ones.

## Substrate Surfaces

### Federation (v0.18.0 — Phase 8)

`bstack workspace` is a substrate surface that maintains an **opt-in**
host-level registry of bstack-governed workspaces at
`~/.broomva/global/registry.yaml`. Federation is **read-only aggregation** —
each workspace remains the source of truth for its own state. The registry
is the index `bstack status --aggregate` walks to surface the composite
health of every registered workspace on this host.

Federation is **not a new primitive** (no P21). It composes existing
primitives: Snapshot (P15) emits the per-workspace audit signal that the
aggregate rollup reads; Bookkeeping (P6) and the multi-layer composite-ω
(v0.16.0 §19) feed the per-workspace verdict. The registry is the spine
that lets a developer see all bstack workspaces at once without inventing
a new control loop.

Registering is opt-in and idempotent:

```bash
bstack workspace register             # registers $PWD (name = basename)
bstack workspace register --tag client-x --tag primary
bstack workspace list --json          # machine-readable for scripts
bstack workspace info                 # is this workspace registered?
bstack workspace deregister --name X  # remove an entry
```

Doctor §20 reports federation health (informational unless the registry
file is corrupted with `schema_version != 1`).

## Self-Improvement (EGRI Integration)

bstack supports EGRI (Evaluator-Governed Recursive Improvement):

- **Mutable artifact**: Agent behavior (conversation patterns, tool selection, code quality)
- **Immutable evaluator**: `bstack doctor` + `make control-audit`
- **Promotion policy**: Improvements that pass all gates get incorporated into AGENTS.md/policy.yaml
- **Rollback**: Git history is the safety net

When an agent discovers a better pattern:

1. Validate it works (run harness commands)
2. Document in conversation log (automatic via hook)
3. If significant, propose update to AGENTS.md or `.control/policy.yaml`
4. Future agents inherit the improvement

The L3 stability budget (λ₃ ≈ 0.006) constrains how rapidly governance can change. Observe patterns across multiple sessions before crystallizing rules.

## Maintaining the primer

When a primitive is added (P-N+1), change each of these together, then run `bstack doctor`:

1. The count sentence ("Twenty irreducible building blocks"), the table row and the **Short-name index** entry in `assets/templates/AGENTS.md.template`.
2. The rule section in this file and the composition loop above.
3. `references/primitives.md`, `references/primitives.yaml` and the hard-coded range and count in `scripts/doctor.sh`.
4. `SKILL.md`, which states the count in its description.

`tests/template_lockstep.test.sh` checks the counts against each other, and `tests/primer-chain.test.sh` checks that the rendered primer still fits every harness limit.

> **Naming note.** Skill repo names are stable and don't always match primitive numbers. P6's skill repo is `broomva/bookkeeping` (named for the function). P9's skill repo is `broomva/p9` — name matches primitive number. Renaming any skill repo would break every `npx skills add` install, so when a skill repo carries a number, the primitive numbering commits to keeping it stable.
