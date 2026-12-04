#!/usr/bin/env python3
"""primer_import.py: Claude Code's import expansion, and the shipped template's size.

scripts/primer-chain-probe.sh puts three of the import cases to a real session: an
import on its own line, one inside a sentence, and a mention inside a code span.
The rest follow Claude Code's documentation.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("primer_import", REPO / "scripts" / "primer_import.py")
primer_import = importlib.util.module_from_spec(spec)
spec.loader.exec_module(primer_import)
LIMITS = json.loads((REPO / "references" / "primer-chain.json").read_text(encoding="utf-8"))["limits"]


def filler(size: int) -> str:
    """Exactly `size` bytes of harmless text."""
    line = "- Filler: this sentence carries no instruction at all.\n"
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

    def run_script(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "primer_import.py"), *args],
                              capture_output=True, text=True)


class Imports(Tree):
    """Claude Code's `@path` imports. Three of these cases were put to a real session
    (scripts/primer-chain-probe.sh): on its own line, inside a sentence, inside a
    code span. The rest follow Claude Code's documentation."""

    def claude(self) -> dict:
        text, imported = primer_import.expand(self.root / "r/CLAUDE.md")
        entry = {"bytes": len(text.encode("utf-8", "surrogateescape"))}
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
        text, _ = primer_import.expand(path)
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

    def test_an_at_sign_right_after_a_code_span_is_not_after_whitespace(self) -> None:
        self.write("r/AGENTS.md", "shared\n")
        path = self.write("r/CLAUDE.md", "Run `x`@AGENTS.md here, and `y` @AGENTS.md there.\n")
        text, imported = primer_import.expand(path)
        self.assertEqual(text, "Run `x`@AGENTS.md here, and `y` shared\n there.\n")
        self.assertEqual(len(imported), 1)

    def test_backticks_with_a_backtick_in_their_info_string_open_no_fence(self) -> None:
        self.write("r/AGENTS.md", "shared\n")
        path = self.write("r/CLAUDE.md", "``` `x`\n@AGENTS.md\n")
        self.assertEqual(primer_import.expand(path)[0], "``` `x`\nshared\n\n")

    def test_a_mention_too_long_to_be_a_path_is_left_alone(self) -> None:
        text = "@" + "a" * 5000 + "\n"
        path = self.write("r/CLAUDE.md", text)
        self.assertEqual(primer_import.expand(path), (text, []))

    def test_text_after_a_closed_fence_is_read_again(self) -> None:
        self.write("r/rules.md", filler(1000))
        self.write("r/CLAUDE.md", "```\ncode\n```\nSee @rules.md here.\n")
        self.assertEqual([Path(p).name for p in self.claude()["imports"]], ["rules.md"])

    def test_a_mention_of_a_folder_is_left_alone(self) -> None:
        (self.root / "r/src").mkdir(parents=True)
        path = self.write("r/CLAUDE.md", "The code is in @src and @src/ here.\n")
        self.assertEqual(primer_import.expand(path), ("The code is in @src and @src/ here.\n", []))
        self.assertEqual(self.run_script(str(path)).returncode, 0)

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


class Command(Tree):
    def test_it_prints_the_file_with_its_import_expanded(self) -> None:
        self.write("r/AGENTS.md", "shared\n")
        path = self.write("r/CLAUDE.md", "@AGENTS.md\n\nclaude only\n")
        result = self.run_script(str(path), "--require-import", "AGENTS.md")
        self.assertEqual((result.returncode, result.stdout), (0, "shared\n\n\nclaude only\n"))

    def test_require_import_exits_3_when_the_file_does_not_import_it(self) -> None:
        self.write("r/AGENTS.md", "shared\n")
        for text in ("See AGENTS.md.\n", "Write `@AGENTS.md` to import it.\n", "```\n@AGENTS.md\n```\n"):
            with self.subTest(text=text):
                path = self.write("r/CLAUDE.md", text)
                self.assertEqual(self.run_script(str(path), "--require-import", "AGENTS.md").returncode, 3)

    def test_a_file_that_cannot_be_read_exits_2_and_is_named(self) -> None:
        path = self.write("r/CLAUDE.md", "@AGENTS.md\n")
        path.chmod(0)
        self.addCleanup(path.chmod, 0o644)
        if os.access(path, os.R_OK):
            self.skipTest("running as a user who can read any file")
        result = self.run_script(str(path))
        self.assertEqual(result.returncode, 2, result)
        self.assertIn("CLAUDE.md", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_an_import_that_cannot_be_read_exits_2_and_is_named(self) -> None:
        """Absent and unreadable are different answers: a file or a folder the user
        cannot read must not pass for an import that names nothing."""
        self.write("r/AGENTS.md", "shared\n")
        path = self.write("r/CLAUDE.md", "@AGENTS.md\n@private/rules.md\n@local.md\n")
        rules = self.write("r/private/rules.md", "private rules\n")
        local = self.write("r/local.md", "local rules\n")
        done = self.run_script(str(path), "--require-import", "AGENTS.md")
        self.assertEqual((done.returncode, done.stdout), (0, "shared\n\nprivate rules\n\nlocal rules\n\n"), done)
        for locked, mode, named in ((rules.parent, 0o755, "private"), (local, 0o644, "local.md")):
            with self.subTest(locked=named):
                locked.chmod(0)
                self.addCleanup(locked.chmod, mode)
                if os.access(local if locked is local else rules, os.R_OK):
                    self.skipTest("running as a user who can read any file")
                result = self.run_script(str(path), "--require-import", "AGENTS.md")
                locked.chmod(mode)
                self.assertEqual(result.returncode, 2, result)
                self.assertIn(named, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_bytes_survive_unchanged(self) -> None:
        (self.root / "r").mkdir()
        raw = b"a\r\nb\xff\r\n"
        (self.root / "r/CLAUDE.md").write_bytes(raw)
        result = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "primer_import.py"), str(self.root / "r/CLAUDE.md")],
                                capture_output=True)
        self.assertEqual(result.stdout, raw)


