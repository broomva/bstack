# bstack — The Broomva Stack

**A portable harness metalayer for AI-native development.** Twenty irreducible primitives plus a curated agent-skill roster that turn any agent-driven workspace into a self-operating system.

Clone bstack and run bootstrap to set up its CLI, workspace governance, and hooks.
[Skills 1.5.18](https://github.com/vercel-labs/skills/issues/1523) fixed the
Git-based copy of supporting files for remote root-level skills.
`skills add broomva/bstack` is unsupported for workspace setup because
copying files leaves the CLI and hooks unconfigured.

```bash
git clone https://github.com/broomva/bstack.git
cd bstack
export PATH="$PWD/bin:$PATH"
bstack bootstrap              # scaffolds governance + wires hooks + installs the skill roster
```

Keep the clone and add its absolute `bin` directory to the PATH used by your harness on each machine. Project hook launchers call `bstack hook` through that PATH.

`bstack bootstrap` installs the companion-skill roster from the **broomva/skills monorepo** — `npx skills@latest add broomva/skills --skill <name>` per entry (see `references/companion-skills.yaml`). Works with Claude Code, Codex, Gemini CLI, OpenCode, and the [50+ agent CLIs the skills ecosystem supports](https://github.com/vercel-labs/skills).

> Install or refresh the standalone primer with `npx skills@latest add broomva/skills --skill bstack`.

### Claude Code and Codex plugins

The repo is also a Claude Code plugin marketplace (`bstack`) with two plugins:

```bash
/plugin marketplace add broomva/bstack
/plugin install bstack@bstack          # P1–P20 hooks + CLI (installed disabled; `claude plugin enable bstack@bstack`)
/plugin install bstack-skills@bstack   # the primer + every required roster skill, from broomva/skills
```

Codex reads `.agents/plugins/marketplace.json`, which offers `bstack-skills` only (the hooks plugin is Claude Code specific):

```bash
codex plugin marketplace add broomva/bstack
codex plugin add bstack-skills@bstack
```

`bstack-skills` follows broomva/skills `main`. For the rest of the monorepo, add its own marketplace with `/plugin marketplace add broomva/skills` or `codex plugin marketplace add broomva/skills` (one plugin per category, plus `broomva-skills` with every skill). The plugins do not run `bstack bootstrap`; workspace governance still comes from the clone.

If you already ran `bstack bootstrap`, you have these skills under `~/.claude/skills`, so `bstack-skills` would load them a second time. Bootstrap also hand-wires the hooks unless it finds the plugin as `bstack@skills-dir`. Enabling `bstack@bstack` on top of a bootstrapped workspace fires those hooks twice (BRO-1929), so pick one install path.

## The twenty primitives

Each primitive closes one specific failure mode that drifts into entropy in unsupervised agent sessions.

| # | Primitive | Closes |
|---|---|---|
| **P1** | Conversation Bridge | session amnesia |
| **P2** | Control Gate | destructive ops the model didn't authorize |
| **P3** | Linear Tickets | invisible work |
| **P4** | PR Pipeline | merging unreviewed code |
| **P5** | Parallel Agents | sequential bottleneck on independent tasks |
| **P6** | Knowledge Bookkeeping | knowledge graph rot |
| **P7** | Skill Freshness Check | silent rot of `npx skills add` snapshots |
| **P8** | Branch + Worktree Janitor | squash-merged branches and dead worktrees accumulating |
| **P9** | Productive Wait (`broomva/p9` skill) | sleep-on-wait dead time (CI, deploys, builds — PR CI is the canonical case) |
| **P10** | Worktree Hygiene Discipline | dirty trees and orphan worktrees compounding across sessions |
| **P11** | Empirical Feedback Loop | shipping code that compiles but doesn't actually work when exercised |
| **P12** | Persistent Loop Discipline (`broomva/persist` skill) | long-horizon work decaying as the context window rots |
| **P13** | Dream Cycle Discipline | tier-crossing consolidation corrupting upper-tier rules without replay (the *shadow dream* failure mode) |
| **P14** | Dependency-Chain Reasoning Discipline | "think deeply through chain of dependencies" becoming ritual without concrete upstream/downstream enumeration |
| **P15** | State-Snapshot Before Action | plans built on stale state (uncommitted work, in-flight PRs, stale deploys) |
| **P16** | Crystallization Discipline (the Bstack Engine) | recurring valuable patterns living only in the user's head, never promoted to infrastructure |
| **P17** | Lens-Routed Request Articulation (`broomva/role-x` skill) | flat-dispatch fan-out failing to load the domain context that shapes the correct quality bar |
| **P18** | Format-Follows-Audience Discipline | markdown-by-default regardless of audience; specs nobody reads; ASCII pseudo-diagrams where SVG-in-HTML belongs |
| **P19** | Orchestration-Mechanism Selection Discipline | implicit between-reflex handoffs ("continue please"); wrong mechanism for the work shape |
| **P20** | Cross-Model Adversarial Review Gate (`broomva/cross-review` skill) | same-model echo chamber; writer self-validates own work; AI slop merged with no independent evaluator |

Full reference with invariants and cohesion narrative: **[references/primitives.md](references/primitives.md)**. The operating rule an agent follows for each primitive, with its reflexive triggers, is in **[references/primer-rules.md](references/primer-rules.md)** (`bstack primitive <Pn>` prints one).

The majority of primitives (P6, P9–P20) are *reasoning-enforced* — they bind every agent through reflexive trigger rules in `AGENTS.md` rather than through hooks. The mechanism-enforced primitives (P1, P2, P4, P5, P7, P8) run through hooks, scripts, or CI gates.

## Companion-skill roster

`bstack bootstrap` installs the companion skills from the **[broomva/skills](https://github.com/broomva/skills)** monorepo — `npx skills add broomva/skills --skill <name>` per entry. The authoritative, machine-readable list is [`references/companion-skills.yaml`](references/companion-skills.yaml).

| Layer | Representative skills | Purpose |
|-------|--------|---------|
| **Foundation** | `agentic-control-kernel`, `harness-engineering-playbook`, `p9`, `cross-review` | Safety shields, governance, deterministic workflow, CI watcher, adversarial review |
| **Memory & Knowledge** | `kg`, `bookkeeping`, `prompt-library` | Knowledge-graph loader, bookkeeping pipeline, persistent context |
| **Orchestration** | `autonomous`, `persist`, `role-x`, `dogfood` | Full-discipline mode, cross-context loops, lens routing, empirical validation |
| **Research & Intelligence** | `deep-dive-research-orchestrator`, `social-intelligence`, `skills-catalog` | Multi-dimensional research, engagement loop, skills inventory |
| **Design** | `arcan-glass`, `design-engineering`, `brand-icons` | Design system, design-engineering, brand assets |
| **Strategy & Finance** | `pre-mortem`, `decision-log`, `finance-substrate`, `investment-management` | Decision intelligence, Colombian tax substrate, portfolio tooling |

> Every skill installs from the monorepo: `npx skills add broomva/skills --skill <name>`. The standalone `broomva/<name>` repos were consolidated into the monorepo (BRO-1561) — those install commands no longer resolve.

## Commands

Once installed, the skill exposes these commands:

**Lifecycle**
- **`bootstrap`** — install all 30 skills + scaffold governance (CLAUDE.md, AGENTS.md, `.control/policy.yaml`) + wire hooks + run doctor
- **`doctor`** — verify primitive contract compliance (always exits 0 by default; `--strict` for CI)
- **`repair`** — apply targeted fixes for gaps the doctor surfaces
- **`status`** — show installed-vs-missing skills + harness health
- **`validate`** — check skill SKILL.md frontmatter health
- **`revamp`** — full reconfiguration: force-reinstall + rewire + re-doctor

**Orchestration & observability**
- **`wave`** — Orchestrate (P19) parallel sub-phase dispatch: one background agent + worktree per plan file
- **`fleet`** — Orchestrate (P19) fleet dispatch: N coordinating peers in **one shared** worktree, from a roster (`up` / `status` / `list` / `down`). Routing: own branch per peer → `wave`; peers coordinate in one worktree → `fleet`
- **`crystallize`** — Crystallize (P16) rule-of-three candidate detector over conversation logs
- **`metrics`** — setpoint measurement pipeline (collect / observe)
- **`skills`** — companion-skill roster manager (install / status / list)
- **`bench`** — Empirical (P11) skill-evolution benchmark: two-phase cold→warm runs with pluggable LLM providers (OpenAI-compatible; Databricks Gateway built in). See [references/provider-standards.md](references/provider-standards.md).

## Governance & stability

bstack's governance layer (`CLAUDE.md` + `AGENTS.md` + `.control/policy.yaml`) is the **Level 3 controller** in a [Recursive Controlled Systems hierarchy](https://broomva.tech/writing/recursive-controlled-systems) with formal stability proofs. The L3 stability margin is narrow on purpose — governance changes consume budget, so the contract evolves slowly and deliberately.

| Level | System | Controller | Stability λ |
|---|---|---|---|
| L0 | External plant | Arcan agent loop | 1.455 |
| L1 | Agent internal | Autonomic homeostasis controller | 0.411 |
| L2 | Meta-control | EGRI loop engine | 0.069 |
| **L3** | **Governance** | **CLAUDE.md + AGENTS.md + policy.yaml** | **0.006** |

Composite stability: λᵢ > 0 at all levels ⟹ exponentially stable.

## Browse the full catalog

Interactive catalog with descriptions, install commands, and layer diagrams:

**[broomva.tech/skills](https://broomva.tech/skills)**

The narrative on what bstack is, why it exists, and what the twenty primitives buy you in measured throughput is at:

**[broomva.tech/writing/bstack-portable-harness-metalayer](https://broomva.tech/writing/bstack-portable-harness-metalayer)**

## License

[MIT](LICENSE)

## Verification records

`bstack verify <contract> <file|->` checks review-result, claim-review, measurement
and capability-plan records. Bootstrap installs the versioned schemas; doctor
reports their readiness as advisory. See [verification contracts](references/verification-contracts.md)
for exit semantics, optional dependencies and limits.
