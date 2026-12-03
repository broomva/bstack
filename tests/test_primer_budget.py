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
    def test_an_import_line_is_expanded_and_counted_once(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", filler(1000))
        self.write("r/CLAUDE.md", "@AGENTS.md\n\nclaude only\n")
        (entry,) = primer_budget.resolve("claude-code", self.root / "r", RULES, top=self.root)
        self.assertEqual(entry["bytes"], 1000 + len("\nclaude only\n"))
        self.assertEqual([Path(p).name for p in entry["imports"]], ["AGENTS.md"])

    def test_an_import_inside_a_code_fence_or_mid_line_is_left_alone(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", filler(1000))
        text = "```\n@AGENTS.md\n```\nsee @AGENTS.md for more\n"
        self.write("r/CLAUDE.md", text)
        (entry,) = primer_budget.resolve("claude-code", self.root / "r", RULES, top=self.root)
        self.assertEqual(entry["bytes"], len(text))

    def test_an_import_cycle_ends(self) -> None:
        self.repo("r")
        self.write("r/CLAUDE.md", "@AGENTS.md\n")
        self.write("r/AGENTS.md", "@CLAUDE.md\nbody\n")
        (entry,) = primer_budget.resolve("claude-code", self.root / "r", RULES, top=self.root)
        self.assertIn("imports", entry)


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
