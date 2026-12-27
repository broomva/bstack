# Contributing to bstack

Thanks for opening a PR. bstack is the substrate that turns an agent-driven workspace into a self-operating system — every change to it propagates to every install. The contribution rules below exist to keep that propagation reliable.

## Duplicate review and appeals

Use the bug report form for failures. A maintainer can compare a report with
a proposed canonical issue using redacted, independently reproduced evidence.
Use consistent short identifiers for the affected surface, version, environment, reproducer
and cause. Omit unknown fields and set verified only after confirming all five.
Never use a placeholder for missing evidence.

```sh
python3 -I scripts/triage.py <<'JSON'
{
  "report": {"id": 2, "surface": "install", "version": "1.0", "environment": "linux", "reproducer": "empty-home", "cause": "bad-path", "verified": true},
  "canonical": {"id": 1, "surface": "install", "version": "1.0", "environment": "linux", "reproducer": "empty-home", "cause": "bad-path", "verified": true}
}
JSON
```

Only `suggest_link` proposes a duplicate. Before closing manually, check the
canonical issue is accessible and still covers the failure, preserve new
evidence there, and comment on the incoming report with the link, matching evidence
and how to appeal. Keep distinct and waiting reports open. Ask for missing
details without an expiry deadline.

To appeal, comment on the closed report or use **Reconsider a duplicate**.
Reviewers pass `"appeal": true` at the top level to suspend matching. Have
another maintainer review the difference, unmark an incorrect duplicate,
reopen the incoming report and link the decision on both threads. Pass
`"reopened": true` at the top level to keep it open. When auditing, count actual closures,
appeals and reopenings separately from suggestions. An empty sample gives
no estimate of correctness.

## Branch + PR shape

- **Branch names**: `feat/<slug>`, `fix/<slug>`, `chore/<slug>`, `docs/<slug>`.
- **PR title**: Conventional Commits format (`feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`). Examples in `git log --oneline`.
- **One concern per PR**. Mixing release infrastructure with a new feature makes both harder to revert.
- **Squash on merge**. Linear history.

## Commit messages

Conventional Commits, body explains the *why*. Existing commits are the reference:

```
feat(primitives): renumber so Wait=P9 — restore skill-name↔primitive-number alignment
fix(SKILL.md): compress description to ≤1024 chars per Agent Skill spec
chore(primitives): drop legacy fallback shims from the 0.2.0 renumber
```

## Local validation (before pushing)

```bash
make bstack-check     # validates skills + hooks + bridge + policy (if you have the workspace harness)
bash scripts/doctor.sh --quiet   # primitive-contract compliance lint
shellcheck scripts/*.sh bin/*    # shell hygiene
jq -e . assets/templates/*.snippet >/dev/null   # template JSON shape
```

CI runs the same checks via `.github/workflows/ci.yml`.

## Tested revisions

Each CI job checks the local commit against the event before working and
again on completion, including failure. Cancelled runs may have no receipt.
The test and canary jobs repeat failed suite names at the end of their logs.
An empty suite directory fails. Pull requests require the exact ordered base
and head parents. The **Tested revisions** job collects one `BSTACK_CI_RECEIPT`
line per job in a short log, including the run, attempt, commit, tree and
parents. A partial rerun can retain successful jobs from an earlier attempt
of that same run. Missing or conflicting outputs fail the summary.

For a squash merge, compare the receipt tree with the landed tree independently.
Check the protected roster and job conclusions at the provider. These are
workflow observations. They cannot authenticate a modified workflow or prove
the absence of changes to files during a test.

## The `.control` reader ratchet

The contract: the ratchet lists every code file that mentions the legacy folder
name `.control` at all; a pull request may not add a file to that list.

`scripts/check_control_readers.py` (CI job `control reader ratchet`) runs it. Files
already listed are grandfathered in `scripts/control_readers_baseline.json`, and the
list only shrinks. On a pull request your baseline is also compared with the base
branch's: adding a path fails, unless the same change renames a listed file
(`git mv`, which `git diff -M` reports as a rename). The base comparison is skipped,
with a note, only when the base branch has no baseline file yet: the change that
first introduces the baseline is checked against its own set only.

If the check fails on your file: do not spell the folder name. Resolve the path
through the generated path reader (`scripts/broomva_paths.py`,
`scripts/lib/broomva-paths.sh`, `scripts/lib/broomva_paths.rs`). Writing `.broomva`
next to it does not help; a file that names both folders is still listed. Do not
widen the baseline.

What counts as a mention: the text `.control` where the character before the dot is
the start of the text or anything other than a letter, digit, `_`, `)` or `]` (so
`self.control` is not one), and the character after it is `/`, a quote, a backtick,
a `:` (as in a PATH list) or the end of the line. Which files count: tracked code files (by extension or
name), except those under a directory named exactly `docs`, `research`, `archive`,
`.control`, `.broomva` or `node_modules` at any depth (`scripts/mydocs/x.py`
counts).

The limits that remain:

- a mention assembled from pieces (`"." + "control"`, an f-string, a variable
  holding the name) is not found; review covers it;
- a comment counts: reword the comment rather than baselining it.

This checker counts files that mention `.control`. That is not the "unpaired
readers" count of the sensor in `broomva/workspace`, and the two numbers do not
compare.

## Adding a new primitive (P21+)

bstack's L3 stability budget says governance changes are rare and deliberate. Before adding a new `Pn`:

1. Confirm rule-of-three: ≥ 3 independent instances of the failure mode the new primitive closes, each documented in `research/notes/` or an entity page.
2. The pattern must have: concrete mechanism, stated invariant, stated failure mode it prevents.
3. Add the row to `SKILL.md` §Primitives table.
4. Add the table row and the Short-name index entry to `assets/templates/AGENTS.md.template`, and the full rule to `references/primer-rules.md`. The template is the primer every session loads, so it carries one row per primitive; `tests/primer-chain.test.sh` fails if it outgrows a harness limit.
5. Update `references/primitives.md` Short-name index (must equal the new total count).
6. Update `scripts/doctor.sh` to lint the new row.
7. Bump VERSION minor and add a CHANGELOG entry — primitive additions are minor releases pre-1.0.

## Adding a skill to the roster

`SKILL.md` preamble has a `ROSTER=(...)` array of expected skill names. Add yours there. The skill itself lives in its own `broomva/<name>` repo; bstack tracks installation status, not source.

## Release

See `RELEASE.md`. Short version:

1. Bump `VERSION`.
2. Prepend a section to `CHANGELOG.md` matching the new version.
3. `validate-release.yml` confirms the two are aligned on the PR.
4. After merge, tag and create the GitHub Release (`gh release create vX.Y.Z`).

## Style

- **Shell**: `set -euo pipefail`, quote variables, `shellcheck`-clean.
- **Python**: PEP 8, type hints where useful, no global state.
- **Markdown**: agent-readable surfaces (SKILL.md, AGENTS.md, primitives.md) stay terse and structural. Human-readable docs (RELEASE.md, CONTRIBUTING.md) can be longer.

## Questions

Open a discussion in the repo or ping in the workspace channel where bstack is being used. PRs without context get bounced — paste the failure mode, the proposed fix, and the validation you ran.