class TheShippedTemplateFits(Tree):
    """bstack ships no size check; this test is what holds its own template to the
    limits recorded in references/primer-chain.json."""

    def rendered(self, name: str) -> Path:
        text = (REPO / "assets" / "templates" / f"{name}.template").read_text(encoding="utf-8")
        return self.write(f"ws/{name}", text.replace("{{WORKSPACE_NAME}}", "demo-workspace"))

    def test_the_limits_are_the_documented_ones(self) -> None:
        self.assertEqual(LIMITS, {"codex_chain_bytes": 32768, "antigravity_file_bytes": 24000, "claude_code_target_lines": 200})
        doc = (REPO / "references" / "primer-chain.md").read_text(encoding="utf-8")
        for figure in ("32,768", "24,000", "200 lines"):
            self.assertIn(figure, doc)

    def test_agents_md_is_under_every_byte_limit_and_the_line_target(self) -> None:
        raw = self.rendered("AGENTS.md").read_bytes()
        self.assertLess(len(raw), min(LIMITS["antigravity_file_bytes"], LIMITS["codex_chain_bytes"]))
        self.assertLess(len(raw.decode("utf-8").splitlines()), LIMITS["claude_code_target_lines"])

    def test_claude_md_with_its_import_is_under_the_line_target(self) -> None:
        self.rendered("AGENTS.md")
        text, imported = primer_import.expand(self.rendered("CLAUDE.md"))
        self.assertEqual([p.name for p in imported], ["AGENTS.md"])
        self.assertLess(len(text.splitlines()), LIMITS["claude_code_target_lines"])

    def test_the_claude_template_imports_the_one_shared_text(self) -> None:
        text = (REPO / "assets" / "templates" / "CLAUDE.md.template").read_text(encoding="utf-8")
        self.assertIn("\n@AGENTS.md\n", text)
        self.assertNotIn("| P1 |", text)
        self.assertNotIn("Short-name index", text)


class TheRecordedCutsAreWhereTheProbePutsItsMarkers(unittest.TestCase):
    """The record states each harness's cut as two byte offsets. They are the ends of
    the last marker the probe expects a session to see and of the first it expects
    unseen, in the file the probe itself generates."""

    PROBE = (REPO / "scripts" / "primer-chain-probe.sh").read_text(encoding="utf-8")

    def marker_ends(self) -> dict[str, int]:
        generator = re.search(r"^python3 -I - \"\$ROOT/limit/AGENTS\.md\" <<'PY'\n(.*?)^PY$", self.PROBE, re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(generator, "the probe no longer generates limit/AGENTS.md the way this test reads")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "AGENTS.md"
            subprocess.run([sys.executable, "-I", "-c", generator.group(1), str(target)], check=True)
            raw = target.read_bytes()
        return {m.group(1).decode(): m.end() for m in re.finditer(rb"ZEBRA-LIMIT-([A-Z]+)", raw)}

    def expected_seen(self, harness: str) -> list[str]:
        line = re.search(rf'^\s*"{harness} limit"\)\s*echo "([^"]*)" ;;$', self.PROBE, re.MULTILINE)
        self.assertIsNotNone(line, f"no recorded answer for the {harness} limit case")
        return [word[len("ZEBRA-LIMIT-"):] for word in line.group(1).split()]

    def test_each_recorded_bracket_is_the_last_marker_seen_and_the_first_unseen(self) -> None:
        ends = self.marker_ends()
        order = sorted(ends, key=ends.get)
        self.assertEqual(order, ["START", "TWENTYTHREE", "TWENTYFIVE", "THIRTYONE", "THIRTYFOUR"])
        record = json.loads((REPO / "references" / "primer-chain.json").read_text(encoding="utf-8"))["harnesses"]
        doc = (REPO / "references" / "primer-chain.md").read_text(encoding="utf-8")
        for harness, name, sentence in (("codex", "Codex", "the chain is cut between {} and {} bytes"),
                                        ("antigravity", "Antigravity", "a file is cut between {} and {} bytes")):
            seen = self.expected_seen(harness)
            self.assertEqual(sorted(seen, key=ends.get), order[:len(seen)], f"{harness}: the markers seen are not the first ones in the file")
            self.assertLess(len(seen), len(order), f"{harness}: no marker is left unseen, so the cut has no upper bound")
            low, high = f"{ends[order[len(seen) - 1]]:,}", f"{ends[order[len(seen)]]:,}"
            self.assertIn(sentence.format(low, high), record[harness]["confirmed_by_the_probe"])
            self.assertIn(f"- {name}'s cut, which fell between {low} and {high} bytes", doc)


if __name__ == "__main__":
    unittest.main(verbosity=1)
