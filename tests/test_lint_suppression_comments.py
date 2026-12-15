#!/usr/bin/env -S python3 -I
"""Hermetic unit & regression tests for scripts/lint_suppression_comments.py."""
from __future__ import annotations

import importlib.util
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

_HERE = pathlib.Path(__file__).resolve().parents[1] / "scripts"

_SPEC = importlib.util.spec_from_file_location(
    "lint_suppression_comments",
    _HERE / "lint_suppression_comments.py",
)
assert _SPEC is not None and _SPEC.loader is not None
lint = importlib.util.module_from_spec(_SPEC)
sys.modules["lint_suppression_comments"] = lint
_SPEC.loader.exec_module(lint)

_LTW_SPEC = importlib.util.spec_from_file_location(
    "lint_test_weakening",
    _HERE / "lint_test_weakening.py",
)
assert _LTW_SPEC is not None and _LTW_SPEC.loader is not None
ltw = importlib.util.module_from_spec(_LTW_SPEC)
sys.modules["lint_test_weakening"] = ltw
_LTW_SPEC.loader.exec_module(ltw)

def _make_diff(path: str, body_lines: list[str], old_start: int = 10, new_start: int = 10) -> str:
    added = sum(1 for ln in body_lines if ln.startswith("+") or ln.startswith(" "))
    removed = sum(1 for ln in body_lines if ln.startswith("-") or ln.startswith(" "))
    header = [
        f"diff --git a/{path} b/{path}",
        f"--- a/{path}",
        f"+++ b/{path}",
        f"@@ -{old_start},{removed} +{new_start},{added} @@",
    ]
    return "\n".join(header + body_lines) + "\n"


def _init_git_repo(td: str) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", "-C", td, *args], check=True, capture_output=True)

    git("init", "-b", "main")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")


