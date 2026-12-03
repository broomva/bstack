#!/usr/bin/env python3
"""primer_budget.py: Claude Code's import expansion, and the size check.

scripts/primer-chain-probe.sh puts three of the import cases to a real session: an
import on its own line, one inside a sentence, and a mention inside a code span.
The rest follow Claude Code's documentation. The size check states facts about
named files, so its tests are arithmetic on files of known size.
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
FILES = primer_budget.load_chain()["files"]


def filler(size: int) -> str:
    """Exactly `size` bytes of harmless text in long lines, so a byte test stays far
    below the 200-line target (32,769 bytes is 82 lines)."""
    line = "- Filler: " + "this sentence carries no instruction at all. " * 9 + "\n"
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

    def findings(self, rel: str = "r") -> dict[str, dict]:
        return {f["file"]: f for f in primer_budget.measure(self.root / rel, FILES)}

    def run_check(self, *args: str, rel: str = "r") -> subprocess.CompletedProcess:
        script = [sys.executable, "-I", str(REPO / "scripts" / "primer_budget.py"), "check", "--workspace", str(self.root / rel)]
        return subprocess.run([*script, *args], capture_output=True, text=True)


class Imports(Tree):
    """Claude Code's `@path` imports. Each case below was put to a real session
    (scripts/primer-chain-probe.sh): on its own line, inside a sentence, inside a
    code span."""

    def claude(self) -> dict:
        text, imported = primer_budget.expand(self.root / "r/CLAUDE.md")
        entry = {"bytes": primer_budget.size(text)}
        if imported:
            entry["imports"] = [str(p) for p in imported]
        return entry

    def test_an_import_on_its_own_line_is_expanded_and_counted_once(self) -> None:
        self.write("r/AGENTS.md", filler(1000))
        self.write("r/CLAUDE.md", "@AGENTS.md\n\nclaude only\n")
        entry = self.claude()
        self.assertEqual(entry["bytes"], 1000 + len("\n\nclaude only\n"))
        self.assertEqual([Path(p).name for p in entry["imports"]], ["AGENTS.md"])

    def test_an_import_inside_a_sentence_is_expanded(self) -> None:
        self.write("r/rules.md", filler(1000))
        self.write("r/CLAUDE.md", "See @rules.md for the rules.\n")
        entry = self.claude()
        self.assertEqual([Path(p).name for p in entry["imports"]], ["rules.md"])
        self.assertEqual(entry["bytes"], len("See ") + 1000 + len(" for the rules.\n"))

    def test_an_import_at_the_end_of_a_sentence_keeps_the_full_stop(self) -> None:
        self.write("r/rules.md", "RULES")
        path = self.write("r/CLAUDE.md", "The rules are in @rules.md.\nNext line.\n")
        entry = self.claude()
        self.assertEqual([Path(p).name for p in entry["imports"]], ["rules.md"])
        text, _ = primer_budget.expand(path)
        self.assertEqual(text, "The rules are in RULES.\nNext line.\n")

    def test_a_code_span_a_fence_and_a_quoted_path_are_not_imports(self) -> None:
        # Each line would be an import if the guard named beside it were removed:
        # the `@` follows a space, so only the span, fence or quote rule stops it.
        self.write("r/rules.md", filler(1000))
        for text in (
            "Run `cat @rules.md` to see them.\n",                 # code span
            "Run ``cat @rules.md`` to see them.\n",               # double-backtick span
            "```\ncat @rules.md\n```\n",                          # fence
            "````\n```\ncat @rules.md\n```\nstill @rules.md\n````\n",  # a shorter fence inside a longer one
            "~~~\n```\n@rules.md\n~~~\n",                        # the other fence character does not close it
            "See \"@rules.md\" there.\n",                         # quoted
        ):
            with self.subTest(text=text):
                self.write("r/CLAUDE.md", text)
                entry = self.claude()
                self.assertNotIn("imports", entry)
                self.assertEqual(entry["bytes"], len(text))

    def test_an_at_sign_inside_a_word_a_url_or_brackets_is_not_an_import(self) -> None:
        self.write("r/rules.md", filler(1000))
        text = "See (@rules.md), https://example.test/@rules.md and a/@rules.md.\n"
        self.write("r/CLAUDE.md", text)
        self.assertNotIn("imports", self.claude())

    def test_text_after_a_closed_fence_is_read_again(self) -> None:
        self.write("r/rules.md", filler(1000))
        self.write("r/CLAUDE.md", "```\ncode\n```\nSee @rules.md here.\n")
        self.assertEqual([Path(p).name for p in self.claude()["imports"]], ["rules.md"])

    def test_a_mention_that_names_no_file_is_left_alone(self) -> None:
        text = "Ask @someone or mail a@b.example about it.\n"
        self.write("r/CLAUDE.md", text)
        entry = self.claude()
        self.assertNotIn("imports", entry)
        self.assertEqual(entry["bytes"], len(text))

    def test_an_import_cycle_ends(self) -> None:
        self.write("r/CLAUDE.md", "@AGENTS.md\n")
        self.write("r/AGENTS.md", "@CLAUDE.md\nbody\n")
        self.assertEqual([Path(p).name for p in self.claude()["imports"]], ["AGENTS.md"])

    def test_imports_stop_at_four_hops(self) -> None:
        self.write("r/CLAUDE.md", "@a1.md\n")
        for n in range(1, 6):
            self.write(f"r/a{n}.md", f"hop {n}\n@a{n + 1}.md\n")
        self.write("r/a6.md", "hop 6\n")
        self.assertEqual([Path(p).name for p in self.claude()["imports"]], ["a1.md", "a2.md", "a3.md", "a4.md"])


class Measure(Tree):
    def test_each_file_is_measured_against_the_limits_for_its_name(self) -> None:
        self.write("r/AGENTS.md", filler(13000))
        self.write("r/CLAUDE.md", "@AGENTS.md\n\nclaude only\n")
        found = self.findings()
        self.assertEqual(list(found), ["AGENTS.md", "CLAUDE.md"])
        self.assertEqual((found["AGENTS.md"]["bytes"], found["AGENTS.md"]["level"]), (13000, "fits"))
        self.assertIn("within Codex's 32,768 and Antigravity's 24,000", found["AGENTS.md"]["detail"])
        self.assertEqual(found["CLAUDE.md"]["bytes"], 13000 + len("\n\nclaude only\n"))
        self.assertIn("with its imports", found["CLAUDE.md"]["detail"])

    def test_the_byte_limits_are_exact(self) -> None:
        cases = ((24000, "fits", []), (24001, "over-limit", ["Antigravity"]),
                 (32768, "over-limit", ["Antigravity"]), (32769, "over-limit", ["Codex", "Antigravity"]))
        for size, level, cut_by in cases:
            with self.subTest(size=size):
                self.write("r/AGENTS.md", filler(size))
                finding = self.findings()["AGENTS.md"]
                self.assertEqual((finding["bytes"], finding["level"]), (size, level))
                self.assertEqual([h for h in ("Codex", "Antigravity") if f"{h} cuts" in finding["detail"] or f"{h} documents" in finding["detail"]], cut_by)

    def test_each_name_gets_only_its_own_limits(self) -> None:
        # 30,000 bytes: over Antigravity's cut, under Codex's. Codex never reads GEMINI.md;
        # Antigravity never reads AGENTS.override.md.
        self.write("r/GEMINI.md", filler(30000))
        self.write("r/AGENTS.override.md", filler(30000))
        self.write("r/.agents/AGENTS.md", filler(30000))
        found = self.findings()
        self.assertEqual(found["GEMINI.md"]["level"], "over-limit")
        self.assertEqual(found[".agents/AGENTS.md"]["level"], "over-limit")
        self.assertEqual(found["AGENTS.override.md"]["level"], "fits")
        self.write("r/AGENTS.override.md", filler(33000))
        self.assertEqual(self.findings()["AGENTS.override.md"]["level"], "over-limit")

    def test_the_line_target_is_advice_and_applies_to_what_claude_code_loads(self) -> None:
        self.write("r/AGENTS.md", "line\n" * 150)
        self.write("r/CLAUDE.md", "@AGENTS.md\n" + "more\n" * 51)
        found = self.findings()
        self.assertEqual(found["AGENTS.md"]["level"], "fits")
        self.assertEqual((found["CLAUDE.md"]["lines"], found["CLAUDE.md"]["level"]), (202, "over-target"))
        self.assertEqual(self.run_check("--strict").returncode, 0)
        self.write("r/CLAUDE.md", "@AGENTS.md\n" + "more\n" * 49)
        self.assertEqual(self.findings()["CLAUDE.md"]["level"], "fits")

    def test_a_name_that_links_to_another_is_still_held_to_its_own_limits(self) -> None:
        # Round 3: a GEMINI.md linked to a 30,000-byte AGENTS.override.md was skipped as
        # "already measured", so Antigravity's 24,000-byte cut was never applied to it.
        self.write("r/AGENTS.override.md", filler(30000))
        (self.root / "r/GEMINI.md").symlink_to("AGENTS.override.md")
        found = self.findings()
        self.assertEqual({name: f["level"] for name, f in found.items()},
                         {"AGENTS.override.md": "fits", "GEMINI.md": "over-limit"})
        self.assertEqual(self.run_check("--strict").returncode, 1)

    def test_an_over_limit_line_keeps_the_line_count(self) -> None:
        self.write("r/AGENTS.md", ("x" * 199 + "\n") * 250)
        finding = self.findings()["AGENTS.md"]
        self.assertEqual(finding["level"], "over-limit")
        self.assertIn("50,000 bytes and 250 lines", finding["detail"])

    def test_bytes_are_the_bytes_on_disk(self) -> None:
        # CRLF line endings are two bytes each; a text-mode read would count one.
        (self.root / "r").mkdir()
        (self.root / "r/AGENTS.md").write_bytes(b"x\r\n" * 11000)
        self.assertEqual((self.findings()["AGENTS.md"]["bytes"], self.findings()["AGENTS.md"]["level"]), (33000, "over-limit"))
        (self.root / "r/AGENTS.md").write_bytes(b"\xff\xfe" * 100 + b"\n")
        self.assertEqual(self.findings()["AGENTS.md"]["bytes"], 201)

    def test_only_the_named_folder_is_measured(self) -> None:
        # The report is about this folder's files, and says so; nothing above or below is read.
        self.write("r/AGENTS.md", filler(40000))
        self.write("r/sub/AGENTS.md", filler(1000))
        self.write("r/sub/deeper/AGENTS.md", filler(40000))
        self.assertEqual(list(self.findings("r/sub")), ["AGENTS.md"])
        result = self.run_check("--strict", rel="r/sub")
        self.assertEqual(result.returncode, 0)
        self.assertIn("[scope] Checked: the primer files in this folder only.", result.stdout)
        self.assertIn("folders above", result.stdout)


class Command(Tree):
    def test_strict_exits_1_only_when_a_file_is_over_a_limit_that_cuts_text(self) -> None:
        self.write("r/AGENTS.md", filler(2000))
        self.assertEqual(self.run_check("--strict").returncode, 0)
        self.write("r/AGENTS.md", filler(25000))
        self.assertEqual(self.run_check("--strict").returncode, 1)
        self.assertEqual(self.run_check().returncode, 0)

    def test_every_report_ends_with_its_scope(self) -> None:
        self.write("r/AGENTS.md", filler(2000))
        lines = self.run_check("--doctor").stdout.splitlines()
        self.assertEqual([line.split("\t")[0] for line in lines], ["fits", "scope"])
        (self.root / "empty").mkdir()
        lines = self.run_check("--doctor", rel="empty").stdout.splitlines()
        self.assertEqual([line.split("\t")[0] for line in lines], ["none", "scope"])

    def test_a_folder_that_does_not_exist_exits_2(self) -> None:
        result = self.run_check(rel="nowhere")
        self.assertEqual(result.returncode, 2)
        self.assertIn("is not a folder", result.stderr)

    def test_a_folder_that_cannot_be_read_exits_2_and_is_not_reported_as_empty(self) -> None:
        self.write("r/AGENTS.md", "rule\n")
        folder = self.root / "r"
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o755)
        if os.access(folder, os.R_OK):
            self.skipTest("running as a user who can read any folder")
        result = self.run_check()
        self.assertEqual(result.returncode, 2, result)
        self.assertIn("cannot read the folder", result.stderr)

    def test_an_unreadable_primer_exits_2_and_says_which_file(self) -> None:
        path = self.write("r/AGENTS.md", "rule\n")
        path.chmod(0)
        self.addCleanup(path.chmod, 0o644)
        if os.access(path, os.R_OK):
            self.skipTest("running as a user who can read any file")
        result = self.run_check()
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
        self.write("r/AGENTS.md", "rule\n")
        self.assertIn("\nstale\t", self.run_check("--doctor", "--today", "2099-01-01").stdout)
        self.assertNotIn("stale", self.run_check("--doctor", "--today", verified.isoformat()).stdout)

    def test_the_limits_are_the_documented_ones(self) -> None:
        cuts = {name: {c["harness"]: c["bytes"] for c in rule.get("cut_bytes", [])} for name, rule in FILES.items()}
        self.assertEqual(cuts["AGENTS.md"], {"Codex": 32768, "Antigravity": 24000})
        self.assertEqual(cuts["GEMINI.md"], {"Antigravity": 24000})
        self.assertEqual(FILES["CLAUDE.md"], {"expand": True, "target_lines": 200})
        doc = (REPO / "references" / "primer-chain.md").read_text(encoding="utf-8")
        for figure in ("32,768", "24,000", "200 lines"):
            self.assertIn(figure, doc)


class TheShippedTemplateFits(Tree):
    def test_a_bootstrapped_primer_is_within_every_limit(self) -> None:
        for name in ("AGENTS.md", "CLAUDE.md"):
            text = (REPO / "assets" / "templates" / f"{name}.template").read_text(encoding="utf-8")
            self.write(f"r/{name}", text.replace("{{WORKSPACE_NAME}}", "demo-workspace"))
        found = self.findings()
        self.assertEqual({name: f["level"] for name, f in found.items()}, {"AGENTS.md": "fits", "CLAUDE.md": "fits"})
        self.assertTrue(found["CLAUDE.md"]["imports"])
        self.assertEqual(self.run_check("--strict").returncode, 0)

    def test_the_claude_template_imports_the_one_shared_text(self) -> None:
        text = (REPO / "assets" / "templates" / "CLAUDE.md.template").read_text(encoding="utf-8")
        self.assertIn("\n@AGENTS.md\n", text)
        self.assertNotIn("| P1 |", text)
        self.assertNotIn("Short-name index", text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
