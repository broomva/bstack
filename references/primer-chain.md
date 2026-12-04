# The primer chain

A primer is the instruction file a harness injects into every session: `AGENTS.md`, `CLAUDE.md` or `GEMINI.md`. This file records which primer files each harness loads and how much of one it keeps, and sets the rules bstack's own primers follow. The record behind it is [primer-chain.json](primer-chain.json).

## What each harness loads

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Primer files | `CLAUDE.md`, `.claude/CLAUDE.md`, `CLAUDE.local.md`. With none of them, `AGENTS.md` or `.claude/AGENTS.md` | `AGENTS.md`; `AGENTS.override.md` replaces it in its folder | `AGENTS.md`, `GEMINI.md`, and the same two names under `.agents/` |
| Folders above the start folder | Every one, past a Git root | Up to the nearest Git root | Up to the nearest Git root |
| Folders below the start folder | Loaded when the agent reads a file there | Never | Never |
| How files combine | Concatenated; `@path` in prose is replaced by that file, four levels deep | Concatenated, root first; no import syntax is documented | All combined |
| What is kept | A file loaded at session start whole (one over 4 MiB is skipped); a nested file loaded on demand up to 40,000 characters on a 200K context window. The documented target is under 200 lines each | 32,768 bytes for the whole chain | 24,000 bytes per file |
| Also loaded | `.claude/rules/` | Names set in `config.toml` | `.agents/rules/`, `@[label](path)` includes |
| User-level file | `~/.claude/CLAUDE.md` | `~/.codex/AGENTS.md` | `~/.gemini/AGENTS.md`, `~/.gemini/GEMINI.md` |

**How much of this was measured.** `scripts/primer-chain-probe.sh` starts real sessions, with a marker word in each primer file, and asks each session which words it was given. On 2026-12-03, with Claude Code 2.1.332, codex-cli 0.171.0 and the Antigravity CLI 1.5.23, 20 sessions matched what the script records:

- for Claude Code and Codex, which primer files load and from which folders above the start folder (the first two rows), and that nothing below the start folder is loaded at session start;
- Claude Code's `@path` expansion, on its own line and inside a sentence, and not inside a code span;
- Codex's cut, which fell between 31,055 and 34,613 bytes;
- for Antigravity, that `AGENTS.md` loads from the start folder up to the nearest Git root and nothing below the start folder;
- Antigravity's cut, which fell between 23,130 and 25,608 bytes.

Each pair is where the last marker a session saw ends and where the first one it did not see ends.

Seen in one-off sessions the same day, and not part of the probe: Claude Code loading a nested primer once the agent read a file beside it, and Codex not doing so; Codex's budget being shared along the chain; and Antigravity not loading twice a `GEMINI.md` that is a link to `AGENTS.md`. From documentation alone: the exact 24,000 bytes of Antigravity's cut, and its `.agents/` names; Claude Code's 200 lines, four levels and what it keeps of a file; and the last two rows. The probe has no fixture for the `.agents/` names. The JSON file lists each statement under the heading that says how it is known.

Three consequences follow, and each one has cost a session its instructions:

1. **A nested repository does not inherit its host's primer.** Codex and Antigravity stop at the nested repository's own Git root. Claude Code keeps walking up, so the same project gets two different instruction sets depending on the harness. A project's primer has to stand alone.
2. **A per-folder primer reaches only Claude Code** when the session starts at the workspace root. A rule about one folder that every harness must follow belongs in a check whose error message states the rule.
3. **In Codex the budget is shared.** A root primer of 21 KB leaves 11 KB for every file below it; the last file is cut mid-text and any file after it is dropped, with no warning.

## The three levels

| Level | File | Holds | Loaded by |
|---|---|---|---|
| Machine | The harness's user-level file | The few rules that hold in every project on this machine | Every session of that harness |
| Workspace | `AGENTS.md` at the workspace root, with a `CLAUDE.md` that imports it | The map: principles, the primitives table, where things are | Sessions started in the workspace. In a nested repository, Claude Code alone |
| Project | `AGENTS.md` at the project's Git root, with a `CLAUDE.md` that imports it | Only what the project's code, tests and docs cannot say | Sessions started in the project |

bstack writes the workspace level (`bstack bootstrap`). It does not write the machine level: a user-level file reaches every project on the machine, including ones bstack does not govern, so installing one is the owner's decision.

## Rules for a primer

- **One text per folder.** Write `AGENTS.md` and let `CLAUDE.md` be `@AGENTS.md` plus anything that applies to Claude Code alone. Two hand-kept texts drift, and a harness resolves a conflict between them arbitrarily. A `GEMINI.md` symlinked to `AGENTS.md` is loaded once.
- **Fit the smallest limit.** Keep a primer under 200 lines and under 24,000 bytes, and keep a chain of nested primers under 32,768 bytes in total.
- **Hold only what every session needs.** A procedure goes in a skill, a requirement that must always hold goes in a hook or a check, and reference text goes in a file the primer links to. For the primitives that is `references/primer-rules.md`, printed by `bstack primitive <Pn>`.

## Checking a primer

```bash
wc -l -c AGENTS.md      # the two numbers the rules above are about
```

bstack ships no size check for a workspace's primer: it cannot say truthfully what each harness loads in total, and the cells above marked as documentation were not measured. What bstack does check is its own output: `tests/test_primer_import.py` fails if the template `bstack bootstrap` installs passes any limit above.

For your own primer, compare `wc` with the limits in the table, and remember that Codex's limit is for the whole chain: a file that fits can still be cut when files in the folders above it share the budget.

The limits are measurements of other people's software, so they carry a date: `verified` in `primer-chain.json`. RELEASE.md has the maintainer re-run `scripts/primer-chain-probe.sh`, from a bstack checkout, once that date is more than 180 days old. The probe does not read your primer: it builds a scratch tree and asks each installed harness what it loaded from it. It compares each session with the result recorded in the script, so a harness that has changed shows as a MISMATCH. It brackets each cut: a marker shortly before the documented size must be seen and one shortly after must not.
