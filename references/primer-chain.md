# The primer chain

A primer is the instruction file a harness injects into every session: `AGENTS.md`, `CLAUDE.md` or `GEMINI.md`. This file is the contract for which primer files a session receives and how much of them survives. The rules are data in [primer-chain.json](primer-chain.json); `scripts/primer_budget.py` replays them over a checkout, and `tests/primer-chain.test.sh` holds them to what was measured.

## What each harness loads

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| File name | `CLAUDE.md`, `.claude/CLAUDE.md`, `CLAUDE.local.md`; `AGENTS.md` only when none of them is found | `AGENTS.md` (`AGENTS.override.md` wins in its folder) | `AGENTS.md`, `GEMINI.md`, and the same two names under `.agents/` |
| Rules folder | `.claude/rules/*.md`, unless the file has `paths:` frontmatter | None | `.agents/rules/*.md` with `trigger: always_on` |
| Folders above the start folder | Every one, past a Git root | Up to the nearest Git root | Up to the nearest Git root |
| Folders below the start folder | Loaded when the agent reads a file there | Never | Never |
| How files combine | Concatenated; `@path` is expanded wherever it appears in prose, four levels deep | Concatenated, root first; nothing is expanded | All combined; `@[label](path)` is inlined |
| What is kept | Whole files; the documented target is under 200 lines each | 32,768 bytes for the whole chain (`project_doc_max_bytes`) | 24,000 bytes per file, after includes |
| User-level file | `~/.claude/CLAUDE.md`, `~/.claude/rules/` | `~/.codex/AGENTS.md` | `~/.gemini/AGENTS.md`, `~/.gemini/GEMINI.md`, `~/.gemini/config/` |

Measured on 2026-12-03 with Claude Code 2.1.332, codex-cli 0.171.0 and the Antigravity CLI, by `scripts/primer-chain-probe.sh`. Each harness's entry in the JSON file says which of its rules a session confirmed and which are from its documentation alone; for Antigravity that includes the 24,000-byte cut, the `.agents/` locations and the include syntax.

Three consequences follow, and each one has cost a session its instructions:

1. **A nested repository does not inherit its host's primer.** Codex and Antigravity stop at the nested repository's own Git root. Claude Code keeps walking up, so the same project gets two different instruction sets depending on the harness. A project's primer has to stand alone.
2. **A per-folder primer reaches only Claude Code** when the session starts at the workspace root. A rule about one folder that every harness must follow belongs in a check whose error message states the rule.
3. **In Codex the budget is shared.** A root primer of 21 KB leaves 11 KB for every file below it; the last file is cut mid-text and any file after it is dropped, with no warning.

## The three levels

| Level | File | Holds | Loaded by |
|---|---|---|---|
| Machine | The harness's user-level file | The few rules that hold in every project on this machine | Every session of that harness |
| Workspace | `AGENTS.md` at the workspace root, with a `CLAUDE.md` that imports it | The map: principles, the primitives table, where things are | Sessions started in the workspace, not in a nested repository |
| Project | `AGENTS.md` at the project's Git root, with a `CLAUDE.md` that imports it | Only what the project's code, tests and docs cannot say | Sessions started in the project |

bstack writes the workspace level (`bstack bootstrap`). It does not write the machine level: a user-level file reaches every project on the machine, including ones bstack does not govern, so installing one is the owner's decision.

## Rules for a primer

- **One text per folder.** Write `AGENTS.md` and let `CLAUDE.md` be `@AGENTS.md` plus anything that applies to Claude Code alone. Two hand-kept texts drift, and a harness resolves a conflict between them arbitrarily. A `GEMINI.md` symlinked to `AGENTS.md` is loaded once.
- **Fit the smallest limit.** Keep a primer under 200 lines and under 24,000 bytes, and keep a chain of nested primers under 32,768 bytes in total.
- **Hold only what every session needs.** A procedure goes in a skill, a requirement that must always hold goes in a hook or a check, and reference text goes in a file the primer links to. For the primitives that is `references/primer-rules.md`, printed by `bstack primitive <Pn>`.

## What the model leaves out

`scripts/primer_budget.py` is a model of three programs it does not control. It counts what loads at session start and omits:

- anything a harness loads later: a nested `CLAUDE.md` read on demand, a path-scoped or `model_decision` rule, a skill;
- Claude Code's managed policy file and `claudeMdExcludes`, and any `.claude/rules/` folder other than the start folder's and the user's (the documentation does not say whether folders above are read);
- Antigravity's 20,000-token budget across all always-on rules, which it applies after the per-file cut;
- every user-level file. It belongs to the machine's owner, not to a checkout, so it is outside the budget this script reports. Codex's `config.toml` is the exception: it is read (from `$CODEX_HOME`, else `~/.codex`) because `project_doc_max_bytes` changes the budget itself.

## Checking a checkout

```bash
bstack doctor                                             # §35 reports the budget for each harness
python3 -I scripts/primer_budget.py check --strict        # exit 1 when a harness would cut or drop text
python3 -I scripts/primer_budget.py resolve --harness codex --cwd path/to/project
bash scripts/primer-chain-probe.sh                        # ask the installed harnesses what they loaded
```

Doctor's report is advice: it never counts as a gap. The probe starts real sessions, so it needs each CLI logged in and is not part of CI. Nothing can watch three vendors' release notes, so the measurements carry a date: 180 days after `verified` in `primer-chain.json`, doctor §35 and `check` say the limits are stale; RELEASE.md has the maintainer re-run the probe before a release once that happens. When a harness changes its rules, run the probe, update `primer-chain.json`, and the test will fail until `primer_budget.py` agrees.
