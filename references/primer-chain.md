# The primer chain

A primer is the instruction file a harness injects into every session: `AGENTS.md`, `CLAUDE.md` or `GEMINI.md`. This file is the contract for which primer files a session receives and how much of them survives. The rules are data in [primer-chain.json](primer-chain.json); `scripts/primer_budget.py` replays them over a checkout, and `tests/primer-chain.test.sh` holds them to what was measured.

## What each harness loads

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Primer files | `CLAUDE.md`, `.claude/CLAUDE.md`, `CLAUDE.local.md`; `AGENTS.md` only when none of them is found | `AGENTS.md` (`AGENTS.override.md` wins in its folder) | `AGENTS.md`, `GEMINI.md`, and the same two names under `.agents/` |
| Folders above the start folder | Every one, past a Git root | Up to the nearest Git root | Up to the nearest Git root |
| Folders below the start folder | Loaded when the agent reads a file there | Never | Never |
| How files combine | Concatenated; `@path` in prose is replaced by that file, four levels deep | Concatenated, root first; nothing is expanded | All combined |
| What is kept | Whole files; the documented target is under 200 lines each | 32,768 bytes for the whole chain | 24,000 bytes per file |
| Also loaded, and not counted here | `.claude/rules/` | Nothing | `.agents/rules/`, `@[label](path)` includes |
| User-level file, never counted | `~/.claude/CLAUDE.md` | `~/.codex/AGENTS.md` | `~/.gemini/AGENTS.md`, `~/.gemini/GEMINI.md` |

Measured on 2026-12-03 with Claude Code 2.1.332, codex-cli 0.171.0 and the Antigravity CLI. `scripts/primer-chain-probe.sh` starts real sessions and asks each which marker words it was given. For Claude Code and Codex, a session confirmed every primer-file location in the table. For Antigravity, sessions confirmed `AGENTS.md`, the walk to the Git root and that a symlinked `GEMINI.md` loads once; its `.agents/` copies and its 24,000-byte cut are from its documentation. Each harness's entry in the JSON file gives the detail, including which facts came from one-off sessions outside the probe.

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

## What is counted, and what is only detected

`scripts/primer_budget.py` counts the primer files in the table, with Claude Code's `@path` imports expanded. It does not interpret anything else a harness may load. Three things are **detected and not counted**:

- a rules folder that holds Markdown (`.claude/rules/`, `.agents/rules/`, `.agent/rules/`), in any folder the harness walks and through linked folders;
- an Antigravity `@[label](path)` include in a counted file;
- extra file names in Codex's `project_doc_fallback_filenames`.

Which of those files a harness loads depends on frontmatter, nesting and registration rules that were not measured. When one is present, the result for that harness is `partial`: the size shown is a floor, the line says what was left out, and `--strict` exits 3. A harness that finds no primer file is reported as `none`. Only `ok` means the counted files are all the script knows of and they fit.

Outside the count altogether:

- anything loaded after session start: a nested `CLAUDE.md` read on demand, a skill;
- every user-level file, which belongs to the machine's owner and not to a checkout;
- Claude Code's managed policy file and `claudeMdExcludes`;
- Antigravity's 20,000-token budget across always-on rules.

Codex's `project_doc_max_bytes` is read (from `$CODEX_HOME`, else `~/.codex`), because it changes the budget itself. The output says when the limit came from there and when a value was ignored. That setting is from Codex's documentation and needs Python 3.11 to read.

## Checking a checkout

```bash
bstack doctor                                             # §35 reports the budget for each harness
python3 -I scripts/primer_budget.py check --strict        # exit 1: text is cut or dropped; exit 3: a result is partial
python3 -I scripts/primer_budget.py resolve --harness codex --cwd path/to/project
bash scripts/primer-chain-probe.sh                        # ask the installed harnesses what they loaded
```

Doctor's report is advice: it never counts as a gap. The probe starts real sessions, so it needs each CLI logged in and is not part of CI. Nothing can watch three vendors' release notes, so the measurements carry a date: 180 days after `verified` in `primer-chain.json`, doctor §35 and `check` say the limits are stale; RELEASE.md has the maintainer re-run the probe before a release once that happens. When a harness changes its rules, run the probe, update `primer-chain.json`, and the test will fail until `primer_budget.py` agrees.
