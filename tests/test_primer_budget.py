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
        # Codex's config changes the budget; no test may read the real one.
        self.codex = self.root / "codex-home"
        previous = os.environ.get("CODEX_HOME")
        os.environ["CODEX_HOME"] = str(self.codex)
        self.addCleanup(lambda: os.environ.pop("CODEX_HOME") if previous is None else os.environ.__setitem__("CODEX_HOME", previous))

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

    def test_a_repo_under_the_home_folder_is_counted_in_full(self) -> None:
        # Round 2: a user-level filter keyed on the home path dropped every project
        # file of a repo that lives under the home folder, and reported 0 bytes.
        self.repo("home/code/repo")
        self.write("home/code/repo/AGENTS.md", filler(20001))
        self.write("home/code/repo/sub/AGENTS.md", filler(20001))
        previous = os.environ.get("HOME")
        os.environ["HOME"] = str(self.root / "home")
        self.addCleanup(lambda: os.environ.pop("HOME") if previous is None else os.environ.__setitem__("HOME", previous))
        (finding,) = [f for f in primer_budget.check(self.root / "home/code/repo/sub", RULES, top=self.root) if f["harness"] == "codex"]
        self.assertEqual((finding["bytes"], finding["level"]), (40002, "over-limit"))

    def test_user_level_files_are_not_counted(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md")
        self.write("codex-home/AGENTS.md")
        self.assertEqual(self.loaded("codex", "r"), ["r/AGENTS.md"])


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

    def test_an_import_at_the_end_of_a_sentence_keeps_the_full_stop(self) -> None:
        self.repo("r")
        self.write("r/rules.md", "RULES")
        path = self.write("r/CLAUDE.md", "The rules are in @rules.md.\nNext line.\n")
        entry = self.claude()
        self.assertEqual([Path(p).name for p in entry["imports"]], ["rules.md"])
        text, _ = primer_budget.expand(path, 4)
        self.assertEqual(text, "The rules are in RULES.\nNext line.\n")

    def test_a_code_span_a_fence_and_a_quoted_path_are_not_imports(self) -> None:
        # Each line would be an import if the guard named beside it were removed:
        # the `@` follows a space, so only the span, fence or quote rule stops it.
        self.repo("r")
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
        self.repo("r")
        self.write("r/rules.md", filler(1000))
        text = "See (@rules.md), https://example.test/@rules.md and a/@rules.md.\n"
        self.write("r/CLAUDE.md", text)
        self.assertNotIn("imports", self.claude())

    def test_text_after_a_closed_fence_is_read_again(self) -> None:
        self.repo("r")
        self.write("r/rules.md", filler(1000))
        self.write("r/CLAUDE.md", "```\ncode\n```\nSee @rules.md here.\n")
        self.assertEqual([Path(p).name for p in self.claude()["imports"]], ["rules.md"])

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

    def test_antigravity_expands_nothing(self) -> None:
        self.repo("r")
        self.write("r/big.md", filler(30000))
        self.write("r/AGENTS.md", "check @big.md first\n")
        (entry,) = primer_budget.resolve("antigravity", self.root / "r", RULES, top=self.root)
        self.assertEqual(entry["bytes"], len("check @big.md first\n"))

    def test_codex_expands_nothing(self) -> None:
        self.repo("r")
        self.write("r/rules.md", filler(1000))
        self.write("r/AGENTS.md", "@rules.md\n")
        (entry,) = primer_budget.resolve("codex", self.root / "r", RULES, top=self.root)
        self.assertEqual(entry["bytes"], len("@rules.md\n"))

    def level(self, cwd: str, harness: str) -> str:
        return {f["harness"]: f["level"] for f in primer_budget.check(self.root / cwd, RULES, top=self.root)}[harness]


class WhereTheFilesAre(Tree):
    def test_claude_code_reads_dot_claude_and_it_suppresses_the_agents_fallback(self) -> None:
        # Probed: with .claude/CLAUDE.md and AGENTS.md present, the session saw only the former.
        self.repo("r")
        self.write("r/AGENTS.md")
        self.write("r/.claude/CLAUDE.md")
        self.assertEqual(self.loaded("claude-code", "r"), ["r/.claude/CLAUDE.md"])

    def test_claude_code_reads_dot_claude_from_a_folder_above(self) -> None:
        # Probed: started in sub/, the session saw the parent's .claude/CLAUDE.md and not sub/AGENTS.md.
        self.repo("r")
        self.write("r/.claude/CLAUDE.md")
        self.write("r/sub/AGENTS.md")
        self.assertEqual(self.loaded("claude-code", "r/sub"), ["r/.claude/CLAUDE.md"])

    def test_the_user_level_claude_file_is_not_a_project_file(self) -> None:
        # Round 3: for a repo under the home folder, the walk up reached ~/.claude/CLAUDE.md,
        # counted it, and let it suppress the project's AGENTS.md. It is the owner's file.
        self.repo("home/code/repo")
        self.write("home/.claude/CLAUDE.md", "user\n")
        self.write("home/code/repo/AGENTS.md", "line\n" * 201)
        previous = os.environ.get("HOME")
        os.environ["HOME"] = str(self.root / "home")
        self.addCleanup(lambda: os.environ.pop("HOME") if previous is None else os.environ.__setitem__("HOME", previous))
        self.assertEqual(self.loaded("claude-code", "home/code/repo"), ["home/code/repo/AGENTS.md"])
        (finding,) = [f for f in primer_budget.check(self.root / "home/code/repo", RULES, top=self.root) if f["harness"] == "claude-code"]
        self.assertEqual(finding["level"], "over-target")

    def test_antigravity_reads_the_dot_agents_copies_as_plain_files(self) -> None:
        self.repo("r")
        self.write("r/.agents/AGENTS.md")
        self.assertEqual(self.loaded("antigravity", "r"), ["r/.agents/AGENTS.md"])


class NotCounted(Tree):
    """A rules folder or an Antigravity include is seen and never interpreted: the
    result is `partial`, whatever the folder's files say about themselves."""

    def finding(self, cwd: str, harness: str) -> dict:
        return next(f for f in primer_budget.check(self.root / cwd, RULES, top=self.root) if f["harness"] == harness)

    def test_a_rules_folder_makes_the_result_partial_and_is_not_counted(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", filler(1000))
        self.write("r/CLAUDE.md", filler(1000))
        self.assertEqual(self.finding("r", "antigravity")["level"], "ok")
        self.assertEqual(self.finding("r", "claude-code")["level"], "ok")
        # Whatever its frontmatter says, and however deep it sits: 30 KB that is not counted.
        self.write("r/.agents/rules/frontend/react.md", "---\ntrigger: always_on # every session\n---\n" + filler(30000))
        self.write("r/.claude/rules/style.md", filler(30000))
        for harness, folder in (("antigravity", ".agents/rules/"), ("claude-code", ".claude/rules/")):
            with self.subTest(harness=harness):
                finding = self.finding("r", harness)
                self.assertEqual((finding["level"], finding["bytes"]), ("partial", 1000))
                self.assertIn(f"Not counted: the rules folder {folder}", finding["detail"])
                self.assertIn("floor", finding["detail"])
        self.assertEqual(self.finding("r", "codex")["level"], "ok")

    def test_an_empty_rules_folder_changes_nothing(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md")
        (self.root / "r/.agents/rules").mkdir(parents=True)
        self.assertEqual(self.finding("r", "antigravity")["level"], "ok")

    def test_a_rules_folder_in_a_folder_above_is_seen_by_both(self) -> None:
        # Fresh round 1: Claude Code's rules were looked for in the start folder only, so a
        # session started in a subfolder printed ok. A session there does load the parent's rules.
        self.repo("r")
        self.write("r/AGENTS.md")
        self.write("r/CLAUDE.md")
        self.write("r/.agents/rules/a.md")
        self.write("r/.claude/rules/a.md")
        (self.root / "r/sub").mkdir()
        self.assertEqual(self.finding("r/sub", "antigravity")["level"], "partial")
        self.assertEqual(self.finding("r/sub", "claude-code")["level"], "partial")
        script = [sys.executable, "-I", str(REPO / "scripts" / "primer_budget.py"), "check", "--top", str(self.root),
                  "--workspace", str(self.root / "r/sub"), "--strict"]
        self.assertEqual(subprocess.run(script, capture_output=True).returncode, 3)

    def test_rules_behind_a_linked_folder_and_with_an_upper_case_suffix_are_seen(self) -> None:
        self.repo("r")
        self.write("r/CLAUDE.md")
        self.write("shared/team.md")
        (self.root / "r/.claude/rules").mkdir(parents=True)
        self.assertEqual(self.finding("r", "claude-code")["level"], "ok")
        (self.root / "r/.claude/rules/shared").symlink_to(self.root / "shared", target_is_directory=True)
        self.assertEqual(self.finding("r", "claude-code")["level"], "partial")
        (self.root / "r/.claude/rules/shared").unlink()
        self.write("r/.claude/rules/STYLE.MD")
        self.assertEqual(self.finding("r", "claude-code")["level"], "partial")

    def test_a_linked_folder_that_loops_back_ends(self) -> None:
        self.repo("r")
        self.write("r/CLAUDE.md")
        (self.root / "r/.claude/rules").mkdir(parents=True)
        (self.root / "r/.claude/rules/loop").symlink_to(self.root / "r/.claude/rules", target_is_directory=True)
        self.assertEqual(self.finding("r", "claude-code")["level"], "ok")

    def test_a_primer_over_the_line_target_with_a_rules_folder_is_partial(self) -> None:
        # Over the target is advice; with rules present the truthful level is partial.
        self.repo("r")
        self.write("r/CLAUDE.md", "line\n" * 250)
        self.assertEqual(self.finding("r", "claude-code")["level"], "over-target")
        self.write("r/.claude/rules/a.md")
        finding = self.finding("r", "claude-code")
        self.assertEqual(finding["level"], "partial")
        self.assertIn("loads 250 lines", finding["detail"])

    def test_a_harness_that_finds_no_primer_is_none_and_never_ok(self) -> None:
        self.repo("r")
        self.write("r/CLAUDE.md")
        finding = self.finding("r", "codex")
        self.assertEqual((finding["level"], finding["detail"]), ("none", "finds no primer file here"))
        self.write("r/.agents/rules/a.md")
        self.assertEqual(self.finding("r", "antigravity")["level"], "partial")

    def test_a_workspace_that_does_not_exist_exits_2(self) -> None:
        script = [sys.executable, "-I", str(REPO / "scripts" / "primer_budget.py"), "check", "--workspace", str(self.root / "nowhere")]
        result = subprocess.run(script, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("is not a folder", result.stderr)

    def test_an_antigravity_include_makes_the_result_partial(self) -> None:
        self.repo("r")
        self.write("r/big.md", filler(30000))
        self.write("r/AGENTS.md", "@[Rules](big.md)\n")
        finding = self.finding("r", "antigravity")
        self.assertEqual((finding["level"], finding["bytes"]), ("partial", len("@[Rules](big.md)\n")))
        self.assertIn("`@[label](path)` includes in AGENTS.md", finding["detail"])
        self.write("r/AGENTS.md", "Write `@[Rules](big.md)` to include a file.\n")   # in a code span: not an include
        self.assertEqual(self.finding("r", "antigravity")["level"], "ok")

    def test_over_limit_stays_over_limit_and_still_names_what_is_not_counted(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", filler(30000))
        self.write("r/.agents/rules/a.md")
        finding = self.finding("r", "antigravity")
        self.assertEqual(finding["level"], "over-limit")
        self.assertIn("Not counted", finding["detail"])

    def test_strict_exits_3_for_partial_and_1_for_over_limit(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", filler(1000))
        script = [sys.executable, "-I", str(REPO / "scripts" / "primer_budget.py"), "check", "--top", str(self.root),
                  "--workspace", str(self.root / "r")]
        self.assertEqual(subprocess.run([*script, "--strict"], capture_output=True).returncode, 0)
        self.write("r/.agents/rules/a.md")
        self.assertEqual(subprocess.run([*script, "--strict"], capture_output=True).returncode, 3)
        self.assertEqual(subprocess.run(script, capture_output=True).returncode, 0)
        self.write("r/AGENTS.md", filler(40000))
        self.assertEqual(subprocess.run([*script, "--strict"], capture_output=True).returncode, 1)


class CodexConfig(Tree):
    def levels(self) -> dict:
        return {f["harness"]: f for f in primer_budget.check(self.root / "r", RULES, top=self.root)}

    def test_project_doc_max_bytes_replaces_the_budget_and_the_output_says_so(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", filler(40000))
        self.assertEqual(self.levels()["codex"]["level"], "over-limit")
        self.write("codex-home/config.toml", "project_doc_max_bytes = 65536\n")
        finding = self.levels()["codex"]
        self.assertEqual(finding["level"], "ok")
        self.assertIn("65,536 bytes (project_doc_max_bytes in config.toml)", finding["detail"])
        self.write("codex-home/config.toml", "project_doc_max_bytes = 20000\n")
        self.write("r/AGENTS.md", filler(25000))
        self.assertEqual(self.levels()["codex"]["level"], "over-limit")

    def test_a_budget_that_is_not_a_positive_whole_number_is_ignored_and_the_output_says_so(self) -> None:
        # 33,000 bytes: over the default 32,768. Each bad value below would, if it
        # were taken as the budget, either pass this file or fail it for another reason.
        self.repo("r")
        self.write("r/AGENTS.md", filler(33000))
        for text in ('"65536"', "0", "-5", "true", "65536.5"):
            with self.subTest(value=text):
                self.write("codex-home/config.toml", f"project_doc_max_bytes = {text}\n")
                finding = self.levels()["codex"]
                self.assertEqual(finding["level"], "over-limit")
                self.assertIn("shares 32,768 bytes", finding["detail"])
                self.assertIn("is not a positive whole number", finding["detail"])

    def test_a_config_that_is_not_toml_falls_back_and_says_so(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md", filler(33000))
        self.write("codex-home/config.toml", "not toml at all ===\n")
        finding = self.levels()["codex"]
        self.assertEqual(finding["level"], "over-limit")
        self.assertIn("config.toml could not be read", finding["detail"])

    def test_fallback_file_names_are_not_read_and_make_the_result_partial(self) -> None:
        # Fresh round 1: with TEAM.md configured and present, the script printed
        # "ok: loads no primer file here" while Codex would load 40 KB.
        self.repo("r")
        self.write("r/TEAM.md", filler(40001))
        self.assertEqual(self.levels()["codex"]["level"], "none")
        self.write("codex-home/config.toml", 'project_doc_fallback_filenames = ["TEAM.md"]\n')
        self.assertEqual(self.loaded("codex", "r"), [])
        finding = self.levels()["codex"]
        self.assertEqual(finding["level"], "partial")
        self.assertIn("project_doc_fallback_filenames", finding["detail"])
        self.write("codex-home/config.toml", "project_doc_fallback_filenames = []\n")
        self.assertEqual(self.levels()["codex"]["level"], "none")

    def test_user_level_files_are_not_counted(self) -> None:
        self.repo("r")
        self.write("r/AGENTS.md")
        self.write("codex-home/AGENTS.md")
        self.assertEqual(self.loaded("codex", "r"), ["r/AGENTS.md"])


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
