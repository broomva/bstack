#!/usr/bin/env python3
"""primer_budget.py against the load sets measured by scripts/primer-chain-probe.sh.

Each expectation in ResolveMatchesTheProbe is what a real harness session
reported on 2026-12-03 (references/primer-chain.json records the versions). The
test builds the same tree the probe builds, so a change to the resolver that no
longer matches a harness fails here.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("primer_budget", REPO / "scripts" / "primer_budget.py")
primer_budget = importlib.util.module_from_spec(spec)
spec.loader.exec_module(primer_budget)
RULES = primer_budget.load_rules()


def filler(size: int) -> str:
    line = "- Filler line: this sentence carries no instruction at all.\n"
    return (line * (size // len(line) + 1))[: size - 1] + "\n"


class Tree(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.addCleanup(self._tmp.cleanup)

    def write(self, rel: str, text: str = "rule\n") -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def repo(self, rel: str) -> None:
        (self.root / rel / ".git").mkdir(parents=True, exist_ok=True)

    def loaded(self, harness: str, cwd: str, **kwargs) -> list[str]:
        entries = primer_budget.resolve(harness, self.root / cwd, RULES, top=self.root, **kwargs)
        return [os.path.relpath(e["path"], self.root) for e in entries]


class ResolveMatchesTheProbe(Tree):
    def setUp(self) -> None:
        super().setUp()
        self.repo("outer")
        self.repo("outer/inner")
        for folder in ("outer", "outer/sub", "outer/inner"):
            self.write(f"{folder}/AGENTS.md")
            self.write(f"{folder}/CLAUDE.md")
        (self.root / "outer/GEMINI.md").symlink_to("AGENTS.md")
        (self.root / "outer/inner/deep").mkdir()

    def test_codex_walks_from_the_git_root_down_to_the_start_folder(self) -> None:
        self.assertEqual(self.loaded("codex", "outer"), ["outer/AGENTS.md"])
        self.assertEqual(self.loaded("codex", "outer/sub"), ["outer/AGENTS.md", "outer/sub/AGENTS.md"])

    def test_codex_stops_at_a_nested_git_root(self) -> None:
        self.assertEqual(self.loaded("codex", "outer/inner/deep"), ["outer/inner/AGENTS.md"])

    def test_antigravity_stops_at_a_nested_git_root_and_loads_a_symlinked_name_once(self) -> None:
        self.assertEqual(self.loaded("antigravity", "outer"), ["outer/AGENTS.md"])
        self.assertEqual(self.loaded("antigravity", "outer/sub"), ["outer/AGENTS.md", "outer/sub/AGENTS.md"])
        self.assertEqual(self.loaded("antigravity", "outer/inner/deep"), ["outer/inner/AGENTS.md"])

    def test_claude_code_walks_past_a_nested_git_root(self) -> None:
        self.assertEqual(self.loaded("claude-code", "outer"), ["outer/CLAUDE.md"])
        self.assertEqual(self.loaded("claude-code", "outer/inner/deep"), ["outer/CLAUDE.md", "outer/inner/CLAUDE.md"])

    def test_nothing_below_the_start_folder_is_loaded_at_session_start(self) -> None:
        for harness in RULES:
            self.assertNotIn("sub", " ".join(self.loaded(harness, "outer")), harness)


class FileSelection(Tree):
    def test_codex_takes_one_file_per_folder_and_the_override_wins(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md")
        self.write("r/AGENTS.override.md")
        self.assertEqual(self.loaded("codex", "r"), ["r/AGENTS.override.md"])

    def test_claude_code_reads_agents_md_only_when_no_claude_md_is_found(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md")
        self.assertEqual(self.loaded("claude-code", "r"), ["r/AGENTS.md"])
        self.write("r/CLAUDE.md")
        self.assertEqual(self.loaded("claude-code", "r"), ["r/CLAUDE.md"])

    def test_an_empty_file_is_skipped(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", "")
        self.assertEqual(self.loaded("codex", "r"), [])

    def test_a_user_level_file_loads_first(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md")
        self.write("home/.codex/AGENTS.md")
        self.assertEqual(self.loaded("codex", "r", home=self.root / "home"), ["home/.codex/AGENTS.md", "r/AGENTS.md"])


class Imports(Tree):
    """Claude Code's `@path` imports. Each case below was put to a real session
    (scripts/primer-chain-probe.sh): on its own line, inside a sentence, inside a
    code span."""

    def claude(self, cwd: str = "r") -> dict:
        (entry,) = primer_budget.resolve("claude-code", self.root / cwd, RULES, top=self.root)
        return entry

    def test_an_import_on_its_own_line_is_expanded_and_counted_once(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", filler(1000))
        self.write("r/CLAUDE.md", "@AGENTS.md\n\nclaude only\n")
        entry = self.claude()
        self.assertEqual(entry["bytes"], 1000 + len("\n\nclaude only\n"))
        self.assertEqual([Path(p).name for p in entry["imports"]], ["AGENTS.md"])

    def test_an_import_inside_a_sentence_is_expanded(self) -> None:
        self.repo("r")
        self.write("r/rules.md", filler(1000))
        self.write("r/CLAUDE.md", "See @rules.md for the rules.\n")
        entry = self.claude()
        self.assertEqual([Path(p).name for p in entry["imports"]], ["rules.md"])
        self.assertEqual(entry["bytes"], len("See ") + 1000 + len(" for the rules.\n"))

    def test_an_import_at_the_end_of_a_sentence_drops_the_full_stop(self) -> None:
        self.repo("r")
        self.write("r/rules.md", filler(500))
        self.write("r/CLAUDE.md", "The rules are in @rules.md.\n")
        self.assertEqual([Path(p).name for p in self.claude()["imports"]], ["rules.md"])

    def test_a_code_span_a_fence_and_a_quoted_path_are_not_imports(self) -> None:
        self.repo("r")
        self.write("r/rules.md", filler(1000))
        text = "```\n@rules.md\n```\nMention `@rules.md` here, and \"@rules.md\" there.\n"
        self.write("r/CLAUDE.md", text)
        entry = self.claude()
        self.assertNotIn("imports", entry)
        self.assertEqual(entry["bytes"], len(text))

    def test_a_mention_that_names_no_file_is_left_alone(self) -> None:
        self.repo("r")
        text = "Ask @someone or mail a@b.example about it.\n"
        self.write("r/CLAUDE.md", text)
        entry = self.claude()
        self.assertNotIn("imports", entry)
        self.assertEqual(entry["bytes"], len(text))

    def test_an_import_cycle_ends(self) -> None:
        self.repo("r")
        self.write("r/CLAUDE.md", "@AGENTS.md\n")
        self.write("r/AGENTS.md", "@CLAUDE.md\nbody\n")
        self.assertEqual([Path(p).name for p in self.claude()["imports"]], ["AGENTS.md"])

    def test_imports_stop_at_four_hops(self) -> None:
        self.repo("r")
        self.write("r/CLAUDE.md", "@a1.md\n")
        for n in range(1, 6):
            self.write(f"r/a{n}.md", f"hop {n}\n@a{n + 1}.md\n")
        self.write("r/a6.md", "hop 6\n")
        self.assertEqual([Path(p).name for p in self.claude()["imports"]], ["a1.md", "a2.md", "a3.md", "a4.md"])

    def test_antigravity_inlines_a_labelled_link_and_not_a_bare_mention(self) -> None:
        self.repo("r")
        self.write("r/big.md", "---\ntrigger: manual\n---\n" + filler(30000))
        self.write("r/AGENTS.md", "@[Rules](big.md)\n")
        (entry,) = primer_budget.resolve("antigravity", self.root / "r", RULES, top=self.root)
        self.assertEqual(entry["bytes"], 30000 + 1)  # the include's frontmatter is stripped
        self.assertEqual(self.level("r", "antigravity"), "over-limit")
        self.write("r/AGENTS.md", "check @big.md first\n")
        (entry,) = primer_budget.resolve("antigravity", self.root / "r", RULES, top=self.root)
        self.assertNotIn("imports", entry)
        self.assertEqual(self.level("r", "antigravity"), "ok")

    def test_codex_expands_nothing(self) -> None:
        self.repo("r")
        self.write("r/rules.md", filler(1000))
        self.write("r/AGENTS.md", "@rules.md\n")
        (entry,) = primer_budget.resolve("codex", self.root / "r", RULES, top=self.root)
        self.assertEqual(entry["bytes"], len("@rules.md\n"))

    def level(self, cwd: str, harness: str) -> str:
        return {f["harness"]: f["level"] for f in primer_budget.check(self.root / cwd, RULES, top=self.root)}[harness]


class RuleFolders(Tree):
    def test_claude_code_reads_dot_claude_and_it_suppresses_the_agents_fallback(self) -> None:
        # Probed: with .claude/CLAUDE.md and AGENTS.md present, the session saw only the former.
        self.repo("r")
        self.write("r/AGENTS.md")
        self.write("r/.claude/CLAUDE.md")
        self.assertEqual(self.loaded("claude-code", "r"), ["r/.claude/CLAUDE.md"])

    def test_claude_code_loads_a_rule_without_paths_frontmatter(self) -> None:
        # Probed: always.md was loaded at start, scoped.md (paths: src/**) was not.
        self.repo("r")
        self.write("r/CLAUDE.md")
        self.write("r/.claude/rules/always.md")
        self.write("r/.claude/rules/scoped.md", "---\npaths:\n  - \"src/**\"\n---\nrule\n")
        self.assertEqual(self.loaded("claude-code", "r"), ["r/CLAUDE.md", "r/.claude/rules/always.md"])

    def test_antigravity_loads_a_rule_only_when_it_is_always_on(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md")
        self.write("r/.agents/rules/on.md", "---\ntrigger: always_on\n---\nrule\n")
        self.write("r/.agents/rules/glob.md", "---\ntrigger: glob\nglobs: \"*.py\"\n---\nrule\n")
        self.write("r/.agents/rules/none.md", "rule with no frontmatter\n")
        self.assertEqual(self.loaded("antigravity", "r"), ["r/AGENTS.md", "r/.agents/rules/on.md"])

    def test_codex_reads_the_budget_and_extra_names_from_its_config(self) -> None:
        self.repo("r")
        self.write("r/TEAM.md", filler(40000))
        home = self.root / "home"
        self.assertEqual(self.loaded("codex", "r", home=home), [])
        self.write("home/.codex/config.toml", 'project_doc_fallback_filenames = ["TEAM.md"]\nproject_doc_max_bytes = 65536\n')
        self.assertEqual(self.loaded("codex", "r", home=home), ["r/TEAM.md"])
        levels = {f["harness"]: f["level"] for f in primer_budget.check(self.root / "r", RULES, home=home, top=self.root)}
        self.assertEqual(levels["codex"], "ok")
        self.write("home/.codex/config.toml", 'project_doc_fallback_filenames = ["TEAM.md"]\n')
        levels = {f["harness"]: f["level"] for f in primer_budget.check(self.root / "r", RULES, home=home, top=self.root)}
        self.assertEqual(levels["codex"], "over-limit")


class Check(Tree):
    def levels(self, cwd: str) -> dict[str, str]:
        return {f["harness"]: f["level"] for f in primer_budget.check(self.root / cwd, RULES, top=self.root)}

    def test_a_44_kb_primer_is_cut_by_codex_and_antigravity(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", filler(44166))
        self.assertEqual(self.levels("r"), {"claude-code": "over-target", "codex": "over-limit", "antigravity": "over-limit"})

    def test_codex_counts_the_whole_chain_against_one_budget(self) -> None:
        # Measured: with a 21,426-byte root file, a 15,000-byte nested file was cut near byte 11,000.
        self.repo("r")
        self.write("r/AGENTS.md", filler(21426))
        self.write("r/sub/AGENTS.md", filler(15000))
        self.assertEqual(self.levels("r")["codex"], "ok")
        self.assertEqual(self.levels("r/sub")["codex"], "over-limit")
        self.assertEqual(self.levels("r/sub")["antigravity"], "ok")

    def test_bytes_are_the_bytes_on_disk(self) -> None:
        # CRLF line endings are two bytes each; a text-mode read would count one.
        self.repo("r")
        (self.root / "r" / "AGENTS.md").write_bytes(b"x\r\n" * 11000)
        (entry,) = primer_budget.resolve("codex", self.root / "r", RULES, top=self.root)
        self.assertEqual(entry["bytes"], 33000)
        self.assertEqual(self.levels("r")["codex"], "over-limit")
        (self.root / "r" / "AGENTS.md").write_bytes(b"x\n" * 11000)
        self.assertEqual(self.levels("r")["codex"], "ok")

    def test_bytes_that_are_not_utf8_are_counted_as_they_are(self) -> None:
        self.repo("r")
        (self.root / "r" / "AGENTS.md").write_bytes(b"\xff\xfe" * 100 + b"\n")
        (entry,) = primer_budget.resolve("codex", self.root / "r", RULES, top=self.root)
        self.assertEqual(entry["bytes"], 201)

    def test_an_unreadable_primer_exits_2_and_says_which_file(self) -> None:
        self.repo("r")
        path = self.write("r/AGENTS.md", "rule\n")
        path.chmod(0)
        self.addCleanup(path.chmod, 0o644)
        if os.access(path, os.R_OK):
            self.skipTest("running as a user who can read any file")
        script = [sys.executable, "-I", str(REPO / "scripts" / "primer_budget.py"), "check", "--top", str(self.root),
                  "--workspace", str(self.root / "r")]
        result = subprocess.run(script, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result)
        self.assertIn("AGENTS.md", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_old_measurements_are_reported_as_stale(self) -> None:
        import datetime
        chain = primer_budget.load_chain()
        verified = datetime.date.fromisoformat(chain["verified"])
        self.assertIsNone(primer_budget.stale_notice(chain, verified + datetime.timedelta(days=primer_budget.STALE_AFTER_DAYS)))
        notice = primer_budget.stale_notice(chain, verified + datetime.timedelta(days=primer_budget.STALE_AFTER_DAYS + 1))
        self.assertIn("primer-chain-probe.sh", notice)
        self.assertIn("readable `verified` date", primer_budget.stale_notice({}, verified))
        script = [sys.executable, "-I", str(REPO / "scripts" / "primer_budget.py"), "check", "--doctor",
                  "--workspace", str(self.root), "--top", str(self.root), "--today", "2099-01-01"]
        self.assertIn("\nstale\t", subprocess.run(script, capture_output=True, text=True).stdout)

    def test_the_limits_are_the_documented_ones(self) -> None:
        self.assertEqual(RULES["codex"]["limits"], {"chain_bytes": 32768})
        self.assertEqual(RULES["antigravity"]["limits"], {"file_bytes": 24000})
        self.assertEqual(RULES["claude-code"]["limits"], {"target_lines_per_file": 200})
        doc = (REPO / "references" / "primer-chain.md").read_text(encoding="utf-8")
        for figure in ("32,768", "24,000", "200 lines"):
            self.assertIn(figure, doc)

    def test_strict_exits_1_only_when_text_would_be_cut(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", filler(2000))
        script = [sys.executable, "-I", str(REPO / "scripts" / "primer_budget.py"), "check", "--top", str(self.root), "--strict"]
        self.assertEqual(subprocess.run([*script, "--workspace", str(self.root / "r")], capture_output=True).returncode, 0)
        self.write("r/AGENTS.md", filler(40000))
        self.assertEqual(subprocess.run([*script, "--workspace", str(self.root / "r")], capture_output=True).returncode, 1)


class TheShippedTemplateFits(Tree):
    def test_a_bootstrapped_primer_is_within_every_limit(self) -> None:
        self.repo("ws")
        for name in ("AGENTS.md", "CLAUDE.md"):
            text = (REPO / "assets" / "templates" / f"{name}.template").read_text(encoding="utf-8")
            self.write(f"ws/{name}", text.replace("{{WORKSPACE_NAME}}", "demo-workspace"))
        for finding in primer_budget.check(self.root / "ws", RULES, top=self.root):
            self.assertEqual(finding["level"], "ok", finding)
            self.assertTrue(finding["files"], finding)

    def test_the_claude_template_imports_the_one_shared_text(self) -> None:
        text = (REPO / "assets" / "templates" / "CLAUDE.md.template").read_text(encoding="utf-8")
        self.assertIn("\n@AGENTS.md\n", text)
        self.assertNotIn("| P1 |", text)
        self.assertNotIn("Short-name index", text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
