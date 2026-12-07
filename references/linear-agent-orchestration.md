# Linear as a Shared Context & Orchestration Layer for Agents

Operationalization reference for **Tickets (P3)**.
Synthesizes Linear's [Agent Interaction Guidelines (AIG)](https://linear.app/developers/aig),
the [Linear Method](https://linear.app/method), and bstack's twenty primitives into a
repo-portable contract for human + multi-agent engineering teams.

---

## 1. Architectural Split: Git Owns *Why*, Linear Owns *Now*

| Surface | Owns | Must NOT do |
|---|---|---|
| **Git / Repository** (`intent/`, `docs/specs/`, `docs/adrs/`, `.control/initiatives/`, `research/entities/`) | Durable intent, specifications, ADRs, policies, compiled knowledge | Act as a live triage queue or fleeting progress log |
| **Linear** (Initiatives, Projects, Issues, Relations, Comments, Links) | Priority, human accountability, active workflow state, dependency DAG (`blocks`/`blocked_by`), PR/merge linkage, cross-agent handoff state | Fork architectural truth or diverge silently from committed specs |

**Bidirectional linkage:** Issues that materialize committed specs or intents link back to
the canonical repo path. Every PR carries the ticket ID forward; every merge attaches the
PR URL and merge SHA back onto the ticket (`save_issue` `links` or `workflows/linear-backlink.yml`).
A one-way link is not linkage.

---

## 2. Hierarchy of Work

1. **Initiatives** — Strategic multi-project goals outliving any single arc.
2. **Projects** — Bounded delivery milestones with a **named human Lead**, active status
   (`planned` or `started`), and clear definition of done. Every active issue belongs to an
   active, non-archived Project (directly or inherited from its verified parent).
3. **Issues (Atomic Execution Units)** — Independently shippable outcomes (`1 deliverable =
   1 worktree = 1 PR`), written as verifiable technical outcomes rather than vague user stories.
4. **Sub-issues** — Used only when work genuinely decomposes across parallel lanes or
   sequential PRs with explicit `blocks` / `blocked_by` edges.
5. **Triage (Quarantine Queue)** — All unowned, agent-proposed, or external intake lands in
   `Triage` until vetted (Do we want it? Priority? Which project/owner?), shielding active
   Cycles and Backlog from agent spam.

---

## 3. Accountability & Linear Agent Interaction Guidelines (AIG)

1. **Delegate vs. Assignee:** *"An agent cannot be held accountable."* Humans remain the
   **Assignee** (accountable owner); agents act as **Delegates** (executors) or clearly
   disclosed agent actors. Never create silent unassigned issues in Backlog/Todo; unowned
   agent intake routes explicitly to `Triage`.
2. **Identity Disclosure:** Comments, handoffs, and PR descriptions disclose agent identity
   and observed evidence.
3. **Native Inhabitation & Live State:** Use Linear's native workflow states (`Triage` ->
   `Backlog`/`Todo` -> `In Progress` -> `In Review` -> `Done` only after merge + Empirical
   P11 verification), native relations, labels, and PR links.
4. **Tickets Are Hypotheses:** Verify ticket premises against live code, git, CI, and
   deploy state via Snapshot (P15) and Dep-Chain (P14) before editing. If the codebase moved
   on or an assumption is false, comment with evidence and update the ticket rather than
   implementing obsolete instructions.
5. **Clean Disengagement & Escalation:** Stop immediately when steered or cancelled. Escalate
   human-only decisions (intent, irreversible risk, spend, credentials) via the workspace's
   owner-decision path and record the blocker on the issue.

---

## 4. Guarded Issue Creation Contract

Unconstrained agent issue creation floods trackers with duplicates, missing ownership, and
unverifiable prose. Enforce the deterministic creation guard shipped in `bstack` (`bstack ticket validate|check-mcp|create`,
backed by `scripts/linear_issue_guard.py`) before new issues reach Linear:

1. **Workspace Routing Boundary:** Pin every checkout/worktree to its own Linear workspace
   and team key; block cross-workspace writes and never rely on an unverified default CLI context.
2. **Search Before Create + Programmatic Dedup:** Search with canonical terms and alternate
   wording; reuse existing issues when covered. Immediately before creation, check exact and
   near-matching titles (e.g., Jaccard token similarity >= 0.75 across paginated team issues,
   including archived issues) with fail-closed pagination.
3. **Verifiable Content (The Disagreement Test):**
   - `title`: specific outcome (>= 4 distinct words, zero placeholders like `TBD`/`TODO`).
   - `## Agent brief`: expected change, why it is needed, and link to canonical repo context (>= 8 words).
   - `## Verify`: executable check command or observable artifact and expected result (>= 5 words)
     so two engineers or agents cannot disagree on pass/fail.
4. **Active Scope Binding:** Require an active, non-archived `project` (`planned`/`started`)
   or a verified `parent` issue supplying one.
5. **Explicit Accountability:** Require a verified active human `owner`/Assignee OR literal `"Triage"`.
6. **Verified Taxonomy & Budgets ("Four Walls"):** Require >= 1 verified existing label,
   cap new tickets per autonomous run, and strip raw issue-creation tools from read-only or
   customer-facing agents.

---

## 5. Multi-Agent Orchestration & Portfolio Hygiene

- **Fanout (P5) — "A Ticket Is the Prompt":** A parent issue defines shared architecture and
  acceptance criteria; bounded sub-issues (`1 sub-issue = 1 deliverable = 1 worktree = 1 PR`)
  carry non-overlapping file paths, `## Agent brief`, `## Verify`, and `blocks`/`blocked_by`
  edges. Each isolated agent reports its PR URL, head SHA, and verification receipt on its
  sub-issue; reconcile sequentially.
- **Read-Only Fanout -> Single-Writer Portfolio Cleanup:** Audit Initiatives, active Projects,
  and unclassified Backlog in parallel read-only slices, then serialize mutations through a
  single audited writer emitting per-batch JSON readback receipts (pruning stale >4m Backlog,
  closing missing-label/missing-owner gaps, and consolidating orphan issues).