class SuppressionLintTests(unittest.TestCase):
    def setUp(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        isolated = patch.dict(os.environ, env, clear=True)
        isolated.start()
        self.addCleanup(isolated.stop)

    def test_git_mode_requires_merge_base_and_both_blob_reads(self):
        diff = _make_diff("test_app.py", ["-x = 1", "+x = 2"], 20, 20)
        def success(data):
            return subprocess.CompletedProcess([], 0, data, b"")

        failure = subprocess.CompletedProcess([], 1, b"", b"read error")
        for probe in (1, 2, 3):
            for error in (failure, subprocess.TimeoutExpired("git", 30)):
                with self.subTest(probe=probe, error=error):
                    replies = [success(diff.encode()), success(b"a" * 40 + b"\n"),
                               success(b"\n" * 20), success(b"\n" * 20)]
                    replies[probe] = error
                    with patch.object(ltw.subprocess, "run", side_effect=replies):
                        self.assertEqual(ltw.main(["--base", "main"]), 2)

    def test_regex_as_unbraced_control_body(self):
        for prefix in ("if (ok())", "while (cond)", "for (;;)"):
            diff = _make_diff("app.ts", [f"+{prefix} /`/.test(s);", "+// @ts-ignore"])
            self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["ts-ignore"])

    def test_tsx_tag_and_type_boundaries(self):
        for lines in (
            ["+const el = <Table<Row>>Don't forget</Table>;"],
            ["+const el = <Table<List<Row>>>Press `</Table>;"],
            ["+const el = <div a={1} / >;"],
            ["+export interface Callable {", "+  <T>(x: T): T;", "+}"],
            ["+export type Identity = <T>(", "+  value: T,", "+) => T;"],
            ["+const f = <T", "+  extends object>(obj: T) => obj;"],
            ["+const f = <T", "+  extends Array<U>", "+>(obj: T) => obj;"],
            ["+type RenderFn = <Row>(row: Row) => React.ReactNode;", "+const el = <Row>cell</Row>;"],
            ["+interface Renderer { <Item>(item: Item): void; }", "+const el = <Item>cell</Item>;"],
            ["+type F = <T>", "+  (x: T) => T;"],
            ["+type First = <T>(values: Array<T>) => T;"],
            ["+type MapFn = <T>(", "+  fn: (item: T) => Array<T>", "+) => T;"],
        ):
            with self.subTest(lines=lines):
                diff = _make_diff("app.tsx", lines + ["+// @ts-ignore"])
                self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["ts-ignore"])

    def test_case_pattern_does_not_close_command_substitution(self):
        diff = _make_diff("run.sh", [
            '+x="$(case "$a" in', '+  foo)', '+    # shellcheck disable=SC2086',
            """+    echo "don't" ;;""", '+esac)"', '+# shellcheck disable=SC2086', '+echo $x',
        ])
        self.assertEqual([hit.line_no for hit in lint.lint_diff(diff)], [12, 15])

    def test_shellcheck_multiple_options(self):
        diff = _make_diff("run.sh", [
            "+# shellcheck shell=bash disable=SC2086",
            "+# shellcheck source=/dev/null disable=SC1091",
            "+# shellcheck shell=bash source=/dev/null disable=SC2086,SC1091",
            "+# shellcheck source=disable=SC2086",
            "+# shellcheck options can include disable=SC2086",
        ])
        self.assertEqual([hit.line_no for hit in lint.lint_diff(diff)], [10, 11, 12])

    def test_mixed_case_noqa_codes_do_not_get_import_exemption(self):
        for codes, category in (("E402, f401, ble001", "blind-except-noqa"),
                                ("E402 f401", "added-noqa"), ("e402, F401", "added-noqa")):
            diff = _make_diff("app.py", [f"+import os  # noqa: {codes}"])
            self.assertEqual([hit.category for hit in lint.lint_diff(diff)], [category])

    def test_arithmetic_grouping_cannot_start_a_heredoc(self):
        for expr in ("x=$(( (a + (b)) << 2 ))", "(( mask = (a + (b)) << 2 ))"):
            diff = _make_diff("run.sh", ["+" + expr, "+# shellcheck disable=SC2086", "+echo $x"])
            self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["shellcheck-disable"])

    def test_shell_parameter_defaults_are_literal(self):
        for default in ("<<EOF", " # bar", " # shellcheck disable=SC2034"):
            diff = _make_diff("run.sh", [
                '+x="${foo:-' + default + '}"', "+f() { echo ok; }",
                "+# shellcheck disable=SC2034", "+y=1",
            ])
            self.assertEqual([hit.line_no for hit in lint.lint_diff(diff)], [12])

    def test_js_division_and_regex_across_lines(self):
        for operand in ("total", "values[0]", "getTotal()", "'42'", "`42`", "100"):
            diff = _make_diff("app.js", [f"+const average = {operand}", "+  /* units */",
                                          "+  / count; // eslint-disable-line no-undef"])
            self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["eslint-disable"])
        regex = _make_diff("app.js", ["+const pattern =", "+  /['\"]/; // eslint-disable-line no-undef"])
        self.assertEqual([hit.category for hit in lint.lint_diff(regex)], ["eslint-disable"])

    def test_multiline_tsx_generics_do_not_open_jsx(self):
        for params in ("T extends object", "T extends Map<K, V>", "T = string", "T, U", "const T extends string"):
            with self.subTest(params=params):
                diff = _make_diff("app.tsx", [f"+const f = <{params}>", "+  (x:T) => x;",
                                              "+// @ts-ignore", "+const z = f(42);"])
                self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["ts-ignore"])

    def test_ts_non_null_division_and_prefix_negation(self):
        for expression in ("total!", "values[0]!", "getTotal()!", "total!!"):
            with self.subTest(expression=expression):
                diff = _make_diff("app.ts", [
                    f"+const average = {expression} / count; // eslint-disable-line no-unused-vars",
                    f"+const next = {expression}", "+  / count; /* eslint-disable-line no-unused-vars */",
                ])
                self.assertEqual([hit.line_no for hit in lint.lint_diff(diff)], [10, 12])
        control = _make_diff("app.ts", ["+const valid = !/['\"]/.test(x); // eslint-disable-line"])
        self.assertEqual([hit.category for hit in lint.lint_diff(control)], ["eslint-disable"])

    def test_ansi_c_shell_strings_escape_apostrophes(self):
        for path in ("run.sh", "run.bash", "run.zsh"):
            diff = _make_diff(path, [
                r"+echo $'don\'t'", "+# shellcheck disable=SC2086", "+echo $x",
                r"+echo $'don\'t", "+# shellcheck disable=SC1000", "+panic'",
                "+# shellcheck disable=SC2034", "+unused=1",
            ])
            self.assertEqual([hit.line_no for hit in lint.lint_diff(diff)], [11, 16])

    def test_nested_shell_expansions_restore_outer_quotes(self):
        for expression in (
            """echo "${x:-don't}" """,
            """s="${s//'/}" """,
            """x="$(grep "foo's" file)" """,
            """x="${var:-"a'b"}" """,
            """x="$(echo "${var:-"a'b"}")" """,
            """x="$(\ngrep "foo's" file\n)" """,
        ):
            with self.subTest(expression=expression):
                lines = ["+" + line for line in expression.splitlines()]
                diff = _make_diff("run.sh", lines + ["+# shellcheck disable=SC2086", "+echo $x"])
                self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["shellcheck-disable"])

    def test_git_encoding_and_paths_follow_ownership_from_subdirectory(self):
        with tempfile.TemporaryDirectory() as td:
            _init_git_repo(td)
            root = pathlib.Path(td)
            def git(*args):
                subprocess.run(["git", *args], cwd=td, check=True, capture_output=True)
            git("config", "diff.relative", "true")
            legacy = root / "legacy.py"
            legacy.write_bytes(b"# coding: latin-1\ns = 'caf\xe9'\n")
            git("add", ".")
            git("commit", "-qm", "seed")
            sub = root / "sub"
            sub.mkdir()
            legacy.rename(sub / "test_latin1.py")
            (sub / "app.py").write_text("x = 1\n")
            (root / "outside.py").write_text("x = 1  # noqa\n")
            git("add", "-A")
            git("commit", "-qm", "move")
            self.assertEqual(lint.main(["--base", "HEAD^", "--repo", td]), 1)
            self.assertEqual(lint.main(["--base", "HEAD^", "--repo", str(sub)]), 1)
            (sub / "test_latin1.py").rename(sub / "production.py")
            git("add", "-A")
            self.assertEqual(lint.main(["--worktree", "--repo", td]), 2)
            git("commit", "-qm", "promote")
            self.assertEqual(lint.main(["--base", "HEAD^", "--repo", td]), 2)

    def test_parenthesized_jsx_children_remain_literal(self):
        diff = _make_diff("app.tsx", [
            "+const el = <div>", "+  <p>", "+    (Note) // @ts-ignore",
            "+  </p>", "+  Matches paths under src/*.", "+</div>;", "+// @ts-ignore",
        ])
        self.assertEqual([hit.line_no for hit in lint.lint_diff(diff)], [16])

    def test_worktree_skips_binary_assets_and_preserves_context(self):
        with tempfile.TemporaryDirectory() as td:
            _init_git_repo(td)
            root = pathlib.Path(td)
            (root / "photo.png").write_bytes(b"\x89PNG\x00")
            (root / "app.py").write_text('s = """\n' + 'text\n' * 10 + '"""\n')
            subprocess.run(["git", "add", "."], cwd=td, check=True)
            subprocess.run(["git", "commit", "-qm", "seed"], cwd=td, check=True)
            (root / "photo.png").write_bytes(b"\x89PNG\x00\xff")
            (root / "app.py").write_text('s = """\n' + 'text\n' * 10 + '# noqa\n"""\n')
            args = ["--worktree", "--repo", td]
            self.assertEqual(lint.main(args), 0)
            with (root / "app.py").open("a") as file:
                file.write("x = 1  # noqa\n")
            self.assertEqual(lint.main(args), 1)

    def test_division_after_keyword_property(self):
        for member in ("of", "data.return", "data?.return", "stats. delete"):
            diff = _make_diff("app.js", [f"+const growth = {member} / 100; // eslint-disable-line"])
            self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["eslint-disable"])

    def test_dev_null_header_cannot_contribute_lines(self):
        for diff in ("--- a/app.py\n+++ /dev/null\n@@ -0,0 +1 @@\n+x = 1 # noqa\n",
                     "--- /dev/null\n+++ b/app.py\n@@ -1 +0,0 @@\n-x = 1\n"):
            with self.assertRaises(lint.PatchParseError):
                lint.lint_diff(diff)
        self.assertEqual(lint.lint_diff("--- a/app.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x = 1\n"), [])

    def test_postfix_division_preserves_comment(self):
        for op in ("++", "--"):
            diff = _make_diff("app.js", [f"+let x = i{op} / 2; // eslint-disable-line no-plusplus"])
            self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["eslint-disable"])

    def test_js_continued_quotes_preserve_literal_and_trailing_comment(self):
        for quote in ("'", '"'):
            diff = _make_diff("app.js", [f"+const x = {quote}one\\", "+// @ts-ignore\\",
                                         f"+two{quote}; // eslint-disable-line"])
            self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["eslint-disable"])

    def test_git_metadata_cannot_reclassify_a_text_hunk(self):
        header = "diff --git a/a.js b/a.js\n"
        body = "--- a/a.js\n+++ b/a.js\n@@ -0,0 +1 @@\n+// eslint-disable\n"
        for metadata in ("deleted file mode 100644", "rename to test_a.js", "copy to test_a.js"):
            with self.assertRaises(lint.PatchParseError):
                lint.lint_diff(header + body + metadata + "\n")
        with self.assertRaises(lint.PatchParseError):
            lint.lint_diff(header + "deleted file mode 100644\n" + body)
        deletion = "--- a/a.js\n+++ /dev/null\n@@ -1 +0,0 @@\n-// eslint-disable\n"
        self.assertEqual(lint.lint_diff(header + "deleted file mode 100644\n" + deletion), [])

    def test_move_metadata_requires_both_paths(self):
        header = "diff --git a/app.py b/new.py\n"
        for paths in ("rename to new.py", "copy to new.py", "rename from app.py\ncopy to new.py"):
            with self.assertRaises(lint.PatchParseError):
                lint.lint_diff(header + paths + "\n")

    def test_export_default_regex_does_not_open_template(self):
        diff = _make_diff("pattern.ts", ["+export default /[`]/;", "+// @ts-ignore", "+missing();"])
        self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["ts-ignore"])

    def test_changed_moves_require_content(self):
        for operation in ("copy", "rename"):
            head = "diff --git a/app.py b/new.py\n"
            paths = f"{operation} from app.py\n{operation} to new.py\n"
            self.assertEqual(lint.lint_diff(head + "similarity index 100%\n" + paths), [])
            for change in ("similarity index 80%", "dissimilarity index 20%", "index abc1234..def1234"):
                incomplete = head + change + "\n" + paths
                for suffix in ("", "diff --git a/b b/b\nold mode 100644\nnew mode 100755\n"):
                    with self.assertRaises(lint.PatchParseError):
                        lint.lint_diff(incomplete + suffix)
                body = "--- a/app.py\n+++ b/new.py\n@@ -0,0 +1 @@\n+x = 1  # noqa\n"
                self.assertEqual(len(lint.lint_diff(incomplete + body)), 1)

    def test_patch_headers_require_a_filename(self):
        for old, new in (("a/app.py", "b/"), ("a/", "b/app.py"), ("", "b/app.py"),
                         ("a/app.py", '"b/"'), ("a/app.py", "b/src/")):
            diff = f"--- {old}\n+++ {new}\n@@ -0,0 +1,1 @@\n+x = 1  # noqa\n"
            with self.subTest(old=old, new=new), self.assertRaises(lint.PatchParseError):
                lint.lint_diff(diff)

    def test_shared_parser_rejects_truncated_patch_and_empty_base(self):
        for name in ("lint_suppression_comments.py", "lint_test_weakening.py"):
            for args in (["--diff-file", "-"], ["--base", ""]):
                proc = subprocess.run([sys.executable, "-I", str(_HERE / name), *args],
                                      input=b"--- a/app.py\n+++ b/app.py\n", capture_output=True)
                self.assertEqual(proc.returncode, 2, proc.stderr)

    def test_new_file_index_requires_content_except_empty_blob(self):
        header = "diff --git a/app.py b/app.py\nnew file mode 100644\n"
        for suffix in ("", "index 0000000..d210f91\n"):
            with self.assertRaises(lint.PatchParseError):
                lint.lint_diff(header + suffix)
        self.assertEqual(lint.lint_diff(header + "index 0000000..e69de29\n"), [])
        self.assertEqual(lint.lint_diff(header.replace("new file", "deleted file")
                                        + "index e69de29..0000000\n"), [])

    def test_jsx_text_and_embedded_expressions(self):
        for path in ("app.tsx", "app.jsx", "app.js", "app.mjs", "app.cjs"):
            diff = _make_diff(path, [
                "+const el = <p>Don't forget</p>; // eslint-disable-line no-unused-vars",
                "+const nested = <>",
                "+  <em>Don't // @ts-ignore</em>",
                "+  {items.map(x => <b>{x}</b>)}",
                "+  {/* eslint-disable-next-line no-console */}",
                "+</>;",
            ])
            self.assertEqual([(hit.line_no, hit.category) for hit in lint.lint_diff(diff)],
                             [(10, "eslint-disable"), (14, "eslint-disable")])

    def test_test_checker_rejects_opaque_patches(self):
        for marker in ("Binary files a/test_app.py and b/test_app.py differ",
                       "GIT binary patch\nliteral 3\nabc", "GIT binary patch\nliteral 4\n+++ /dev/null"):
            patch_text = "diff --git a/test_app.py b/test_app.py\n" + marker + "\n"
            self.assertEqual(lint.lint_diff(patch_text), [])
            result = subprocess.run([sys.executable, "-I", str(_HERE / "lint_test_weakening.py"),
                                     "--diff-file", "-"], input=patch_text, text=True, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("uninspectable binary test diff", result.stderr)

    def test_both_git_checkers_force_text_for_their_own_sources(self):
        with tempfile.TemporaryDirectory() as td:
            _init_git_repo(td)
            root = pathlib.Path(td)

            def git(*args):
                subprocess.run(["git", *args], cwd=td, capture_output=True, check=True)

            (root / ".gitattributes").write_text("* -diff\n")
            git("add", ".")
            git("commit", "-qm", "attributes")
            git("switch", "-qc", "change")
            (root / "test_app.py").write_text("x = 1  # noqa\n")
            (root / "app.tsx").write_text("const el = <p>Don't forget</p>; // eslint-disable-line no-unused-vars\n")
            git("add", ".")
            git("commit", "-qm", "directives")
            args = ["--repo", td, "--base", "main"]
            self.assertEqual(ltw.main(args), 1)
            self.assertEqual(lint.main(args), 1)
            (root / "test_app.py").write_bytes(b"x = 1\x00\n")
            git("commit", "-qam", "binary")
            self.assertEqual(ltw.main(args), 2)

    def test_jsx_closing_tags_preserve_following_directives(self):
        for markup in ("<p>Hello</p>", "<><Widget /></>", "<UI.Text>x</UI.Text>",
                       "<span>(Don't forget)</span>", "<div>(`)</div>"):
            diff = _make_diff("view.tsx", [f"+const x = {markup}; // eslint-disable-line no-unused-vars"])
            self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["eslint-disable"])

    def test_shell_multiline_quote_ends_before_real_directive(self):
        for quote in ("'", '"'):
            diff = _make_diff("run.sh", [f"+printf '%s' {quote}", "+# shellcheck disable=SC2086",
                                         f"+{quote}", "+# shellcheck disable=SC2086"])
            self.assertEqual([hit.line_no for hit in lint.lint_diff(diff)], [13])

    def test_git_metadata_without_change_is_truncated(self):
        incomplete = "diff --git a/app.py b/app.py\nindex 1111111..2222222 100644\n"
        for suffix in ("", _make_diff("other.py", ["+x = 1"])):
            with self.assertRaises(lint.PatchParseError):
                lint.lint_diff(incomplete + suffix)
        mode = "diff --git a/app.py b/app.py\nold mode 100644\nnew mode 100755\n"
        self.assertEqual(lint.lint_diff(mode), [])

    def test_triple_slash_directive_and_shell_delimiter(self):
        ts = _make_diff("app.ts", ["+/// @ts-ignore", '+const x: number = "abc"'])
        self.assertEqual([hit.category for hit in lint.lint_diff(ts)], ["ts-ignore"])
        sh = _make_diff("run.sh", ["+cat <<END-DATA", "+# shellcheck disable=SC1111",
                                   "+END-DATA", "+# shellcheck disable=SC2086"])
        self.assertEqual([hit.line_no for hit in lint.lint_diff(sh)], [13])

    def test_arithmetic_command_is_not_a_heredoc(self):
        for lines in (["+(( mask = 1 << bits ))"], ["+((", "+mask = 1 << bits", "+))"]):
            diff = _make_diff("run.bash", lines + ["+# shellcheck disable=SC2086", "+echo $var"])
            self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["shellcheck-disable"])

    def test_binary_patch_and_final_newline_marker(self):
        with self.assertRaises(lint.PatchParseError):
            lint.lint_diff("diff --git a/app.py b/app.py\nGIT binary patch\nliteral 4\n+++ /dev/null\n")
        with self.assertRaises(lint.PatchParseError):
            lint.lint_diff("diff --git a/app.py b/app.py\nGIT binary patch\nliteral 3\nabc\n")
        patch_text = _make_diff("app.py", ["+x = 1"]) + "\\ No newline at end of file\n"
        self.assertEqual(lint.lint_diff(patch_text), [])

    def test_test_file_promoted_to_production(self):
        with tempfile.TemporaryDirectory() as td:
            _init_git_repo(td)
            root = pathlib.Path(td)
            (root / "test_app.py").write_text("x = 1\n" * 20)
            for args in (["add", "."], ["commit", "-qm", "test"], ["switch", "-qc", "move"],
                         ["mv", "test_app.py", "app.py"]):
                subprocess.run(["git", *args], cwd=td, check=True)
            with (root / "app.py").open("a") as file:
                file.write("y = 2  # noqa")
            subprocess.run(["git", "commit", "-qam", "move"], cwd=td, check=True)
            self.assertEqual(lint.main(["--repo", td, "--base", "main"]), 1)

    def test_binary_asset_is_out_of_scope_but_nul_source_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            _init_git_repo(td)
            root = pathlib.Path(td)
            (root / "image.png").write_bytes(b"\x89PNG\x00\xff")
            subprocess.run(["git", "add", "."], cwd=td, check=True)
            subprocess.run(["git", "commit", "-qm", "asset"], cwd=td, check=True)
            args = ["--repo", td, "--base", "0" * 40]
            self.assertEqual(lint.main(args), 0)
            (root / "app.py").write_bytes(b"x = 1\x00\n")
            subprocess.run(["git", "add", "."], cwd=td, check=True)
            subprocess.run(["git", "commit", "-qm", "source"], cwd=td, check=True)
            self.assertEqual(lint.main(args), 2)

    # ── Core suppression categories ────────────────────────────────────────────
    def test_python_bare_noqa_refused(self) -> None:
        diff = _make_diff("scripts/app.py", [" def run():", "+    x = risky()  # noqa"])
        findings = lint.lint_diff(diff)
        self.assertEqual([f.category for f in findings], ["bare-noqa"])
        self.assertIn("Fix:", findings[0].format())

    def test_python_blind_except_noqa_refused(self) -> None:
        diff = _make_diff(
            "scripts/app.py",
            [" try:", "     run()", "+except Exception:  # noqa: BLE001"],
        )
        findings = lint.lint_diff(diff)
        self.assertEqual([f.category for f in findings], ["blind-except-noqa"])

    def test_python_e402_scope_whitespace_codes_and_single_line_import(self) -> None:
        # Complete single-line import + sole E402 (with or without trailing lowercase prose) passes.
        ok_plain = _make_diff(
            "scripts/app.py",
            [" sys.path.append('.')", "+import helper  # noqa: E402"],
        )
        self.assertEqual(lint.lint_diff(ok_plain), [])

        ok_prose = _make_diff(
            "scripts/app.py",
            [
                " sys.path.insert(0, str(Path(__file__).resolve().parent))",
                "+from initiative_ledger import LedgerError  # noqa: E402  one strict parser for both ledgers",
            ],
        )
        self.assertEqual(lint.lint_diff(ok_prose), [])

        # Round-2 M6: space-separated codes, incomplete multiline import, file-wide ruff, non-import, mixed BLE001 refused.
        bad_space = _make_diff("scripts/app.py", ["+import os  # noqa: E402 F401"])
        self.assertEqual([f.category for f in lint.lint_diff(bad_space)], ["added-noqa"])

        bad_multiline_import = _make_diff("scripts/app.py", ["+from os import (  # noqa: E402"])
        self.assertEqual([f.category for f in lint.lint_diff(bad_multiline_import)], ["added-noqa"])

        bad_compound_stmt = _make_diff("scripts/app.py", ["+from os import thing; explode()  # noqa: E402"])
        self.assertEqual([f.category for f in lint.lint_diff(bad_compound_stmt)], ["added-noqa"])

        bad_filewide = _make_diff("scripts/app.py", ["+# ruff: noqa: E402", "+import os"])
        self.assertEqual([f.category for f in lint.lint_diff(bad_filewide)], ["added-noqa"])

        bad_non_import = _make_diff("scripts/app.py", ["+setup()  # noqa: E402"])
        self.assertEqual([f.category for f in lint.lint_diff(bad_non_import)], ["added-noqa"])

        bad_mixed = _make_diff("scripts/app.py", ["+import helper  # noqa: E402, F401"])
        self.assertEqual([f.category for f in lint.lint_diff(bad_mixed)], ["added-noqa"])

        bad_ble = _make_diff("scripts/app.py", ["+import helper  # noqa: E402, BLE001"])
        self.assertEqual([f.category for f in lint.lint_diff(bad_ble)], ["blind-except-noqa"])

    def test_python_type_ignore_bare_and_coded_refused(self) -> None:
        bare = _make_diff("scripts/app.py", ["+val = parse(raw)  # type: ignore"])
        self.assertEqual([f.category for f in lint.lint_diff(bare)], ["bare-type-ignore"])

        coded = _make_diff("scripts/app.py", ["+val = parse(raw)  # type: ignore[arg-type]"])
        self.assertEqual([f.category for f in lint.lint_diff(coded)], ["added-type-ignore"])

    # ── Round-2 B1: Binary classification / `-diff` `.gitattributes` bypass ────
    def test_r2_b1_binary_source_diff_fails_closed_and_base_forces_text(self) -> None:
        binary_patch = (
            "diff --git a/scripts/app.py b/scripts/app.py\n"
            "index 1111111..2222222 100644\n"
            "Binary files a/scripts/app.py and b/scripts/app.py differ\n"
        )
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "bin.diff"
            p.write_text(binary_patch, encoding="utf-8")
            self.assertEqual(lint.main(["--diff-file", str(p)]), 2)

            # In --base mode, a committed `.gitattributes` `-diff` entry MUST NOT hide a suppression.
            _init_git_repo(td)
            (pathlib.Path(td) / ".gitattributes").write_text("app.py -diff\n", encoding="utf-8")
            (pathlib.Path(td) / "app.py").write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", td, "add", ".gitattributes", "app.py"], check=True, capture_output=True)
            subprocess.run(["git", "-C", td, "commit", "-m", "init"], check=True, capture_output=True)
            subprocess.run(["git", "-C", td, "checkout", "-b", "feat"], check=True, capture_output=True)
            (pathlib.Path(td) / "app.py").write_text("x = 1\ntry:\n    pass\nexcept Exception:  # noqa: BLE001\n    pass\n", encoding="utf-8")
            subprocess.run(["git", "-C", td, "add", "app.py"], check=True, capture_output=True)
            subprocess.run(["git", "-C", td, "commit", "-m", "suppression"], check=True, capture_output=True)
            self.assertEqual(lint.main(["--base", "main", "--repo", td]), 1)

    # ── Round-1 B1: `+++ ` inside active hunk must NOT hijack file header ──────
    def test_r1_b1_prefix_increment_inside_hunk_does_not_disable_lint(self) -> None:
        diff = (
            "--- a/app.ts\n"
            "+++ b/app.ts\n"
            "@@ -10,0 +10,4 @@\n"
            "+let counter = 0;\n"
            "+++ counter;\n"
            "+// @ts-ignore\n"
            '+const a: number = "x";\n'
        )
        findings = lint.lint_diff(diff)
        self.assertEqual([f.category for f in findings], ["ts-ignore"])
        self.assertEqual(findings[0].path, "app.ts")
        self.assertEqual(findings[0].line_no, 12)

    # ── Round-1 M1 & Round-2 M1: Unified single-lexer full-blob pre-hunk state ─
    def test_pre_hunk_python_docstring_and_js_regex_with_backtick(self) -> None:
        standalone = (
            "diff --git a/scripts/doc.py b/scripts/doc.py\n"
            "--- a/scripts/doc.py\n"
            "+++ b/scripts/doc.py\n"
            "@@ -4,3 +4,4 @@\n"
            " line 3\n"
            " line 4\n"
            ' """\n'
            "+import unused  # noqa: F401\n"
        )
        self.assertEqual([f.category for f in lint.lint_diff(standalone)], ["added-noqa"])

        with tempfile.TemporaryDirectory() as td:
            _init_git_repo(td)
            doc_py = pathlib.Path(td) / "doc.py"
            doc_py.write_text('"""\nline 1\nline 2\nline 3\nline 4\n"""\n', encoding="utf-8")
            app_ts = pathlib.Path(td) / "app.ts"
            app_ts.write_text("const re = /`/;\nconst a = 1;\nconst b = 2;\nconst c = 3;\nconst d = 4;\n", encoding="utf-8")
            subprocess.run(["git", "-C", td, "add", "doc.py", "app.ts"], check=True, capture_output=True)
            subprocess.run(["git", "-C", td, "commit", "-m", "init"], check=True, capture_output=True)
            subprocess.run(["git", "-C", td, "checkout", "-b", "feat"], check=True, capture_output=True)
            doc_py.write_text('"""\nline 1\nline 2\nline 3\nline 4\n"""\nimport unused  # noqa: F401\n', encoding="utf-8")
            app_ts.write_text(
                "const re = /`/;\nconst a = 1;\nconst b = 2;\nconst c = 3;\nconst d = 4;\n// @ts-ignore\nconst bad: number = 'x';\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "-C", td, "add", "doc.py", "app.ts"], check=True, capture_output=True)
            subprocess.run(["git", "-C", td, "commit", "-m", "add suppressions"], check=True, capture_output=True)

            diff_text = lint._git_diff("main", td)
            findings = lint.lint_diff(diff_text, blob_reader=lint._GitNewBlobReader(repo=td))
            self.assertEqual([(f.path, f.category) for f in findings], [("app.ts", "ts-ignore"), ("doc.py", "added-noqa")])

    # ── Round-1 M2, Round-2 M2, & Minor-1/2: Rust attributes & strings ─────────
    def test_rust_multiline_crossline_attributes_multiline_strings_and_granularity(self) -> None:
        multiline = _make_diff(
            "crates/flow/src/lib.rs",
            [
                "+#[allow(",
                "+    clippy::unwrap_used,",
                "+)]",
                "+fn f() {}",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(multiline)], ["rust-allow-lint"])

        # Round-2 M2: `#` on one line, `[allow(dead_code)]` on the next.
        crossline = _make_diff(
            "crates/flow/src/lib.rs",
            [
                "+#",
                "+[allow(dead_code)]",
                "+fn g() {}",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(crossline)], ["rust-allow-lint"])

        # Ordinary multiline Rust string containing `#[allow(dead_code)]` must NOT false-positive.
        multiline_str = _make_diff(
            "crates/flow/src/lib.rs",
            [
                '+const DOC: &str = "line 1',
                "+#[allow(dead_code)]",
                '+line 3";',
            ],
        )
        self.assertEqual(lint.lint_diff(multiline_str), [])

        # Comment-only addition inside an existing multiline risky attribute must NOT false-positive.
        comment_only_in_existing = _make_diff(
            "crates/flow/src/lib.rs",
            [
                " #[allow(",
                "     dead_code,",
                "+    // more information",
                " )]",
                " fn h() {}",
            ],
        )
        self.assertEqual(lint.lint_diff(comment_only_in_existing), [])
        benign = comment_only_in_existing.replace("// more information", "missing_docs,")
        self.assertEqual(lint.lint_diff(benign), [])

        # Adding a risky lint inside an existing multiline `#[allow(...)]` MUST trigger.
        added_into_existing = _make_diff(
            "crates/flow/src/lib.rs",
            [
                " #[allow(",
                "     missing_docs,",
                "+    clippy::unwrap_used,",
                " )]",
                " fn h() {}",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(added_into_existing)], ["rust-allow-lint"])

        # Minor-2: one preceding exemption authorizes only ONE attribute on the next line.
        two_attrs_one_exempt = _make_diff(
            "crates/flow/src/lib.rs",
            [
                "+// allow-suppression: FFI callback signature fixed upstream (BRO-4470)",
                "+#[allow(dead_code)] #[allow(unused)] fn f() {}",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(two_attrs_one_exempt)], ["rust-allow-lint"])

    # ── Round-1 M3: Git-quoted paths ───────────────────────────────────────────
    def test_git_quoted_path_not_bypassed(self) -> None:
        diff = (
            'diff --git "a/caf\\303\\251.py" "b/caf\\303\\251.py"\n'
            "--- /dev/null\n"
            '+++ "b/caf\\303\\251.py"\n'
            "@@ -0,0 +1,1 @@\n"
            "+x = 1  # noqa\n"
        )
        findings = lint.lint_diff(diff)
        self.assertEqual([f.category for f in findings], ["bare-noqa"])
        self.assertEqual(findings[0].path, "café.py")

    # ── Round-2 M3: JS/TS template interpolation `${...}` & JSDoc biome-ignore ─
    def test_js_regex_template_interpolation_and_jsdoc_biome_block(self) -> None:
        regex_diff = _make_diff(
            "packages/ui/src/a.js",
            ["+const r = /['\"]/; // eslint-disable-line no-unused-vars"],
        )
        self.assertEqual([f.category for f in lint.lint_diff(regex_diff)], ["eslint-disable"])

        tmpl_literal_only = _make_diff(
            "packages/ui/src/a.ts",
            [
                "+const s = `a",
                "+// @ts-ignore",
                "+`;",
            ],
        )
        self.assertEqual(lint.lint_diff(tmpl_literal_only), [])

        # Round-2 M3: `// @ts-ignore` inside `${ ... }` interpolation MUST be caught.
        tmpl_interp = _make_diff(
            "packages/ui/src/a.ts",
            [
                "+const s = `${",
                "+// @ts-ignore",
                "+missingName}`;",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(tmpl_interp)], ["ts-ignore"])

        # JSDoc-style `/** biome-ignore-all ... */` block directive MUST be caught.
        jsdoc_biome = _make_diff(
            "packages/ui/src/a.ts",
            ["+/** biome-ignore-all lint/suspicious/noExplicitAny: legacy */"],
        )
        self.assertEqual([f.category for f in lint.lint_diff(jsdoc_biome)], ["biome-ignore"])

    # ── Round-2 M4: Shell quoted/here-string/shift must NOT start fake heredocs ─
    def test_shell_heredoc_executable_syntax_only(self) -> None:
        real_heredoc = _make_diff(
            "scripts/run.sh",
            [
                "+cat <<'EOF'",
                "+# shellcheck disable=SC2086",
                "+EOF",
            ],
        )
        self.assertEqual(lint.lint_diff(real_heredoc), [])

        quoted_fake = _make_diff(
            "scripts/run.sh",
            [
                '+echo "<<EOF"',
                "+# shellcheck disable=SC2086",
                "+echo $var",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(quoted_fake)], ["shellcheck-disable"])

        herestring_fake = _make_diff(
            "scripts/run.sh",
            [
                "+cat <<<foo",
                "+# shellcheck disable=SC2086",
                "+echo $var",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(herestring_fake)], ["shellcheck-disable"])

        arith_shift_fake = _make_diff(
            "scripts/run.sh",
            [
                "+n=$((1 << bits))",
                "+# shellcheck disable=SC2086",
                "+echo $var",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(arith_shift_fake)], ["shellcheck-disable"])

    # ── Round-2 M5: Standalone Python multiline f-string & backslash continuation
    def test_python_standalone_multiline_fstring_and_continuations(self) -> None:
        fstr_multi = _make_diff(
            "scripts/app.py",
            [
                '+x = f"""a',
                "+b",
                '+"""',
                "+import os  # noqa",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(fstr_multi)], ["bare-noqa"])

        cont = _make_diff(
            "scripts/app.py",
            [
                '+x = "abc\\',
                '+def"  # noqa',
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(cont)], ["bare-noqa"])

        nested_fstr = _make_diff(
            "scripts/app.py",
            ['+x = f"{data["# noqa"]}"'],
        )
        self.assertEqual(lint.lint_diff(nested_fstr), [])

    # ── Go & Rust raw strings / nested comments ────────────────────────────────
    def test_rust_and_go_lexing_edge_cases(self) -> None:
        raw_str = _make_diff(
            "crates/flow/src/lib.rs",
            ['+const S: &str = r#"some " #[allow(dead_code)] "#;'],
        )
        self.assertEqual(lint.lint_diff(raw_str), [])

        nested_comment = _make_diff(
            "crates/flow/src/lib.rs",
            ["+/* outer /* inner */ #[allow(dead_code)] */"],
        )
        self.assertEqual(lint.lint_diff(nested_comment), [])

        go_raw = _make_diff(
            "cmd/server/main.go",
            [
                "+var q = `hello",
                "+world` //nolint:unused",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(go_raw)], ["go-nolint"])

        go_inline = _make_diff(
            "cmd/server/main.go",
            ["+f() /* context */ //nolint:errcheck"],
        )
        self.assertEqual([f.category for f in lint.lint_diff(go_inline)], ["go-nolint"])

    # ── Minor-3: Explanatory prose comments must NOT false-positive ────────────
    def test_explanatory_prose_comments_do_not_false_positive(self) -> None:
        py_prose = _make_diff(
            "scripts/app.py",
            [
                "+# Do not use noqa here.",
                "+# exemption; an exemption already spent on `# noqa`, skip, or bound is GONE.",
                "+# Split chained inline directives like `# type: ignore  # noqa: F401` outside backticks.",
            ],
        )
        self.assertEqual(lint.lint_diff(py_prose), [])

        chained_real = _make_diff(
            "scripts/app.py",
            ["+val = risky()  # type: ignore  # noqa: F401"],
        )
        self.assertEqual(
            [f.category for f in lint.lint_diff(chained_real)],
            ["bare-type-ignore", "added-noqa"],
        )

        js_prose = _make_diff(
            "packages/ui/src/a.ts",
            ["+// Disallow @ts-ignore and eslint-disable in this package."],
        )
        self.assertEqual(lint.lint_diff(js_prose), [])

    # ── Round-1 M5: Exemption ownership & single-use consumption ───────────────
    def test_exemptions_cannot_authorize_unrelated_next_line(self) -> None:
        str_line = _make_diff(
            "scripts/app.py",
            [
                '+"side effect"  # allow-suppression: vendor missing (#1)',
                "+x = 1  # noqa",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(str_line)], ["bare-noqa"])

        spent_twice = _make_diff(
            "packages/ui/src/widget.ts",
            [
                "+// @ts-nocheck allow-suppression: legacy vendor (#1)",
                "+/* eslint-disable */",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(spent_twice)], ["eslint-disable"])

        valid_once = _make_diff(
            "scripts/app.py",
            [
                "+# allow-suppression: third-party SDK lacks stubs (BRO-4470)",
                "+client = sdk.connect()  # type: ignore[import-untyped]",
                "+other = sdk.other()  # type: ignore[import-untyped]",
            ],
        )
        findings = lint.lint_diff(valid_once)
        self.assertEqual([(f.line_no, f.category) for f in findings], [(12, "added-type-ignore")])

        bare_no_ticket = _make_diff(
            "scripts/app.py",
            [
                "+# allow-suppression: quick workaround",
                "+client = sdk.connect()  # type: ignore[import-untyped]",
            ],
        )
        self.assertEqual([f.category for f in lint.lint_diff(bare_no_ticket)], ["added-type-ignore"])

    # ── Round-2 M8: Exact-XOR ownership partition including renames ────────────
    def test_exact_xor_partition_including_renames(self) -> None:
        paths = [
            "src/spec/client.py",
            "tests/__init__.py",
            "scripts/test_a.sh",
            "scripts/foo.test.sh",
            "scripts/test_sample.py",
            "scripts/app.py",
            "web/auth.test.ts",
            "web/auth.ts",
            "crates/flow/tests/a.rs",
            "crates/flow/src/lib.rs",
            "cmd/server/main_test.go",
            "cmd/server/main.go",
        ]
        for p in paths:
            self.assertNotEqual(ltw.is_test_file(p), lint.is_owned_nontest_file(p), p)

        # Rename from test -> non-test AND non-test -> test: owned by EXACTLY ONE gate.
        for old_p, new_p in [("tests/mod.py", "src/mod.py"), ("src/mod.py", "tests/mod.py")]:
            rename_diff = (
                f"diff --git a/{old_p} b/{new_p}\n"
                "similarity index 80%\n"
                f"rename from {old_p}\n"
                f"rename to {new_p}\n"
                f"--- a/{old_p}\n"
                f"+++ b/{new_p}\n"
                "@@ -1,1 +1,2 @@\n"
                " def f():\n"
                "+    x = 1  # noqa\n"
            )
            ltw_hits = [
                f
                for fd in ltw.parse_unified_diff(rename_diff)
                for f in ltw.lint_file_diff(fd)
            ]
            lsc_hits = lint.lint_diff(rename_diff)
            self.assertNotEqual(
                bool(ltw_hits),
                bool(lsc_hits),
                f"rename {old_p}->{new_p} must be owned by exactly one gate (ltw={ltw_hits}, lsc={lsc_hits})",
            )

    # ── Round-2 M7 & N1: Malformed patches, orphan lines, bad UTF-8 exit 2 ─────
    def test_patch_encoding_checked_after_ownership(self):
        notes = b"--- /dev/null\n+++ b/notes.txt\n@@ -0,0 +1 @@\n+caf\xe9\n"
        code = b"--- /dev/null\n+++ b/app.py\n@@ -0,0 +1 @@\n+x = 1\n"
        for data, status in ((notes + code, 0), (notes + code.rstrip() + b" # noqa\n", 1),
                             (notes.replace(b"notes.txt", b"app.py"), 2)):
            proc = subprocess.run([sys.executable, "-I", str(_HERE / "lint_suppression_comments.py"),
                                   "--diff-file", "-"], input=data, capture_output=True)
            self.assertEqual(proc.returncode, status, proc.stderr)

    def test_chained_directives_outside_complete_spans(self):
        for line in ("import os  # noqa: E402#type: ignore", "x = 1  # note# type: ignore",
                     "x = 1  # don't use `  # type: ignore"):
            diff = _make_diff("app.py", ["+" + line])
            self.assertEqual([hit.category for hit in lint.lint_diff(diff)], ["bare-type-ignore"])

    def test_malformed_patches_and_bad_utf8_exit_2(self) -> None:
        bad_cases = [
            "not a diff at all\n",
            (
                "diff --git a/scripts/app.py b/scripts/app.py\n"
                "--- a/scripts/app.py\n"
                "+++ b/scripts/app.py\n"
                "@@ -10,1 +10,3 @@\n"
                "+x = 1\n"
            ),
            (
                "--- a/scripts/app.py\n"
                "+++ b/scripts/app.py\n"
                "@@ bad @@\n"
                "+x = 1  # noqa\n"
            ),
            (
                "--- a/scripts/app.py\n"
                "+++ b/scripts/app.py\n"
                "@@ -10,0 +10,1 @@\n"
                "+x = 1\n"
                "+y = 2  # noqa\n"
            ),
            "--- a/scripts/app.py\n",
        ]
        with tempfile.TemporaryDirectory() as td:
            for idx, payload in enumerate(bad_cases):
                p = pathlib.Path(td) / f"bad_{idx}.diff"
                p.write_text(payload, encoding="utf-8")
                self.assertEqual(lint.main(["--diff-file", str(p)]), 2, f"case {idx} should exit 2")

            bad_utf8 = pathlib.Path(td) / "bad.bin"
            bad_utf8.write_bytes(b"\xff\xfe\xfd")
            self.assertEqual(lint.main(["--diff-file", str(bad_utf8)]), 2)

            # Valid empty diff and valid metadata-only rename diff pass with exit 0.
            empty = pathlib.Path(td) / "empty.diff"
            empty.write_text("", encoding="utf-8")
            self.assertEqual(lint.main(["--diff-file", str(empty)]), 0)

            meta_only = pathlib.Path(td) / "meta.diff"
            meta_only.write_text(
                "diff --git a/scripts/a.py b/scripts/b.py\n"
                "similarity index 100%\n"
                "rename from scripts/a.py\n"
                "rename to scripts/b.py\n",
                encoding="utf-8",
            )
            self.assertEqual(lint.main(["--diff-file", str(meta_only)]), 0)

if __name__ == "__main__":
    unittest.main()
