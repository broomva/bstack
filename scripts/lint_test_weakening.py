#!/usr/bin/env -S python3 -I
"""lint_test_weakening.py — refuse diffs that silently weaken test assertions (BRO-4151).

Deterministic, stdlib-only unified-diff lint over test files. Flags four high-precision
mechanical weakening classes unless explicitly exempted with an inline or immediately
preceding `allow-test-weakening: <reason> (<ticket>)` comment:

  1. added-skip-marker      — added skip/xfail/ignore/todo markers (@unittest.skip,
                              @unittest.expectedFailure, @pytest.mark.skip,
                              @pytest.mark.xfail, skipTest(, pytest.skip/xfail(,
                              it/test/describe/suite/context/specify/t.skip/todo(,
                              xit/xtest/xdescribe(, #[ignore], t.Skip().
  2. added-lint-suppression — added type/lint suppressions in test files (# type: ignore,
                              # noqa, # ruff: noqa, # pyright: ignore, # shellcheck disable=,
                              @ts-ignore, @ts-expect-error, eslint-disable, biome-ignore,
                              #[allow().
  3. vacuous-assertion /    — added vacuous assertions (assert True, assert(True), assert 1,
     assertion-count-drop     assertEqual(x, x), assert_eq!(x, x), assert x == x) or a net
                              drop in live assertions within a modified test hunk (including
                              comment-wrapping or docstring-wrapping live context assertions;
                              Python assertions use stdlib ast.parse for compound conjuncts
                              while non-Python languages count statement-level assertions).
  4. weakened-numeric-bound — lowered numeric floor (e.g. >= 10 -> >= 3, >= 6 -> > 5,
                              > 5 -> >= 5, 0.95 -> 0.10, 10usize -> 1usize) or raised
                              numeric ceiling (e.g. <= 5 -> <= 20) in an assertion within
                              a modified test hunk (Python uses stdlib ast.parse for compound
                              and chained bounds; non-Python languages check matcher calls
                              and single binary comparisons without heuristic expression
                              parsing).

Usage:
  python3 -I scripts/lint_test_weakening.py --diff-file PATH   # '-' reads stdin
  python3 -I scripts/lint_test_weakening.py [--base REF] [--repo PATH]

Exit codes:
  0  clean (no findings)
  1  one or more test-weakening findings detected
  2  usage error, unreadable diff, or git failure (fail closed)
"""
from __future__ import annotations

import argparse
import ast
import dataclasses
import fnmatch
import hashlib
import os
import re
import subprocess
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath

FIX_REMEDY = (
    "Fix: restore the removed or weakened assertion/check, or document an intentional "
    "weakening with '# allow-test-weakening: <reason> (<ticket>)' "
    "(or '// allow-test-weakening: <reason> (<ticket>)')."
)

TEST_FILE_GLOBS = (
    "test_*.py",
    "*_test.py",
    "test_*.sh",
    "*_test.sh",
    "*.test.sh",
    "*.test.ts",
    "*.test.tsx",
    "*.test.js",
    "*.test.jsx",
    "*.test.mjs",
    "*.test.cjs",
    "*.spec.ts",
    "*.spec.tsx",
    "*.spec.js",
    "*.spec.jsx",
    "*.spec.mjs",
    "*.spec.cjs",
    "*_test.go",
    "*_test.rs",
)

TEST_DIR_NAMES = frozenset({"tests", "test", "__tests__"})
TEST_DIR_SUFFIXES = frozenset({
    ".py", ".sh", ".rs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go",
})

# Diff header pattern.
HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?:\s.*|$)")

# Strict exemption format: non-empty reason text AND ticket reference in parentheses.
EXEMPT_RE = re.compile(
    r"allow-test-weakening:\s*(?P<reason>[A-Za-z0-9].*?)\s*\((?:[A-Z]+-\d+|#\d+)\)"
)

# Class (a): language-scoped skip / xfail / ignore / todo markers on executable code.
PY_SKIP_PATTERNS = (
    ("python_skip", re.compile(r"@unittest\.skip(?:If|Unless)?\b")),
    ("python_expected_failure", re.compile(r"@unittest\.expectedFailure\b")),
    ("pytest_skip", re.compile(r"@pytest\.mark\.skip(?:if)?\b")),
    ("pytest_xfail", re.compile(r"@pytest\.mark\.xfail\b")),
    ("skip_test_call", re.compile(r"\bskipTest\s*\(")),
    ("pytest_call_skip", re.compile(r"\bpytest\s*\.\s*(?:skip|xfail)\s*\(")),
)
JS_SKIP_PATTERNS = (
    (
        "js_dot_skip",
        re.compile(
            r"\b(?:it|test|describe|suite|context|specify|t)\s*\.\s*"
            r"(?:(?:skip|todo)\s*(?:\(\s*|\.\s*each\b)|skipIf\s*\()"
        ),
    ),
    ("js_xskip", re.compile(r"\bx(?:it|test|describe)\s*\(")),
)
GO_SKIP_PATTERNS = (
    ("go_t_skip", re.compile(r"\b(?:t|b|tb)\.Skip(?:f|Now)?\s*\(")),
)
GENERIC_SKIP_PATTERNS = PY_SKIP_PATTERNS + JS_SKIP_PATTERNS + GO_SKIP_PATTERNS
RUST_IGNORE_RE = re.compile(r"#\s*\[\s*ignore\b")

# Class (b): lint / type suppressions.
PY_SUPPRESSION_RE = re.compile(
    r"#\s*(?:type:\s*ignore|noqa|ruff:\s*noqa|pyright:\s*ignore)\b",
    re.IGNORECASE,
)
JS_SUPPRESSION_RE = re.compile(
    r"(?:@ts-ignore|@ts-expect-error|\beslint-disable(?:-next-line|-line)?|\bbiome-ignore)\b"
)
SHELL_SUPPRESSION_RE = re.compile(r"#\s*shellcheck\s+disable=", re.IGNORECASE)
RUST_ALLOW_RE = re.compile(r"#\s*!?\s*\[\s*allow\s*\(")

# Rust char literal (e.g. '"', escaped quotes/bytes/unicode) so '"' never opens a string.
_BS = chr(92)
_TAB = chr(9)
RUST_CHAR_LIT_RE = re.compile(
    r"'(?:" + _BS + _BS + r"(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\}|.)|[^'" + _BS + _BS + r"])'"
)

# Class (c1): vacuous assertions.
VACUOUS_ASSERT_CONST_RE = re.compile(
    r"(?:\bassert\s+(?:True|1)(?:\s*,|\s*$|\s*;)"
    r"|\bassert\s*\(\s*(?:True|1)\s*(?:\)(?:\s*,|\s*$|\s*;)|,[^)]*\)\s*(?:$|;)))"
)
VACUOUS_ASSERT_TRUE_RE = re.compile(r"\bassertTrue\s*\(\s*(?:True|1)\s*(?:,|\))")
VACUOUS_ASSERT_FALSE_RE = re.compile(r"\bassertFalse\s*\(\s*(?:False|0)\s*(?:,|\))")
VACUOUS_RUST_ASSERT_RE = re.compile(r"\bassert!\s*\(\s*true\s*(?:,|\))")

# Simple atomic operand (identifier/dotted path, numeric literal, or quoted string literal).
_ATOM = (
    r"(?:[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*|-?\d+(?:\.\d+)?"
    + "|'(?:" + _BS + _BS + ".|[^'" + _BS + _BS + "])*'"
    + '|"(?:' + _BS + _BS + '.|[^"' + _BS + _BS + '])*")'
)
VACUOUS_ASSERT_EQUAL_RE = re.compile(
    rf"\bassertEqual\s*\(\s*({_ATOM})\s*,\s*\1\s*(?:,|\))"
)
VACUOUS_RUST_ASSERT_EQ_RE = re.compile(
    rf"\bassert_eq!\s*\(\s*({_ATOM})\s*,\s*\1\s*(?:,|\))"
)
VACUOUS_ASSERT_EQ_OP_RE = re.compile(
    rf"\bassert\s+({_ATOM})\s*==\s*\1(?:\s*,|\s*$|\s*;)"
)
VACUOUS_ASSERT_PAREN_EQ_OP_RE = re.compile(
    rf"\bassert\s*\(\s*({_ATOM})\s*==\s*\1\s*\)(?:\s*,|\s*$|\s*;)"
)
VACUOUS_EXPECT_EQ_RE = re.compile(
    rf"\bexpect\s*\(\s*({_ATOM})\s*\)\s*\.\s*to(?:Be|Equal|StrictEqual)\s*\(\s*\1\s*\)"
)

# Class (c2): assertion statement detection (on code with strings stripped).
DEF_LINE_RE = re.compile(
    r"^\s*(?:(?:pub(?:\s*\([^)]*\))?|export(?:\s+default)?|async)\s+)*(?P<kw>def|class|function|fn|func)\b"
)
_JS_TEST_MODS = r"(?:\.\s*(?:only|each|concurrent|skip|todo|serial|failing|sequential|runIf|skipIf)\b\s*)*"
JS_TEST_CALL_RE = re.compile(
    r"^\s*(?:"
    rf"(?P<call>(?:Deno\s*\.\s*)?test|it|describe)\s*{_JS_TEST_MODS}\("
    rf"|(?P<bdd_call>suite|context|specify)\s*{_JS_TEST_MODS}\("
    r"(?=\s*(?:['\"`]|.*(?:=>|\bfunction\b|\{)))"
    r")"
)
SCOPE_BOUNDARY_RE = re.compile(
    r"^\s*(?:"
    r"(?:(?:pub(?:\s*\([^)]*\))?|export(?:\s+default)?|async)\s+)*(?:def|class|function|fn|func)\b"
    rf"|(?:(?:Deno\s*\.\s*)?test|it|describe)\s*{_JS_TEST_MODS}\("
    rf"|(?:suite|context|specify)\s*{_JS_TEST_MODS}\((?=\s*(?:['\"`]|.*(?:=>|\bfunction\b|\{{)))"
    r")"
)
_BLOCK_CLOSURE_OPEN_RE = re.compile(
    r"(?:=>\s*\{$"
    r"|\bfunction\b[^{=;]*\)\s*(?::[^{=;]+)?\{$"
    r"|\bfunc\s*\([^)]*\)[^{=;]*\{$"
    r"|\|(?:\s*->\s*[^{=;]+)?\s*\{$)"
)
ASSERTION_LINE_RE = re.compile(
    r"(?:"
    r"\bassert(?:\s+|\s*(?=\())"
    r"|\bassert(?:Equal|NotEqual|True|False|In|NotIn|Raises|RaisesRegex"
    r"|Greater|GreaterEqual|Less|LessEqual|Is|IsNot|IsNone|IsNotNone"
    r"|AlmostEqual|Regex|NotRegex|CountEqual|SequenceEqual|ListEqual"
    r"|DictEqual|SetEqual)\s*\("
    r"|\bexpect\s*\("
    r"|\bassert(?:_eq|_ne)?!\s*\("
    r"|\b(?:assert|require)\.\w+\s*\("
    r")"
)

# Class (d): numeric literal and assertion method patterns.
_DIGITS = r"\d(?:_?\d)*"
_EXP = rf"(?:[eE][+-]?{_DIGITS})"
_RUST_NUM_SUFFIX = r"(?:_?(?:u8|u16|u32|u64|u128|usize|i8|i16|i32|i64|i128|isize|f32|f64))"
_NUM_CORE = (
    rf"[+-]?(?:{_DIGITS}(?:\.(?:{_DIGITS})?)?|\.{_DIGITS}){_EXP}?{_RUST_NUM_SUFFIX}?"
)
PURE_NUM_RE = re.compile(rf"^{_NUM_CORE}$")
RUST_NUM_SUFFIX_RE = re.compile(rf"{_RUST_NUM_SUFFIX}$")

UNITTEST_BOUND_CALL_RE = re.compile(r"\b(assertGreaterEqual|assertGreater|assertLessEqual|assertLess)\s*\(")
TESTIFY_BOUND_CALL_RE = re.compile(r"\b(?:assert|require)\.(GreaterOrEqual|Greater|LessOrEqual|Less)\s*\(")
EXPECT_CALL_RE = re.compile(r"\bexpect\s*\(")
EXPECT_MATCHER_RE = re.compile(
    r"^\s*(?:\.\s*(not)\s*)?\.\s*(toBeGreaterThanOrEqual|toBeGreaterThan|toBeLessThanOrEqual|toBeLessThan)\s*\("
)
UNITTEST_EQ_CALL_RE = re.compile(r"\bassertEqual\s*\(")
RUST_EQ_CALL_RE = re.compile(r"\bassert_eq!\s*\(")
TESTIFY_EQ_CALL_RE = re.compile(r"\b(?:assert|require)\.Equal\s*\(")
EXPECT_EQ_MATCHER_RE = re.compile(r"^\s*\.\s*(?:toBe|toEqual|toStrictEqual)\s*\(")
BINARY_ASSERT_HEAD_RE = re.compile(
    r"\b(assert!\s*\(|assertTrue\s*\(|assertFalse\s*\(|assert(?:\s+|\s*(?=\()))"
)

# Python triple-quote and JS/Go backtick unambiguous opener helpers (used before two-state scoring).
_PY_OPEN_PREFIX_RE = re.compile(
    r"(?:^|(?:[=([{:+"
    + _BS
    + _BS
    + r"]|\b(?:return|yield|raise|assert|in|not|and|or|is|if|elif|while|lambda))\s*)[rRfFbBuU]{1,2}$"
)
_PY_OPEN_KW_RE = re.compile(r"(?:^|[;:])\s*(?:return|yield|raise|assert)$")
_PY_HEADER_LINE_RE = re.compile(r"^(?:async\s+)?(?:def|class)\b.*:$")
_PY_CLAUSE_COLON_RE = re.compile(
    r"^(?:if|elif|else|for|while|with|try|except|finally|match|case|lambda)\b.*:$"
)
_PY_DICT_COLON_RE = re.compile(
    r"""(?:^|[{,]\s*)(?:[rRfFbBuU]{0,2}(?:'[^']*'|"[^"]*")|-?\d+(?:\.\d+)?|\([^)]*\))\s*:$"""
)
_BT_STRICT_OPEN_RE = re.compile(
    r"(?:(?<![=!<>])=|:=|=>|[(\[]|\b(?:return|throw|case|await|yield))$"
)
_BT_OBJ_PROP_COLON_RE = re.compile(
    r"""(?:^|[{,]\s*)(?:[A-Za-z_$][\w$]*|'[^']*'|"[^"]*")\s*:$"""
)


@dataclasses.dataclass(frozen=True)
class DiffLine:
    kind: str  # ' ', '-', '+'
    text: str
    old_lineno: int | None
    new_lineno: int | None


@dataclasses.dataclass
class Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[DiffLine]


@dataclasses.dataclass
class FileDiff:
    old_path: str | None
    new_path: str | None
    is_new: bool = False
    is_deleted: bool = False
    is_binary: bool = False
    hunks: list[Hunk] = dataclasses.field(default_factory=list)
    missing_newline: bool = False

    @property
    def display_path(self) -> str:
        return self.new_path or self.old_path or "<unknown>"


@dataclasses.dataclass(frozen=True)
class LexState:
    triple_quote: str | None = None
    block_comment_depth: int = 0
    in_backtick: bool = False


@dataclasses.dataclass(frozen=True)
class LexedLine:
    kind: str
    lineno: int
    code_raw: str
    code_no_str: str
    comment: str
    exempt_source_id: int | None
    edit_block_id: int
    seg_id: int = 0
    hunk_idx: int = 0
    is_migrated: bool = False


@dataclasses.dataclass(frozen=True)
class LogicalStmt:
    code_raw: str
    code_no_str: str
    first_lineno: int
    report_lineno: int
    has_change: bool
    exempt_source_id: int | None
    change_blocks: frozenset[int]
    seg_id: int = 0
    first_hunk_idx: int = 0
    last_hunk_idx: int = 0
    has_added_line: bool = False

    @property
    def exempt(self) -> bool:
        return self.exempt_source_id is not None


@dataclasses.dataclass(frozen=True)
class NumericBound:
    direction: str  # 'floor' or 'ceil'
    subject: str
    raw_op: str
    raw_val: str
    value: Decimal
    inclusive: bool
    lineno: int
    exempt_source_id: int | None = None

    @property
    def exempt(self) -> bool:
        return self.exempt_source_id is not None


@dataclasses.dataclass(frozen=True)
class NumericEquality:
    subject: str
    value: Decimal
    lineno: int


@dataclasses.dataclass(frozen=True)
class Finding:
    file_path: str
    lineno: int
    rule_class: str
    detail: str


def _unquote_git_path(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        inner = s[1:-1]
        out = bytearray()
        i = 0
        n = len(inner)
        esc_map = {"n": 10, "r": 13, "t": 9, "b": 8, "f": 12, "a": 7, "v": 11, '"': 34, _BS: 92}
        while i < n:
            ch = inner[i]
            if ch == _BS and i + 1 < n:
                nxt = inner[i + 1]
                if nxt in esc_map:
                    out.append(esc_map[nxt])
                    i += 2
                    continue
                if i + 3 < n and all(c in "01234567" for c in inner[i + 1 : i + 4]):
                    out.append(int(inner[i + 1 : i + 4], 8))
                    i += 4
                    continue
                out.extend(nxt.encode("utf-8"))
                i += 2
                continue
            out.extend(ch.encode("utf-8"))
            i += 1
        return out.decode("utf-8", errors="replace")
    return s


def normalize_diff_path(raw: str, *, strip_prefix: str | None = None) -> str | None:
    path = _unquote_git_path(raw)
    if path == "/dev/null":
        return None
    if strip_prefix is not None:
        if path.startswith(strip_prefix):
            path = path[len(strip_prefix) :]
    elif path.startswith(("a/", "b/")):
        path = path[2:]
    while path.startswith("./"):
        path = path[2:]
    if not path or path.endswith("/") or path.rsplit("/", 1)[-1] in (".", "..") or "\0" in path:
        raise PatchParseError(f"missing filename in patch path {raw!r}")
    return path


def _parse_diff_git_paths(rest: str) -> tuple[str | None, str | None]:
    """Best-effort parse of the two paths following `diff --git `.

    Handles quoted paths with spaces, unquoted paths with spaces (`a/foo bar b/foo bar`),
    and `diff.noprefix=true` headers. Subsequent `--- ` / `+++ ` / `rename` headers remain
    authoritative whenever present.
    """
    s = rest.strip()
    if not s:
        return None, None

    if s[0] == '"':
        # Scan first C-quoted token.
        i = 1
        n = len(s)
        while i < n:
            if s[i] == _BS and i + 1 < n:
                i += 2
                continue
            if s[i] == '"':
                i += 1
                break
            i += 1
        first = s[:i]
        second = s[i:].strip()
        if second:
            return (
                normalize_diff_path(first, strip_prefix="a/"),
                normalize_diff_path(second, strip_prefix="b/"),
            )

    if s.startswith("a/") and " b/" in s:
        candidates: list[int] = []
        pos = 2
        while True:
            idx = s.find(" b/", pos)
            if idx == -1:
                break
            candidates.append(idx)
            pos = idx + 1
        for idx in candidates:
            old_part = s[:idx]
            new_part = s[idx + 1 :]
            if old_part[2:] == new_part[2:]:
                return (
                    normalize_diff_path(old_part, strip_prefix="a/"),
                    normalize_diff_path(new_part, strip_prefix="b/"),
                )
        idx = candidates[0]
        return (
            normalize_diff_path(s[:idx], strip_prefix="a/"),
            normalize_diff_path(s[idx + 1 :], strip_prefix="b/"),
        )

    # Unprefixed identical path (including spaces), e.g. diff.noprefix=true.
    if len(s) % 2 == 1 and s[len(s) // 2] == " ":
        half = len(s) // 2
        if s[:half] == s[half + 1 :]:
            p = normalize_diff_path(s[:half], strip_prefix=None)
            return p, p

    parts = s.split()
    if len(parts) == 2:
        return (
            normalize_diff_path(parts[0], strip_prefix="a/"),
            normalize_diff_path(parts[1], strip_prefix="b/"),
        )
    return None, None


def is_test_file(path: str | None) -> bool:
    if not path:
        return False
    p = PurePosixPath(path)
    name = p.name
    if any(fnmatch.fnmatch(name, pat) for pat in TEST_FILE_GLOBS):
        return True
    if name == "__init__.py":
        return False
    if p.suffix.lower() in TEST_DIR_SUFFIXES and any(part in TEST_DIR_NAMES for part in p.parts[:-1]):
        return True
    return False


def lang_for(path: str) -> str:
    suffix = PurePosixPath(path).suffix.lower()
    if suffix == ".py":
        return "python"
    if suffix == ".sh":
        return "shell"
    if suffix == ".rs":
        return "rust"
    if suffix in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
        return "js"
    if suffix == ".go":
        return "go"
    return "other"


ALLOWED_METADATA_PREFIXES = (
    "index ",
    "old mode ",
    "new mode ",
    "deleted file mode ",
    "new file mode ",
    "copy from ",
    "copy to ",
    "rename from ",
    "rename to ",
    "similarity index ",
    "dissimilarity index ",
    "Binary files ",
    "GIT binary patch",
)


class PatchParseError(ValueError):
    """Raised when unified-diff input is structurally malformed, truncated, or uninspectable binary."""


# Git abbreviates object IDs. An empty add/delete is the one content
# transition that legitimately carries an index line without a patch.
_EMPTY_BLOBS = tuple(hashlib.new(algorithm, b"blob 0\0").hexdigest()
                     for algorithm in ("sha1", "sha256"))


def _empty_file_transition(line: str) -> bool:
    match = re.fullmatch(r"index ([0-9a-f]{4,64})\.\.([0-9a-f]{4,64})(?: [0-7]+)?", line)
    if not match:
        return False
    old, new = match.groups()
    return any((not before.strip("0") and any(oid.startswith(after) for oid in _EMPTY_BLOBS))
               for before, after in ((old, new), (new, old)))


def _validate_diff_structure(diff_text: str) -> None:
    """Fail closed on malformed patches, malformed hunk headers, orphan additions, or incomplete headers."""
    if not diff_text.strip():
        return
    raw_lines = re.split(r"\r?\n", diff_text)
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()

    null_old = null_new = False
    marked_deleted = marked_new = False
    pending_move = None
    git_header_only = content_required = False
    saw_any_header = False
    in_file = False
    in_binary_patch = False
    pending_old_hdr = False
    have_file_pair = False
    need_hunk = False
    in_hunk = False
    old_rem = 0
    new_rem = 0

    for idx, line in enumerate(raw_lines, start=1):
        if pending_move and not line.startswith(pending_move + " to "):
            raise PatchParseError(f"missing {pending_move} destination before line {idx}")
        if need_hunk and not line.startswith("@@"):
            raise PatchParseError(f"missing hunk after file headers before line {idx}")
        if (line == "\\ No newline at end of file" and have_file_pair and idx > 1
                and raw_lines[idx - 2].startswith((" ", "+", "-"))):
            continue
        if in_hunk and (old_rem > 0 or new_rem > 0):
            if line.startswith(" ") and old_rem > 0 and new_rem > 0:
                old_rem -= 1
                new_rem -= 1
            elif line.startswith("-") and old_rem > 0:
                old_rem -= 1
            elif line.startswith("+") and new_rem > 0:
                new_rem -= 1
            elif line == "" and old_rem > 0 and new_rem > 0:
                old_rem -= 1
                new_rem -= 1
            else:
                raise PatchParseError(
                    f"malformed or truncated hunk at diff line {idx} "
                    f"(remaining old={old_rem}, new={new_rem})"
                )
            if old_rem == 0 and new_rem == 0:
                in_hunk = False
            continue

        if in_binary_patch:
            if line.startswith("diff --git "):
                in_binary_patch = False
            else:
                continue

        if line.startswith("diff --git "):
            if git_header_only:
                raise PatchParseError(f"missing patch after git header before line {idx}")
            git_header_only = True
            content_required = False
            marked_deleted = marked_new = False
            if pending_old_hdr:
                raise PatchParseError(f"incomplete file header pair before line {idx}")
            saw_any_header = True
            in_file = True
            pending_old_hdr = False
            have_file_pair = False
            continue

        if line.startswith("--- "):
            if pending_old_hdr:
                raise PatchParseError(f"duplicate '--- ' header without matching '+++ ' at line {idx}")
            saw_any_header = True
            in_file = True
            git_header_only = False
            null_old = normalize_diff_path(line[4:].split(_TAB, 1)[0]) is None
            pending_old_hdr = True
            have_file_pair = False
            continue

        if line.startswith("+++ "):
            if not pending_old_hdr:
                raise PatchParseError(f"'+++ ' header without preceding '--- ' at line {idx}")
            pending_old_hdr = False
            null_new = normalize_diff_path(line[4:].split(_TAB, 1)[0]) is None
            if (marked_deleted and not null_new) or (marked_new and not null_old) or (null_new and null_old):
                raise PatchParseError(f"conflicting file status at line {idx}")
            marked_deleted = marked_new = False
            have_file_pair = need_hunk = True
            continue

        if line.startswith("@@"):
            if pending_old_hdr or not have_file_pair:
                raise PatchParseError(f"hunk header without complete '--- '/'+++ ' pair at line {idx}")
            need_hunk = False
            m = HUNK_HEADER_RE.match(line)
            if not m:
                raise PatchParseError(f"malformed hunk header at line {idx}: {line!r}")
            old_rem = int(m.group(2)) if m.group(2) is not None else 1
            new_rem = int(m.group(4)) if m.group(4) is not None else 1
            if (null_old and old_rem) or (null_new and new_rem):
                raise PatchParseError(f"hunk contains lines for /dev/null at line {idx}")
            in_hunk = old_rem > 0 or new_rem > 0
            continue

        if (pending_old_hdr or have_file_pair) and line.startswith(ALLOWED_METADATA_PREFIXES):
            raise PatchParseError(f"metadata after text headers at line {idx}")

        if line == "GIT binary patch":
            if not in_file:
                raise PatchParseError(f"binary patch without preceding file header at line {idx}")
            git_header_only = False
            in_binary_patch = True
            continue

        if in_file and line.startswith(ALLOWED_METADATA_PREFIXES):
            move = re.match(r"^(copy|rename) (from|to) (.*)$", line)
            if move:
                operation, side, name = move.groups()
                if not name.strip() or (side == "to" and pending_move != operation):
                    raise PatchParseError(f"incomplete {operation} at line {idx}")
                pending_move = operation if side == "from" else None
            marked_deleted |= line.startswith("deleted file mode ")
            marked_new |= line.startswith("new file mode ")
            if marked_deleted and marked_new:
                raise PatchParseError(f"conflicting file modes at line {idx}")
            # Once a header declares changed content, subsequent path or
            # mode metadata cannot discharge the requirement for a body.
            if line.startswith(("similarity index ", "dissimilarity index ")):
                score = re.fullmatch(r"(dis)?similarity index (\d{1,3})%", line)
                if not score or int(score[2]) > 100:
                    raise PatchParseError(f"invalid similarity score at line {idx}")
                content_required |= int(score[2]) != (0 if score[1] else 100)
                git_header_only |= content_required
            elif line.startswith("index "):
                content_required |= not _empty_file_transition(line)
                git_header_only = content_required
            elif line.startswith(("new mode ", "copy to ", "rename to ")):
                git_header_only = content_required
            elif line.startswith("Binary files "):
                git_header_only = False
            continue

        if line.startswith(("+", "-")):
            raise PatchParseError(f"orphan diff line outside active hunk at line {idx}: {line!r}")

        if line == "" and not pending_old_hdr:
            continue

        raise PatchParseError(f"unexpected line outside unified diff hunk at line {idx}: {line!r}")

    if in_hunk and (old_rem > 0 or new_rem > 0):
        raise PatchParseError(
            f"truncated hunk at end of diff (remaining old={old_rem}, new={new_rem})"
        )
    if pending_old_hdr:
        raise PatchParseError("incomplete file header pair ('--- ' without '+++ ') at end of diff")
    if need_hunk:
        raise PatchParseError("missing hunk after file headers at end of diff")
    if git_header_only or pending_move:
        raise PatchParseError("missing patch after git header at end of diff")
    if not saw_any_header:
        raise PatchParseError("non-empty input contains no unified diff headers")


def parse_unified_diff(diff_text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    current_file: FileDiff | None = None
    current_hunk: Hunk | None = None
    saw_old_hdr = False
    old_rem = 0
    new_rem = 0
    old_lineno = 0
    new_lineno = 0
    in_binary_patch = False

    raw_lines = re.split(r"\r?\n", diff_text)
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()

    for raw_line in raw_lines:
        # Match the validator. Opaque payload cannot supply file headers.
        if in_binary_patch:
            if not raw_line.startswith("diff --git "):
                continue
            in_binary_patch = False
        in_hunk = current_hunk is not None and (old_rem > 0 or new_rem > 0)
        if in_hunk:
            if raw_line.startswith(_BS):
                continue
            if raw_line.startswith(" ") and old_rem > 0 and new_rem > 0:
                current_hunk.lines.append(DiffLine(" ", raw_line[1:], old_lineno, new_lineno))
                old_lineno += 1
                new_lineno += 1
                old_rem -= 1
                new_rem -= 1
                continue
            if raw_line.startswith("-") and old_rem > 0:
                current_hunk.lines.append(DiffLine("-", raw_line[1:], old_lineno, None))
                old_lineno += 1
                old_rem -= 1
                continue
            if raw_line.startswith("+") and new_rem > 0:
                current_hunk.lines.append(DiffLine("+", raw_line[1:], None, new_lineno))
                new_lineno += 1
                new_rem -= 1
                continue
            if raw_line == "" and old_rem > 0 and new_rem > 0:
                # Some diff generators emit blank context lines without a leading space.
                current_hunk.lines.append(DiffLine(" ", "", old_lineno, new_lineno))
                old_lineno += 1
                new_lineno += 1
                old_rem -= 1
                new_rem -= 1
                continue
            # Hunk ended early (e.g. malformed count); fall through to headers.
            current_hunk = None
            old_rem = new_rem = 0

        if raw_line.startswith("diff --git "):
            old_p, new_p = _parse_diff_git_paths(raw_line[len("diff --git ") :])
            current_file = FileDiff(old_path=old_p, new_path=new_p)
            files.append(current_file)
            current_hunk = None
            saw_old_hdr = False
            continue

        if current_file is not None and raw_line.startswith(_BS):
            current_file.missing_newline = True
        if raw_line.startswith("--- "):
            old_p = normalize_diff_path(raw_line[4:].split(_TAB, 1)[0], strip_prefix="a/")
            if current_file is None or current_file.hunks or saw_old_hdr:
                current_file = FileDiff(old_path=old_p, new_path=None)
                files.append(current_file)
            else:
                current_file.old_path = old_p
            saw_old_hdr = True
            if old_p is None:
                current_file.is_new = True
            current_hunk = None
            continue

        if raw_line.startswith("+++ "):
            new_p = normalize_diff_path(raw_line[4:].split(_TAB, 1)[0], strip_prefix="b/")
            if current_file is None:
                current_file = FileDiff(old_path=None, new_path=new_p)
                files.append(current_file)
            else:
                current_file.new_path = new_p
            if new_p is None:
                current_file.is_deleted = True
            current_hunk = None
            continue

        if current_file is not None:
            if raw_line.startswith("rename from "):
                current_file.old_path = normalize_diff_path(raw_line[12:], strip_prefix=None)
                continue
            if raw_line.startswith("rename to "):
                current_file.new_path = normalize_diff_path(raw_line[10:], strip_prefix=None)
                continue
            if raw_line.startswith("copy from "):
                current_file.old_path = normalize_diff_path(raw_line[10:], strip_prefix=None)
                continue
            if raw_line.startswith("copy to "):
                current_file.new_path = normalize_diff_path(raw_line[8:], strip_prefix=None)
                continue
            if raw_line.startswith("new file mode "):
                current_file.is_new = True
                continue
            if raw_line.startswith("deleted file mode "):
                current_file.is_deleted = True
                continue
            if raw_line.startswith("Binary files ") or raw_line == "GIT binary patch":
                current_file.is_binary = True
                in_binary_patch = raw_line == "GIT binary patch"
                continue
            m_hunk = HUNK_HEADER_RE.match(raw_line)
            if m_hunk:
                old_start = int(m_hunk.group(1))
                old_count = int(m_hunk.group(2)) if m_hunk.group(2) is not None else 1
                new_start = int(m_hunk.group(3))
                new_count = int(m_hunk.group(4)) if m_hunk.group(4) is not None else 1
                current_hunk = Hunk(old_start, old_count, new_start, new_count, [])
                current_file.hunks.append(current_hunk)
                old_lineno = old_start
                new_lineno = new_start
                old_rem = old_count
                new_rem = new_count
                continue

    return files


def _find_closed_single_quote_end(line: str, start: int, q: str) -> int | None:
    """Return index right after closing quote `q` on the same line, or None if unclosed."""
    i = start + 1
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == _BS and i + 1 < n:
            i += 2
            continue
        if ch == q:
            return i + 1
        i += 1
    return None


def _find_unescaped_triple_quote(line: str, delim: str, start: int = 0) -> int:
    """Return index of first `delim` (`\"\"\"` or `'''`) at/after `start` not preceded by an odd run of backslashes."""
    pos = start
    while True:
        idx = line.find(delim, pos)
        if idx == -1:
            return -1
        bs = 0
        k = idx - 1
        while k >= 0 and line[k] == _BS:
            bs += 1
            k -= 1
        if bs % 2 == 0:
            return idx
        pos = idx + 1


def _scan_py_triple_toggles(line: str) -> list[tuple[str, int]]:
    """Return (delim, index) for unescaped triple-quote delimiters on `line` outside closed single-line strings."""
    hits: list[tuple[str, int]] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if line[i : i + 3] in ('"""', "'''"):
            bs = 0
            k = i - 1
            while k >= 0 and line[k] == _BS:
                bs += 1
                k -= 1
            if bs % 2 == 1:
                i += 1
                continue
            delim = line[i : i + 3]
            end_idx = _find_unescaped_triple_quote(line, delim, i + 3)
            if end_idx != -1:
                i = end_idx + 3
                continue
            hits.append((delim, i))
            i += 3
            continue
        if ch == "#":
            break
        if ch in ("'", '"'):
            end_q = _find_closed_single_quote_end(line, i, ch)
            if end_q is not None:
                i = end_q
                continue
        i += 1
    return hits


def _has_unclosed_bracket(text: str) -> bool:
    """Return True if `text` has an unclosed `(`, `[`, or `{` outside single-line strings."""
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ("'", '"'):
            end_q = _find_closed_single_quote_end(text, i, ch)
            if end_q is not None:
                i = end_q
                continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        i += 1
    return depth > 0


def _is_strict_py_triple_opener(before: str) -> bool:
    """Return True only if `before` is unambiguously Python syntax opening a triple-quoted string."""
    if not before:
        return False
    if before[-1] in ("=([{" + _BS):
        return True
    if before[-1] == "," and _has_unclosed_bracket(before):
        return True
    if before[-1] == ":":
        if (
            _PY_HEADER_LINE_RE.match(before)
            or _PY_CLAUSE_COLON_RE.match(before)
            or _PY_DICT_COLON_RE.search(before)
        ):
            return True
        return False
    if _PY_OPEN_PREFIX_RE.search(before) or _PY_OPEN_KW_RE.search(before):
        return True
    return False


def _is_strict_bt_opener(before: str, after: str, prev_lines: list[str]) -> bool:
    """Return True only if `before` is unambiguously JS/TS/Go syntax opening a backtick literal."""
    if not before:
        return False
    if after and after[0] in ";)]}":
        return False
    if _BT_STRICT_OPEN_RE.search(before):
        return True
    if _BT_OBJ_PROP_COLON_RE.search(before):
        if before[0] in ('"', "'", "{") or any("{" in pl for pl in prev_lines):
            return True
    return False


def _line_has_code_signal(code_no_str: str, comment: str, lang: str) -> bool:
    """Return True if a lexed line contains genuine outside-string test/code signals."""
    if not code_no_str.strip() and not comment.strip():
        return False
    return (
        is_assertion_line(code_no_str)
        or detect_skip_marker(code_no_str, lang) is not None
        or detect_lint_suppression(code_no_str, comment, lang) is not None
        or _match_scope_boundary(code_no_str, lang)
        or has_exemption(comment)
    )


def _score_candidate_lex_state(hunk: Hunk, lang: str, init_state: LexState) -> tuple[int, int]:
    """Simulate lexing `hunk` from `init_state` and score visible outside-string code signals.

    Returns `(changed_signals, context_signals)` where `changed_signals` counts `-` and `+`
    lines carrying visible assertions, skip markers, suppressions, scope headers, or exemptions.
    """
    old_st = init_state
    new_st = init_state
    changed_signals = 0
    context_signals = 0
    for dline in hunk.lines:
        if dline.kind == " ":
            _, o_no_str, o_comm, old_st = split_code_and_comment(dline.text, lang, old_st)
            _, n_no_str, n_comm, new_st = split_code_and_comment(dline.text, lang, new_st)
            if _line_has_code_signal(o_no_str, o_comm, lang) or _line_has_code_signal(n_no_str, n_comm, lang):
                context_signals += 1
        elif dline.kind == "-":
            _, o_no_str, o_comm, old_st = split_code_and_comment(dline.text, lang, old_st)
            if _line_has_code_signal(o_no_str, o_comm, lang):
                changed_signals += 1
        elif dline.kind == "+":
            _, n_no_str, n_comm, new_st = split_code_and_comment(dline.text, lang, new_st)
            if _line_has_code_signal(n_no_str, n_comm, lang):
                changed_signals += 1
    return changed_signals, context_signals


def _infer_initial_block_comment(old_lines: list[str], old_start: int, lang: str) -> int:
    """Return 1 if a JS/TS/Rust/Go hunk sees a closing `*/` before any opening `/*`."""
    if old_start == 1:
        return 0
    for line in old_lines:
        i = 0
        n = len(line)
        while i < n:
            ch = line[i]
            if line[i : i + 2] == "*/":
                return 1
            if line[i : i + 2] == "/*":
                return 0
            if line[i : i + 2] == "//":
                break
            if lang == "rust" and ch == "'":
                m_ch = RUST_CHAR_LIT_RE.match(line, i)
                if m_ch:
                    i = m_ch.end()
                    continue
            if ch in ('"', "'", "`"):
                if ch == "'" and lang in ("rust", "go"):
                    i += 1
                    continue
                if ch == "`" and lang == "rust":
                    i += 1
                    continue
                end_q = _find_closed_single_quote_end(line, i, ch)
                if end_q is not None:
                    i = end_q
                    continue
            i += 1
    return 0


def _scan_backtick_toggles(lines: list[str], lang: str) -> list[tuple[int, int]]:
    """Return `(line_idx, first_pos)` for lines containing an odd number of unquoted backticks."""
    toggles: list[tuple[int, int]] = []
    for idx, line in enumerate(lines):
        i = 0
        n = len(line)
        positions: list[int] = []
        while i < n:
            ch = line[i]
            if lang == "js" and ch == _BS and i + 1 < n:
                i += 2
                continue
            if line[i : i + 2] == "//":
                break
            if line[i : i + 2] == "/*":
                end_c = line.find("*/", i + 2)
                if end_c == -1:
                    break
                i = end_c + 2
                continue
            if ch == "`":
                positions.append(i)
                i += 1
                continue
            if ch == '"' or (ch == "'" and lang == "js"):
                end_q = _find_closed_single_quote_end(line, i, ch)
                if end_q is not None:
                    i = end_q
                    continue
            i += 1
        if len(positions) % 2 == 1:
            toggles.append((idx, positions[0]))
    return toggles


def _infer_initial_lex_state(hunk: Hunk, lang: str) -> LexState:
    """Infer initial multiline lexer state for a hunk via unambiguous openers + two-state scoring."""
    old_lines = [dl.text for dl in hunk.lines if dl.kind in (" ", "-")]
    if hunk.old_start == 1 and hunk.new_start == 1:
        return LexState()

    if lang == "python":
        toggles: list[tuple[int, str, int]] = []
        for idx, line in enumerate(old_lines):
            for delim, pos in _scan_py_triple_toggles(line):
                toggles.append((idx, delim, pos))
        if not toggles:
            return LexState()

        first_idx, delim, pos = toggles[0]
        if hunk.old_start == 1 and first_idx == 0:
            return LexState()

        line = old_lines[first_idx]
        before = line[:pos].strip()
        after = line[pos + 3 :].strip()

        # Unambiguous Python triple-quote opener: never flip into string mode (preserves fixture edits).
        if before and _is_strict_py_triple_opener(before):
            return LexState()
        if not before:
            if after and after[0] not in ")]},.+;" and not after.startswith("#"):
                return LexState()
            if not after or after.startswith("#"):
                prev_nonempty = ""
                for prev_line in reversed(old_lines[:first_idx]):
                    stripped = prev_line.split("#", 1)[0].strip()
                    if stripped:
                        prev_nonempty = stripped
                        break
                if prev_nonempty and (
                    _PY_HEADER_LINE_RE.match(prev_nonempty)
                    or prev_nonempty[-1] in ("=([{" + _BS)
                    or _PY_OPEN_KW_RE.search(prev_nonempty)
                ):
                    return LexState()

        cand_out = LexState()
        cand_in = LexState(triple_quote=delim)
        score_out = _score_candidate_lex_state(hunk, lang, cand_out)
        score_in = _score_candidate_lex_state(hunk, lang, cand_in)
        if score_in[0] != score_out[0]:
            return cand_in if score_in[0] > score_out[0] else cand_out
        if score_in[1] != score_out[1]:
            return cand_in if score_in[1] > score_out[1] else cand_out

        same_delim_toggles = [t for t in toggles if t[1] == delim]
        if not before and after and after[0] in ")]},.+;":
            return cand_in
        if before:
            return cand_in
        if len(same_delim_toggles) % 2 == 1:
            return cand_in
        return cand_out

    if lang in ("js", "rust", "go"):
        depth = _infer_initial_block_comment(old_lines, hunk.old_start, lang)
        if depth > 0 or lang == "rust" or hunk.old_start == 1:
            return LexState(block_comment_depth=depth)

        bt_toggles = _scan_backtick_toggles(old_lines, lang)
        if not bt_toggles:
            return LexState()

        first_idx, pos = bt_toggles[0]
        line = old_lines[first_idx]
        before = line[:pos].strip()
        after = line[pos + 1 :].strip()

        if before and _is_strict_bt_opener(before, after, old_lines[:first_idx]):
            return LexState()

        cand_out = LexState(in_backtick=False)
        cand_in = LexState(in_backtick=True)
        score_out = _score_candidate_lex_state(hunk, lang, cand_out)
        score_in = _score_candidate_lex_state(hunk, lang, cand_in)
        if score_in[0] != score_out[0]:
            return cand_in if score_in[0] > score_out[0] else cand_out
        if score_in[1] != score_out[1]:
            return cand_in if score_in[1] > score_out[1] else cand_out

        if after and after[0] in ";,)]}.+":
            return cand_in
        if len(bt_toggles) % 2 == 1:
            return cand_in
        return cand_out

    return LexState()


def split_code_and_comment(
    line: str,
    lang: str,
    state: LexState | None = None,
) -> tuple[str, str, str, LexState]:
    """Split a single source line into (code_raw, code_no_strings, comment, next_state).

    Tracks multiline Python triple-quoted strings, JS/TS/Rust/Go `/* ... */` block
    comments, and JS/TS/Go backtick template/raw strings. Handles Rust char literals
    (such as `'"'`) and POSIX shell `#` word-boundary and single-quote rules.
    """
    st = state or LexState()
    triple_quote = st.triple_quote
    block_depth = st.block_comment_depth
    in_backtick = st.in_backtick

    code_raw_parts: list[str] = []
    code_stripped_parts: list[str] = []
    comment_parts: list[str] = []

    i = 0
    n = len(line)

    if triple_quote is not None:
        end_idx = _find_unescaped_triple_quote(line, triple_quote, 0)
        if end_idx == -1:
            return "", "", "", LexState(triple_quote=triple_quote)
        i = end_idx + 3
        triple_quote = None
        code_raw_parts.append(" " * i)
        code_stripped_parts.append(" " * i)

    elif block_depth > 0:
        while i < n and block_depth > 0:
            if lang == "rust" and line[i : i + 2] == "/*":
                block_depth += 1
                comment_parts.append("/*")
                code_raw_parts.append("  ")
                code_stripped_parts.append("  ")
                i += 2
                continue
            if line[i : i + 2] == "*/":
                block_depth -= 1
                comment_parts.append("*/")
                code_raw_parts.append("  ")
                code_stripped_parts.append("  ")
                i += 2
                continue
            comment_parts.append(line[i])
            code_raw_parts.append(" ")
            code_stripped_parts.append(" ")
            i += 1
        if block_depth > 0:
            return "", "", "".join(comment_parts), LexState(block_comment_depth=block_depth)

    elif in_backtick:
        while i < n:
            ch = line[i]
            if lang == "js" and ch == _BS and i + 1 < n:
                code_raw_parts.append(line[i : i + 2])
                code_stripped_parts.append("  ")
                i += 2
                continue
            if ch == "`":
                code_raw_parts.append("`")
                code_stripped_parts.append("`")
                in_backtick = False
                i += 1
                break
            code_raw_parts.append(ch)
            code_stripped_parts.append(" ")
            i += 1
        if in_backtick:
            return "".join(code_raw_parts), "".join(code_stripped_parts), "", LexState(in_backtick=True)

    quote: str | None = None
    string_quotes = {
        "python": ("'", '"'),
        "shell": ("'", '"'),
        "rust": ('"',),
        "js": ("'", '"'),
        "go": ('"',),
        "other": ("'", '"'),
    }[lang]
    uses_hash_comment = lang in ("python", "shell")
    uses_slash_comment = lang in ("rust", "js", "go")
    uses_backtick_string = lang in ("js", "go")

    while i < n:
        ch = line[i]
        if quote is not None:
            code_raw_parts.append(ch)
            if ch == _BS and i + 1 < n and not (lang == "shell" and quote == "'"):
                code_raw_parts.append(line[i + 1])
                code_stripped_parts.append("  ")
                i += 2
                continue
            if ch == quote:
                code_stripped_parts.append(quote)
                quote = None
            else:
                code_stripped_parts.append(" ")
            i += 1
            continue

        if lang == "python" and line[i : i + 3] in ('"""', "'''"):
            delim = line[i : i + 3]
            end_idx = _find_unescaped_triple_quote(line, delim, i + 3)
            if end_idx == -1:
                placeholder = delim[0] * 2 + " " * (n - i - 2)
                code_raw_parts.append(placeholder)
                code_stripped_parts.append(placeholder)
                return (
                    "".join(code_raw_parts),
                    "".join(code_stripped_parts),
                    "".join(comment_parts),
                    LexState(triple_quote=delim),
                )
            span_len = (end_idx + 3) - i
            code_raw_parts.append(line[i : end_idx + 3])
            code_stripped_parts.append('"' + " " * (span_len - 2) + '"')
            i = end_idx + 3
            continue

        if uses_hash_comment and ch == "#":
            if lang == "shell" and i > 0 and line[i - 1] not in (" ", _TAB, ";", "&", "|", "(", ")"):
                code_raw_parts.append(ch)
                code_stripped_parts.append(ch)
                i += 1
                continue
            comment_parts.append(line[i:])
            break

        if uses_slash_comment and line[i : i + 2] == "//":
            comment_parts.append(line[i:])
            break

        if uses_slash_comment and line[i : i + 2] == "/*":
            comment_parts.append("/*")
            code_raw_parts.append("  ")
            code_stripped_parts.append("  ")
            i += 2
            block_depth = 1
            while i < n and block_depth > 0:
                if lang == "rust" and line[i : i + 2] == "/*":
                    block_depth += 1
                    comment_parts.append("/*")
                    code_raw_parts.append("  ")
                    code_stripped_parts.append("  ")
                    i += 2
                    continue
                if line[i : i + 2] == "*/":
                    block_depth -= 1
                    comment_parts.append("*/")
                    code_raw_parts.append("  ")
                    code_stripped_parts.append("  ")
                    i += 2
                    continue
                comment_parts.append(line[i])
                code_raw_parts.append(" ")
                code_stripped_parts.append(" ")
                i += 1
            if block_depth > 0:
                return (
                    "".join(code_raw_parts),
                    "".join(code_stripped_parts),
                    "".join(comment_parts),
                    LexState(block_comment_depth=block_depth),
                )
            continue

        if lang == "rust" and ch == "'":
            m_ch = RUST_CHAR_LIT_RE.match(line, i)
            if m_ch:
                span = m_ch.group(0)
                code_raw_parts.append(span)
                code_stripped_parts.append("'" + " " * (len(span) - 2) + "'")
                i = m_ch.end()
                continue

        if uses_backtick_string and ch == "`":
            code_raw_parts.append("`")
            code_stripped_parts.append("`")
            i += 1
            in_backtick = True
            while i < n:
                bch = line[i]
                if lang == "js" and bch == _BS and i + 1 < n:
                    code_raw_parts.append(line[i : i + 2])
                    code_stripped_parts.append("  ")
                    i += 2
                    continue
                if bch == "`":
                    code_raw_parts.append("`")
                    code_stripped_parts.append("`")
                    in_backtick = False
                    i += 1
                    break
                code_raw_parts.append(bch)
                code_stripped_parts.append(" ")
                i += 1
            if in_backtick:
                return (
                    "".join(code_raw_parts),
                    "".join(code_stripped_parts),
                    "".join(comment_parts),
                    LexState(in_backtick=True),
                )
            continue

        if ch in string_quotes:
            quote = ch
            code_raw_parts.append(ch)
            code_stripped_parts.append(ch)
            i += 1
            continue

        code_raw_parts.append(ch)
        code_stripped_parts.append(ch)
        i += 1

    return (
        "".join(code_raw_parts),
        "".join(code_stripped_parts),
        "".join(comment_parts),
        LexState(triple_quote=triple_quote, block_comment_depth=block_depth, in_backtick=in_backtick),
    )


def has_exemption(comment: str) -> bool:
    cleaned = comment.replace("*/", " ")
    return EXEMPT_RE.search(cleaned) is not None


def detect_skip_marker(code_no_strings: str, lang: str) -> str | None:
    if lang == "rust":
        if RUST_IGNORE_RE.search(code_no_strings):
            return "#[ignore]"
        return None
    patterns = {
        "python": PY_SKIP_PATTERNS,
        "js": JS_SKIP_PATTERNS,
        "go": GO_SKIP_PATTERNS,
    }.get(lang, GENERIC_SKIP_PATTERNS)
    for _, rx in patterns:
        m = rx.search(code_no_strings)
        if m:
            return m.group(0).strip()
    return None


def detect_lint_suppression(code_no_strings: str, comment: str, lang: str) -> str | None:
    if lang == "python":
        m = PY_SUPPRESSION_RE.search(comment)
        if m:
            return m.group(0).strip()
    elif lang == "shell":
        m = SHELL_SUPPRESSION_RE.search(comment)
        if m:
            return m.group(0).strip()
    elif lang == "js":
        m = JS_SUPPRESSION_RE.search(comment)
        if m:
            return m.group(0).strip()
    elif lang == "rust":
        m = RUST_ALLOW_RE.search(code_no_strings)
        if m:
            return m.group(0).strip()
    else:
        m = (
            PY_SUPPRESSION_RE.search(comment)
            or JS_SUPPRESSION_RE.search(comment)
            or SHELL_SUPPRESSION_RE.search(comment)
        )
        if m:
            return m.group(0).strip()
    return None


def _outside_string(code_raw: str, code_no_strings: str, pos: int) -> bool:
    return pos < len(code_no_strings) and code_no_strings[pos] == code_raw[pos]


def detect_vacuous_assertion(code_raw: str, code_no_strings: str, lang: str) -> str | None:
    if lang == "rust":
        m = VACUOUS_RUST_ASSERT_RE.search(code_no_strings)
        if m:
            return m.group(0).strip()
        for m in VACUOUS_RUST_ASSERT_EQ_RE.finditer(code_raw):
            if _outside_string(code_raw, code_no_strings, m.start()):
                return f"assert_eq!({m.group(1)}, {m.group(1)})"
        return None
    for rx in (VACUOUS_ASSERT_CONST_RE, VACUOUS_ASSERT_TRUE_RE, VACUOUS_ASSERT_FALSE_RE):
        m = rx.search(code_no_strings)
        if m:
            return m.group(0).strip().rstrip(",;")
    for label, rx in (
        ("assertEqual", VACUOUS_ASSERT_EQUAL_RE),
        ("assert ==", VACUOUS_ASSERT_EQ_OP_RE),
        ("assert ==", VACUOUS_ASSERT_PAREN_EQ_OP_RE),
        ("expect", VACUOUS_EXPECT_EQ_RE),
    ):
        for m in rx.finditer(code_raw):
            if _outside_string(code_raw, code_no_strings, m.start()):
                return f"{label} with identical operands ({m.group(1)})"
    return None


def _find_func_body_open_brace_after_params(
    code_no_str: str,
    after_params: int,
    limit: int | None = None,
) -> int | None:
    """Find the opening `{` of a function body starting after its closing `)` parameter paren.

    Skips inline return-type object/struct braces (e.g. TS `: { ok: boolean } { body }` or
    Go `struct{ ok bool } { body }`) whenever a subsequent top-level `{` starts the real body.
    """
    n = len(code_no_str) if limit is None else min(limit, len(code_no_str))
    depth = 0
    angle_depth = 0
    i = after_params
    while i < n:
        ch = code_no_str[i]
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif ch == "<" and depth == 0:
            angle_depth += 1
        elif ch == ">" and depth == 0 and angle_depth > 0:
            angle_depth -= 1
        elif ch == ";" and depth == 0 and angle_depth == 0:
            return None
        elif ch == "{" and depth == 0 and angle_depth == 0:
            close_idx = _find_matching_delim(code_no_str, i, "{", "}")
            if close_idx is None or close_idx >= n:
                return i
            # Check if this `{ ... }` is a return-type annotation followed by another `{` body.
            prefix = code_no_str[after_params:i].rstrip()
            looks_like_return_type = bool(
                prefix
                and (
                    ":" in prefix
                    or prefix.endswith(("->", "|", "&", "struct", "interface"))
                )
            )
            if looks_like_return_type:
                j = close_idx + 1
                t_depth = 0
                t_angle = 0
                found_later_brace = False
                while j < n:
                    cj = code_no_str[j]
                    if cj in "([":
                        t_depth += 1
                    elif cj in ")]":
                        if t_depth == 0:
                            break
                        t_depth -= 1
                    elif cj == "<" and t_depth == 0:
                        t_angle += 1
                    elif cj == ">" and t_depth == 0 and t_angle > 0:
                        t_angle -= 1
                    elif cj == ";" and t_depth == 0 and t_angle == 0:
                        break
                    elif cj == "{" and t_depth == 0 and t_angle == 0:
                        found_later_brace = True
                        break
                    j += 1
                if found_later_brace:
                    i = close_idx + 1
                    continue
            return i
        i += 1
    return None


def _find_func_body_open_brace(
    code_no_str: str,
    start: int,
    limit: int | None = None,
    *,
    kw: str = "function",
) -> int | None:
    """Find the opening `{` of a `function`/`fn`/`func` body, skipping generics, params, and return types."""
    n = len(code_no_str) if limit is None else min(limit, len(code_no_str))
    i = start
    angle_depth = 0
    params_close: int | None = None
    while i < n:
        ch = code_no_str[i]
        if ch == "<":
            angle_depth += 1
            i += 1
            continue
        if ch == ">" and angle_depth > 0:
            angle_depth -= 1
            i += 1
            continue
        if angle_depth == 0 and ch == "(":
            close_p = _find_matching_delim(code_no_str, i, "(", ")")
            if close_p is None or close_p >= n:
                return None
            # Go method receiver: `func (r *Recv) name(args) { ... }`.
            if kw == "func" and params_close is None:
                after_recv = code_no_str[close_p + 1 : n].lstrip()
                if re.match(r"^[A-Za-z_]\w*\s*(?:\[[^\]]*\]\s*)?\(", after_recv):
                    i = close_p + 1
                    continue
            params_close = close_p
            break
        if angle_depth == 0 and ch in "{;":
            return None
        i += 1
    if params_close is None:
        return None
    return _find_func_body_open_brace_after_params(code_no_str, params_close + 1, n)


def _strip_def_header(code_no_strings: str) -> str:
    """If `code_no_strings` begins with a function/class header, return only its inline body."""
    m = DEF_LINE_RE.match(code_no_strings)
    if not m:
        return code_no_strings
    kw = m.group("kw")
    if kw in ("def", "class"):
        depth = 0
        for i in range(m.end(), len(code_no_strings)):
            ch = code_no_strings[i]
            if ch in "([":
                depth += 1
            elif ch in ")]":
                depth = max(0, depth - 1)
            elif ch == ":" and depth == 0:
                return code_no_strings[i + 1 :]
        return ""
    brace_idx = _find_func_body_open_brace(code_no_strings, m.end(), kw=kw)
    if brace_idx is not None:
        return code_no_strings[brace_idx + 1 :]
    return ""


def is_assertion_line(code_no_strings: str) -> bool:
    target = _strip_def_header(code_no_strings)
    if not target:
        return False
    return ASSERTION_LINE_RE.search(target) is not None


def _tag_masked_strings(code_raw: str | None, code_no_strings: str) -> tuple[str, dict[str, str]]:
    """Replace space-masked string interiors in `code_no_strings` with safe identifier tags.

    Returns `(tagged_code, tag_map)` so splitters never see operators/keywords inside string
    literals, while `_norm_subject` can restore the exact literal text (preserving dict keys
    like `rows["critical"]` vs `rows["optional"]`).
    """
    if not code_raw or len(code_raw) != len(code_no_strings):
        return code_no_strings, {}
    prefix = "_STRTAG_"
    while prefix in code_no_strings or prefix in code_raw:
        prefix += "_"
    out: list[str] = []
    tag_map: dict[str, str] = {}
    i = 0
    n = len(code_no_strings)
    idx = 0
    while i < n:
        ch = code_no_strings[i]
        if ch in ('"', "'", "`"):
            # Find matching closing delimiter with only space-masked characters in between.
            j = i + 1
            while j < n and code_no_strings[j] == " ":
                j += 1
            if j < n and code_no_strings[j] == ch:
                if j > i + 1:
                    raw_inner = code_raw[i + 1 : j]
                    tag = f"{prefix}{idx}_"
                    idx += 1
                    tag_map[tag] = raw_inner
                    out.append(ch)
                    out.append(tag)
                    out.append(ch)
                else:
                    out.append(ch)
                    out.append(ch)
                i = j + 1
                continue
        out.append(ch)
        i += 1
    return "".join(out), tag_map


def _norm_subject(subject: str, tag_map: dict[str, str] | None = None) -> str:
    s = " ".join(subject.strip().split())
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    s = re.sub(r"\[\s+", "[", s)
    s = re.sub(r"\s+\]", "]", s)
    s = re.sub(r"\s+,", ",", s)
    if tag_map:
        for tag, raw_inner in tag_map.items():
            if tag in s:
                s = s.replace(tag, raw_inner)
    return s


def _py_ast_parse_expr(expr: str) -> tuple[str, ast.expr] | None:
    """Parse a Python expression via stdlib ast.parse; returns `(wrapped_src, body)` or None."""
    s = _unwrap_outer_parens(expr)
    if not s:
        return None
    src = f"({s})"
    try:
        tree = ast.parse(src, mode="eval")
    except (SyntaxError, RecursionError):
        return None
    return src, tree.body


def _py_ast_node_text(src: str, node: ast.AST) -> str:
    seg = ast.get_source_segment(src, node)
    return seg if seg is not None else ast.unparse(node)


def _py_ast_num_literal(src: str, node: ast.AST) -> tuple[str, Decimal] | None:
    """Return `(raw_source, Decimal)` if `node` is a numeric literal (excluding bools)."""
    target = node
    neg = False
    while isinstance(target, ast.UnaryOp) and isinstance(target.op, (ast.UAdd, ast.USub)):
        if isinstance(target.op, ast.USub):
            neg = not neg
        target = target.operand
    if not isinstance(target, ast.Constant) or isinstance(target.value, bool):
        return None
    if isinstance(target.value, int):
        raw_leaf = _py_ast_node_text(src, target).strip()
        try:
            val = Decimal(target.value)
        except (ValueError, InvalidOperation):
            return None
        return (f"-{raw_leaf}", val.copy_negate()) if neg else (raw_leaf, val)
    if not isinstance(target.value, float):
        return None
    raw_leaf = _py_ast_node_text(src, target).strip()
    val = _parse_num_literal(raw_leaf)
    if val is None:
        return None
    if neg:
        return f"-{raw_leaf}", val.copy_negate()
    return raw_leaf, val


def _py_ast_count_conjuncts(node: ast.AST, *, negated: bool = False) -> int:
    """Exact iterative CPython AST conjunct counter for Python boolean expressions."""
    total = 0
    stack: list[tuple[ast.AST, bool]] = [(node, negated)]
    while stack:
        cur, cur_neg = stack.pop()
        if isinstance(cur, ast.UnaryOp) and isinstance(cur.op, ast.Not):
            stack.append((cur.operand, not cur_neg))
            continue
        if isinstance(cur, ast.BoolOp):
            if not cur_neg and isinstance(cur.op, ast.And):
                for v in reversed(cur.values):
                    stack.append((v, False))
                continue
            if cur_neg and isinstance(cur.op, ast.Or):
                for v in reversed(cur.values):
                    stack.append((v, True))
                continue
            total += 1
            continue
        if not cur_neg and isinstance(cur, ast.Compare) and len(cur.ops) > 1:
            total += len(cur.ops)
            continue
        total += 1
    return max(1, total)


def _count_conjuncts(expr: str, *, negated: bool = False, lang: str = "python") -> int:
    """Count independent conjunctive clauses in a Python assertion via stdlib ast.parse.

    Non-Python languages intentionally return 1 (statement-level assertion count) rather than
    attempting heuristic expression parsing without a language AST.
    """
    if lang != "python":
        return 1
    parsed = _py_ast_parse_expr(expr)
    if parsed is None:
        return 1
    return max(1, _py_ast_count_conjuncts(parsed[1], negated=negated))


def _extract_py_call_args(
    text: str, open_paren_idx: int, param_names: tuple[str, ...]
) -> tuple[list[str | None], int] | None:
    """Parse a Python call's arguments via stdlib `ast.Call`, handling lambdas and `*args`/`**kwargs`."""
    balanced = _split_call_args(text, open_paren_idx)
    if balanced is None:
        return None
    close_idx = balanced[1]
    src = f"_f{text[open_paren_idx : close_idx + 1]}"
    try:
        tree = ast.parse(src, mode="eval")
    except (SyntaxError, RecursionError):
        return None
    call = tree.body
    if not isinstance(call, ast.Call):
        return None
    kw_map: dict[str, str] = {}
    for kw in call.keywords:
        if kw.arg is not None:
            kw_map[kw.arg] = _py_ast_node_text(src, kw.value).strip()
    pos: list[str] = []
    for arg in call.args:
        if isinstance(arg, ast.Starred):
            break
        pos.append(_py_ast_node_text(src, arg).strip())
    resolved: list[str | None] = []
    for idx, name in enumerate(param_names):
        if name in kw_map:
            resolved.append(kw_map[name])
        elif idx < len(pos):
            resolved.append(pos[idx])
        else:
            resolved.append(None)
    return resolved, close_idx


def _count_assertion_clauses(code_no_strings: str, lang: str = "python") -> int:
    """Return the number of independent conjunctive checks in an assertion statement.

    For Python, parses the assertion expression with stdlib `ast.parse`. For non-Python
    languages, returns 1 per assertion statement.
    """
    if lang != "python":
        return 1
    target = _strip_def_header(code_no_strings)
    if not target:
        return 1
    total = 0
    cursor = 0
    for head in BINARY_ASSERT_HEAD_RE.finditer(target):
        if head.start() < cursor:
            continue
        head_text = head.group(1)
        if head_text.endswith("("):
            py_call = _extract_py_call_args(target, head.end() - 1, ("expr",))
            if py_call is None:
                continue
            negated = head_text.startswith("assertFalse")
            expr_arg = py_call[0][0]
            if expr_arg is not None:
                total += _count_conjuncts(expr_arg, negated=negated, lang=lang)
            cursor = py_call[1] + 1
            continue
        tail_raw = target[head.end() :]
        lead_ws = len(tail_raw) - len(tail_raw.lstrip())
        tail = tail_raw[lead_ws:]
        tail_offset = head.end() + lead_ws
        # Python `assert` is a statement (not a function call): `assert (a, b)` asserts a tuple.
        cond = _extract_top_level_comma_first(tail)
        total += _count_conjuncts(cond, negated=False, lang=lang)
        cursor = tail_offset + len(cond)

    return max(1, total)


LEGACY_OCTAL_INT_RE = re.compile(r"^[+-]?0[0-9_]+$")


def _parse_num_literal(raw: str, lang: str = "") -> Decimal | None:
    if lang == "python":
        parsed = _py_ast_parse_expr(raw)
        if parsed is None:
            return None
        num = _py_ast_num_literal(parsed[0], parsed[1])
        return num[1] if num is not None else None
    s = re.sub(r"^([+-])\s+", r"\1", raw.strip())
    if lang in ("go", "js") and LEGACY_OCTAL_INT_RE.match(s):
        return None
    if not PURE_NUM_RE.match(s):
        return None
    cleaned = RUST_NUM_SUFFIX_RE.sub("", s).replace("_", "")
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not val.is_finite():
        return None
    return val


def _split_call_args(text: str, open_paren_idx: int) -> tuple[list[str], int] | None:
    """Parse balanced arguments starting at `(` index; returns (args, close_paren_idx)."""
    n = len(text)
    if open_paren_idx >= n or text[open_paren_idx] != "(":
        return None
    depth = 0
    args: list[str] = []
    start = open_paren_idx + 1
    i = open_paren_idx
    while i < n:
        ch = text[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                tail = text[start:i].strip()
                if tail or args:
                    args.append(tail)
                return args, i
            if depth < 0:
                return None
        elif ch == "," and depth == 1:
            args.append(text[start:i].strip())
            start = i + 1
        i += 1
    return None


def _unwrap_outer_parens(expr: str) -> str:
    s = expr.strip()
    while len(s) >= 2 and s[0] == "(" and s[-1] == ")":
        depth = 0
        matched_end = False
        for i, ch in enumerate(s):
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
                if depth == 0:
                    matched_end = i == len(s) - 1
                    break
        if matched_end:
            s = s[1:-1].strip()
        else:
            break
    return s


_NON_PY_OPAQUE_KWS = frozenset({"if", "else", "match", "while", "loop"})


def _extract_single_non_py_comparison(expr: str, *, negated: bool = False) -> tuple[str, str, str, bool] | None:
    """Extract a single flat binary comparison `lhs OP rhs` from a non-Python expression.

    Intentionally returns None if the expression contains top-level logical/ternary/control-flow
    syntax (`&&`, `||`, `?`, `:`, `=>`, `if`, `match`, `else`, `while`, `loop`) or multiple
    comparison operators, avoiding brittle hand-rolled expression parsing.
    """
    s = _unwrap_outer_parens(expr)
    if not s:
        return None
    while s.startswith("!("):
        parsed = _split_call_args(s, 1)
        if parsed is None or parsed[1] != len(s) - 1:
            break
        negated = not negated
        s = _unwrap_outer_parens(s[1:])
        if not s:
            return None
    depth = 0
    op_found: tuple[int, str, int] | None = None
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in "([{":
            depth += 1
            i += 1
            continue
        if ch in ")]}":
            depth = max(0, depth - 1)
            i += 1
            continue
        if depth == 0:
            two = s[i : i + 2]
            if two in ("&&", "||", "=>"):
                return None
            if two in ("->", "<<", ">>", "::"):
                i += 2
                continue
            if ch in ("?", ":"):
                return None
            if ch.isalpha() or ch == "_":
                j = i + 1
                while j < n and (s[j].isalnum() or s[j] == "_"):
                    j += 1
                if not (i >= 2 and s[i - 2 : i] == "r#") and s[i:j] in _NON_PY_OPAQUE_KWS:
                    return None
                i = j
                continue
            three = s[i : i + 3]
            if three in ("===", "!=="):
                if op_found is not None:
                    return None
                op_found = (i, three[:2], i + 3)
                i += 3
                continue
            if two in (">=", "<=", "==", "!="):
                if op_found is not None:
                    return None
                op_found = (i, two, i + 2)
                i += 2
                continue
            if ch in (">", "<"):
                if op_found is not None:
                    return None
                op_found = (i, ch, i + 1)
                i += 1
                continue
        i += 1
    if op_found is None:
        return None
    lhs = _unwrap_outer_parens(s[: op_found[0]])
    rhs = _unwrap_outer_parens(s[op_found[2] :])
    if not lhs or not rhs:
        return None
    return lhs, op_found[1], rhs, negated


def _make_bound(
    subject_raw: str,
    op: str,
    num_raw: str,
    lineno: int,
    exempt_source_id: int | None,
    *,
    negated: bool = False,
    tag_map: dict[str, str] | None = None,
    parsed_val: Decimal | None = None,
    lang: str = "",
) -> NumericBound | None:
    val = parsed_val if parsed_val is not None else _parse_num_literal(num_raw, lang)
    if val is None:
        return None
    subj = _norm_subject(subject_raw, tag_map)
    if not subj or not re.search(r"[A-Za-z_]", subj):
        return None
    effective_op = op
    if negated:
        effective_op = {">=": "<", ">": "<=", "<=": ">", "<": ">="}[op]
    if effective_op == ">=":
        return NumericBound("floor", subj, effective_op, num_raw.strip(), val, True, lineno, exempt_source_id)
    if effective_op == ">":
        return NumericBound("floor", subj, effective_op, num_raw.strip(), val, False, lineno, exempt_source_id)
    if effective_op == "<=":
        return NumericBound("ceil", subj, effective_op, num_raw.strip(), val, True, lineno, exempt_source_id)
    if effective_op == "<":
        return NumericBound("ceil", subj, effective_op, num_raw.strip(), val, False, lineno, exempt_source_id)
    return None


_PY_AST_CMP_OP: dict[type[ast.cmpop], str] = {
    ast.GtE: ">=",
    ast.Gt: ">",
    ast.LtE: "<=",
    ast.Lt: "<",
}
_FLIP_DIR = {"<=": ">=", "<": ">", ">=": "<=", ">": "<"}


def _py_ast_extract_bounds(
    node: ast.AST,
    src: str,
    lineno: int,
    exempt_source_id: int | None,
    *,
    negated: bool = False,
    tag_map: dict[str, str] | None = None,
) -> list[NumericBound]:
    bounds: list[NumericBound] = []
    stack: list[tuple[ast.AST, bool]] = [(node, negated)]
    while stack:
        cur, cur_neg = stack.pop()
        if isinstance(cur, ast.UnaryOp) and isinstance(cur.op, ast.Not):
            stack.append((cur.operand, not cur_neg))
            continue
        if isinstance(cur, ast.BoolOp):
            if not cur_neg and isinstance(cur.op, ast.And):
                for v in reversed(cur.values):
                    stack.append((v, False))
                continue
            if cur_neg and isinstance(cur.op, ast.Or):
                for v in reversed(cur.values):
                    stack.append((v, True))
                continue
            continue
        if isinstance(cur, ast.Compare):
            if cur_neg and len(cur.ops) > 1:
                continue
            lefts = [cur.left, *cur.comparators[:-1]]
            for lhs_n, op_n, rhs_n in zip(lefts, cur.ops, cur.comparators):
                op = _PY_AST_CMP_OP.get(type(op_n))
                if op is None:
                    continue
                l_num = _py_ast_num_literal(src, lhs_n)
                r_num = _py_ast_num_literal(src, rhs_n)
                if r_num is not None and l_num is None:
                    b = _make_bound(
                        _py_ast_node_text(src, lhs_n),
                        op,
                        r_num[0],
                        lineno,
                        exempt_source_id,
                        negated=cur_neg,
                        tag_map=tag_map,
                        parsed_val=r_num[1],
                    )
                    if b:
                        bounds.append(b)
                elif l_num is not None and r_num is None:
                    b = _make_bound(
                        _py_ast_node_text(src, rhs_n),
                        _FLIP_DIR[op],
                        l_num[0],
                        lineno,
                        exempt_source_id,
                        negated=cur_neg,
                        tag_map=tag_map,
                        parsed_val=l_num[1],
                    )
                    if b:
                        bounds.append(b)
    return bounds


def _extract_bounds_from_expr(
    expr: str,
    lineno: int,
    exempt_source_id: int | None,
    *,
    negated: bool = False,
    tag_map: dict[str, str] | None = None,
    lang: str = "",
) -> list[NumericBound]:
    if lang == "python":
        parsed = _py_ast_parse_expr(expr)
        if parsed is None:
            return []
        return _py_ast_extract_bounds(
            parsed[1], parsed[0], lineno, exempt_source_id, negated=negated, tag_map=tag_map
        )

    cmp_parts = _extract_single_non_py_comparison(expr, negated=negated)
    if cmp_parts is None:
        return []
    lhs, op, rhs, eff_neg = cmp_parts
    if op not in (">=", ">", "<=", "<"):
        return []
    lhs_is_num = _parse_num_literal(lhs, lang) is not None
    rhs_is_num = _parse_num_literal(rhs, lang) is not None
    if rhs_is_num and not lhs_is_num:
        b = _make_bound(lhs, op, rhs, lineno, exempt_source_id, negated=eff_neg, tag_map=tag_map, lang=lang)
        return [b] if b else []
    if lhs_is_num and not rhs_is_num:
        b = _make_bound(rhs, _FLIP_DIR[op], lhs, lineno, exempt_source_id, negated=eff_neg, tag_map=tag_map, lang=lang)
        return [b] if b else []
    return []


def _extract_top_level_comma_first(text: str) -> str:
    """Return text up to the first top-level comma or semicolon (outside parens/brackets)."""
    depth = 0
    for i, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch in (",", ";") and depth == 0:
            return text[:i].strip()
    return text.strip()


def extract_numeric_bounds(
    code_no_strings: str,
    lineno: int,
    exempt_source_id: int | None = None,
    code_raw: str | None = None,
    lang: str = "",
) -> list[NumericBound]:
    tagged, tag_map = _tag_masked_strings(code_raw, code_no_strings)
    code_no_strings = _strip_def_header(tagged)
    if not code_no_strings or ASSERTION_LINE_RE.search(code_no_strings) is None:
        return []
    bounds: list[NumericBound] = []
    op_for_method = {
        "assertGreaterEqual": ">=",
        "assertGreater": ">",
        "assertLessEqual": "<=",
        "assertLess": "<",
        "GreaterOrEqual": ">=",
        "Greater": ">",
        "LessOrEqual": "<=",
        "Less": "<",
        "toBeGreaterThanOrEqual": ">=",
        "toBeGreaterThan": ">",
        "toBeLessThanOrEqual": "<=",
        "toBeLessThan": "<",
    }
    flip_dir = {"<=": ">=", "<": ">", ">=": "<=", ">": "<"}

    # 1. Python unittest assertGreaterEqual / assertGreater / assertLessEqual / assertLess.
    for m in UNITTEST_BOUND_CALL_RE.finditer(code_no_strings):
        if lang == "python":
            py_call = _extract_py_call_args(code_no_strings, m.end() - 1, ("a", "b"))
            if py_call is None or py_call[0][0] is None or py_call[0][1] is None:
                continue
            raw_a0, raw_a1 = py_call[0][0], py_call[0][1]
        else:
            parsed = _split_call_args(code_no_strings, m.end() - 1)
            if not parsed or len(parsed[0]) < 2:
                continue
            raw_a0, raw_a1 = parsed[0][0], parsed[0][1]
        op = op_for_method[m.group(1)]
        a0, a1 = _unwrap_outer_parens(raw_a0), _unwrap_outer_parens(raw_a1)
        if _parse_num_literal(a1, lang) is not None and _parse_num_literal(a0, lang) is None:
            b = _make_bound(a0, op, a1, lineno, exempt_source_id, tag_map=tag_map, lang=lang)
            if b:
                bounds.append(b)
        elif _parse_num_literal(a0, lang) is not None and _parse_num_literal(a1, lang) is None:
            b = _make_bound(a1, flip_dir[op], a0, lineno, exempt_source_id, tag_map=tag_map, lang=lang)
            if b:
                bounds.append(b)

    # 2. Go testify assert.GreaterOrEqual(t, a, b) / require.Less(t, a, b).
    for m in TESTIFY_BOUND_CALL_RE.finditer(code_no_strings):
        parsed = _split_call_args(code_no_strings, m.end() - 1)
        if not parsed:
            continue
        args, _ = parsed
        if len(args) < 3:
            continue
        op = op_for_method[m.group(1)]
        a1, a2 = _unwrap_outer_parens(args[1]), _unwrap_outer_parens(args[2])
        if _parse_num_literal(a2, lang) is not None and _parse_num_literal(a1, lang) is None:
            b = _make_bound(a1, op, a2, lineno, exempt_source_id, tag_map=tag_map, lang=lang)
            if b:
                bounds.append(b)
        elif _parse_num_literal(a1, lang) is not None and _parse_num_literal(a2, lang) is None:
            b = _make_bound(a2, flip_dir[op], a1, lineno, exempt_source_id, tag_map=tag_map, lang=lang)
            if b:
                bounds.append(b)

    # 3. JS/TS expect(subject)[.not].toBeGreaterThanOrEqual(val).
    for m in EXPECT_CALL_RE.finditer(code_no_strings):
        parsed_subj = _split_call_args(code_no_strings, m.end() - 1)
        if not parsed_subj:
            continue
        subj_args, close_idx = parsed_subj
        if not subj_args:
            continue
        m_match = EXPECT_MATCHER_RE.match(code_no_strings[close_idx + 1 :])
        if not m_match:
            continue
        neg = m_match.group(1) is not None
        op = op_for_method[m_match.group(2)]
        val_open_idx = close_idx + 1 + m_match.end() - 1
        parsed_val = _split_call_args(code_no_strings, val_open_idx)
        if not parsed_val or not parsed_val[0]:
            continue
        b = _make_bound(subj_args[0], op, parsed_val[0][0], lineno, exempt_source_id, negated=neg, tag_map=tag_map, lang=lang)
        if b:
            bounds.append(b)

    # 4. Binary/chained/compound assertion expressions (assert, assert!, assertTrue, assertFalse).
    cursor = 0
    for head in BINARY_ASSERT_HEAD_RE.finditer(code_no_strings):
        if head.start() < cursor:
            continue
        head_text = head.group(1)
        if head_text.endswith("("):
            if lang == "python" and head_text.startswith(("assertTrue", "assertFalse")):
                py_call = _extract_py_call_args(code_no_strings, head.end() - 1, ("expr",))
                if py_call is None:
                    continue
                cond, close_idx = py_call[0][0], py_call[1]
            else:
                parsed = _split_call_args(code_no_strings, head.end() - 1)
                if not parsed or not parsed[0]:
                    continue
                cond, close_idx = parsed[0][0], parsed[1]
            negated = head_text.startswith("assertFalse")
            if cond is not None:
                bounds.extend(_extract_bounds_from_expr(cond, lineno, exempt_source_id, negated=negated, tag_map=tag_map, lang=lang))
            cursor = close_idx + 1
            continue

        tail_raw = code_no_strings[head.end() :]
        lead_ws = len(tail_raw) - len(tail_raw.lstrip())
        tail = tail_raw[lead_ws:]
        tail_offset = head.end() + lead_ws
        if lang != "python" and tail.startswith("("):
            parsed = _split_call_args(tail, 0)
            if parsed and parsed[0]:
                after_close = tail[parsed[1] + 1 :].strip()
                if not after_close or after_close[0] in (",", ";"):
                    cond = parsed[0][0]
                    bounds.extend(_extract_bounds_from_expr(cond, lineno, exempt_source_id, negated=False, tag_map=tag_map, lang=lang))
                    cursor = tail_offset + parsed[1] + 1
                    continue
        cond = _extract_top_level_comma_first(tail)
        bounds.extend(_extract_bounds_from_expr(cond, lineno, exempt_source_id, negated=False, tag_map=tag_map, lang=lang))
        cursor = tail_offset + len(cond)
    return bounds


def _py_ast_extract_equalities(
    node: ast.AST,
    src: str,
    lineno: int,
    *,
    negated: bool = False,
    tag_map: dict[str, str] | None = None,
) -> list[NumericEquality]:
    eqs: list[NumericEquality] = []
    stack: list[tuple[ast.AST, bool]] = [(node, negated)]
    while stack:
        cur, cur_neg = stack.pop()
        if isinstance(cur, ast.UnaryOp) and isinstance(cur.op, ast.Not):
            stack.append((cur.operand, not cur_neg))
            continue
        if isinstance(cur, ast.BoolOp):
            if not cur_neg and isinstance(cur.op, ast.And):
                for v in reversed(cur.values):
                    stack.append((v, False))
                continue
            if cur_neg and isinstance(cur.op, ast.Or):
                for v in reversed(cur.values):
                    stack.append((v, True))
                continue
            continue
        if isinstance(cur, ast.Compare):
            if cur_neg and len(cur.ops) > 1:
                continue
            target_op = ast.NotEq if cur_neg else ast.Eq
            lefts = [cur.left, *cur.comparators[:-1]]
            for lhs_n, op_n, rhs_n in zip(lefts, cur.ops, cur.comparators):
                if not isinstance(op_n, target_op):
                    continue
                l_num = _py_ast_num_literal(src, lhs_n)
                r_num = _py_ast_num_literal(src, rhs_n)
                if r_num is not None and l_num is None:
                    subj = _norm_subject(_py_ast_node_text(src, lhs_n), tag_map)
                    if subj:
                        eqs.append(NumericEquality(subj, r_num[1], lineno))
                elif l_num is not None and r_num is None:
                    subj = _norm_subject(_py_ast_node_text(src, rhs_n), tag_map)
                    if subj:
                        eqs.append(NumericEquality(subj, l_num[1], lineno))
    return eqs


def _extract_equalities_from_expr(
    expr: str,
    lineno: int,
    tag_map: dict[str, str] | None = None,
    *,
    negated: bool = False,
    lang: str = "",
) -> list[NumericEquality]:
    """Extract numeric equality checks (`subject == M` or `M == subject`) from an assertion expression."""
    if lang == "python":
        parsed = _py_ast_parse_expr(expr)
        if parsed is None:
            return []
        return _py_ast_extract_equalities(parsed[1], parsed[0], lineno, negated=negated, tag_map=tag_map)

    cmp_parts = _extract_single_non_py_comparison(expr, negated=negated)
    if cmp_parts is None:
        return []
    lhs, op, rhs, eff_neg = cmp_parts
    if not ((not eff_neg and op == "==") or (eff_neg and op == "!=")):
        return []
    r_val = _parse_num_literal(rhs, lang)
    l_val = _parse_num_literal(lhs, lang)
    if r_val is not None and l_val is None and lhs.strip():
        return [NumericEquality(_norm_subject(lhs, tag_map), r_val, lineno)]
    if l_val is not None and r_val is None and rhs.strip():
        return [NumericEquality(_norm_subject(rhs, tag_map), l_val, lineno)]
    return []


def extract_numeric_equalities(
    code_no_strings: str,
    lineno: int,
    code_raw: str | None = None,
    lang: str = "",
) -> list[NumericEquality]:
    """Extract numeric equality assertions (`==`, `assertEqual`, `assert_eq!`, `.toBe`, `assert.Equal`)."""
    eqs: list[NumericEquality] = []
    if not is_assertion_line(code_no_strings):
        return eqs
    tagged, tag_map = _tag_masked_strings(code_raw, code_no_strings)
    code_no_strings = _strip_def_header(tagged)

    for m in UNITTEST_EQ_CALL_RE.finditer(code_no_strings):
        if lang == "python":
            py_call = _extract_py_call_args(code_no_strings, m.end() - 1, ("first", "second"))
            if py_call is None or py_call[0][0] is None or py_call[0][1] is None:
                continue
            a0, a1 = py_call[0][0], py_call[0][1]
        else:
            parsed = _split_call_args(code_no_strings, m.end() - 1)
            if not parsed or len(parsed[0]) < 2:
                continue
            a0, a1 = parsed[0][0], parsed[0][1]
        v0, v1 = _parse_num_literal(a0, lang), _parse_num_literal(a1, lang)
        if v1 is not None and v0 is None and a0.strip():
            eqs.append(NumericEquality(_norm_subject(a0, tag_map), v1, lineno))
        elif v0 is not None and v1 is None and a1.strip():
            eqs.append(NumericEquality(_norm_subject(a1, tag_map), v0, lineno))

    for m in RUST_EQ_CALL_RE.finditer(code_no_strings):
        parsed = _split_call_args(code_no_strings, m.end() - 1)
        if not parsed or len(parsed[0]) < 2:
            continue
        a0, a1 = parsed[0][0], parsed[0][1]
        v0, v1 = _parse_num_literal(a0, lang), _parse_num_literal(a1, lang)
        if v1 is not None and v0 is None and a0.strip():
            eqs.append(NumericEquality(_norm_subject(a0, tag_map), v1, lineno))
        elif v0 is not None and v1 is None and a1.strip():
            eqs.append(NumericEquality(_norm_subject(a1, tag_map), v0, lineno))

    for m in TESTIFY_EQ_CALL_RE.finditer(code_no_strings):
        parsed = _split_call_args(code_no_strings, m.end() - 1)
        if not parsed or len(parsed[0]) < 3:
            continue
        a1, a2 = parsed[0][1], parsed[0][2]
        v1, v2 = _parse_num_literal(a1, lang), _parse_num_literal(a2, lang)
        if v1 is not None and v2 is None and a2.strip():
            eqs.append(NumericEquality(_norm_subject(a2, tag_map), v1, lineno))
        elif v2 is not None and v1 is None and a1.strip():
            eqs.append(NumericEquality(_norm_subject(a1, tag_map), v2, lineno))

    for m in EXPECT_CALL_RE.finditer(code_no_strings):
        parsed_subj = _split_call_args(code_no_strings, m.end() - 1)
        if not parsed_subj or not parsed_subj[0]:
            continue
        subj, close_idx = parsed_subj[0][0], parsed_subj[1]
        m_mat = EXPECT_EQ_MATCHER_RE.match(code_no_strings[close_idx + 1 :])
        if not m_mat:
            continue
        open_arg = close_idx + 1 + m_mat.end() - 1
        parsed_arg = _split_call_args(code_no_strings, open_arg)
        if not parsed_arg or not parsed_arg[0]:
            continue
        val = _parse_num_literal(parsed_arg[0][0], lang)
        if val is not None and subj.strip() and _parse_num_literal(subj, lang) is None:
            eqs.append(NumericEquality(_norm_subject(subj, tag_map), val, lineno))

    cursor = 0
    for head in BINARY_ASSERT_HEAD_RE.finditer(code_no_strings):
        if head.start() < cursor:
            continue
        head_text = head.group(1)
        if head_text.endswith("("):
            if lang == "python" and head_text.startswith(("assertTrue", "assertFalse")):
                py_call = _extract_py_call_args(code_no_strings, head.end() - 1, ("expr",))
                if py_call is None:
                    continue
                expr_arg, close_idx = py_call[0][0], py_call[1]
            else:
                parsed = _split_call_args(code_no_strings, head.end() - 1)
                if not parsed or not parsed[0]:
                    continue
                expr_arg, close_idx = parsed[0][0], parsed[1]
            negated = head_text.startswith("assertFalse")
            if expr_arg is not None:
                eqs.extend(_extract_equalities_from_expr(expr_arg, lineno, tag_map, negated=negated, lang=lang))
            cursor = close_idx + 1
            continue
        tail_raw = code_no_strings[head.end() :]
        lead_ws = len(tail_raw) - len(tail_raw.lstrip())
        tail = tail_raw[lead_ws:]
        tail_offset = head.end() + lead_ws
        if lang != "python" and tail.startswith("("):
            parsed = _split_call_args(tail, 0)
            if parsed and parsed[0]:
                after_close = tail[parsed[1] + 1 :].strip()
                if not after_close or after_close[0] in (",", ";"):
                    eqs.extend(_extract_equalities_from_expr(parsed[0][0], lineno, tag_map, lang=lang))
                    cursor = tail_offset + parsed[1] + 1
                    continue
        cond = _extract_top_level_comma_first(tail)
        eqs.extend(_extract_equalities_from_expr(cond, lineno, tag_map, lang=lang))
        cursor = tail_offset + len(cond)
    return eqs


def _bound_satisfied_by_equalities(bound: NumericBound, equalities: list[NumericEquality]) -> bool:
    """Return True if an added `subject == M` strictly strengthens/satisfies `bound`."""
    for eq in equalities:
        if eq.subject != bound.subject:
            continue
        if bound.direction == "floor":
            if bound.inclusive and eq.value >= bound.value:
                return True
            if not bound.inclusive and eq.value > bound.value:
                return True
        else:
            if bound.inclusive and eq.value <= bound.value:
                return True
            if not bound.inclusive and eq.value < bound.value:
                return True
    return False


def _canonicalize_stmt(code_raw: str, lang: str) -> str:
    """Collapse whitespace outside string literals while preserving exact characters inside quotes."""
    s = code_raw.strip()
    if not s:
        return ""
    out: list[str] = []
    i = 0
    n = len(s)
    in_ws = False
    string_quotes = {
        "python": ("'", '"'),
        "shell": ("'", '"'),
        "rust": ('"',),
        "js": ("'", '"', "`"),
        "go": ('"', "`"),
        "other": ("'", '"', "`"),
    }[lang]
    while i < n:
        ch = s[i]
        if lang == "python" and s[i : i + 3] in ('"""', "'''"):
            if in_ws and out:
                out.append(" ")
            in_ws = False
            delim = s[i : i + 3]
            out.append(delim)
            i += 3
            while i < n:
                if s[i] == _BS and i + 1 < n:
                    out.append(s[i : i + 2])
                    i += 2
                    continue
                if s[i : i + 3] == delim:
                    out.append(delim)
                    i += 3
                    break
                out.append(s[i])
                i += 1
            continue
        if lang == "rust" and ch == "'":
            m_ch = RUST_CHAR_LIT_RE.match(s, i)
            if m_ch:
                if in_ws and out:
                    out.append(" ")
                in_ws = False
                out.append(m_ch.group(0))
                i = m_ch.end()
                continue
        if ch in string_quotes:
            if in_ws and out:
                out.append(" ")
            in_ws = False
            q = ch
            out.append(q)
            i += 1
            allow_bs = not ((lang == "shell" and q == "'") or (lang == "go" and q == "`"))
            while i < n:
                qc = s[i]
                if allow_bs and qc == _BS and i + 1 < n:
                    out.append(s[i : i + 2])
                    i += 2
                    continue
                out.append(qc)
                i += 1
                if qc == q:
                    break
            continue
        if ch.isspace():
            in_ws = True
            i += 1
            continue
        if in_ws and out:
            out.append(" ")
        in_ws = False
        out.append(ch)
        i += 1
    return "".join(out)


def _is_weakened_bound(old: NumericBound, new: NumericBound) -> bool:
    if old.direction != new.direction:
        return False
    if old.direction == "floor":
        return new.value < old.value or (new.value == old.value and new.inclusive and not old.inclusive)
    return new.value > old.value or (new.value == old.value and new.inclusive and not old.inclusive)


def _pair_bounds_step(
    removed_bounds: list[NumericBound],
    added_bounds: list[NumericBound],
    *,
    allow_subject_mismatch: bool = True,
    added_equalities: list[NumericEquality] | None = None,
) -> tuple[list[tuple[NumericBound, NumericBound]], list[NumericBound], list[NumericBound]]:
    """Pair old and new numeric bounds, returning (weakened_pairs, unmatched_rem, unmatched_add)."""
    eqs = added_equalities or []
    if not removed_bounds:
        return [], [], list(added_bounds)

    # Cancel identical (direction, subject, value, inclusive) bounds that survived unchanged.
    rem_exact = Counter((b.direction, b.subject, b.value, b.inclusive) for b in removed_bounds)
    add_exact = Counter((b.direction, b.subject, b.value, b.inclusive) for b in added_bounds)
    shared = rem_exact & add_exact

    rem_left: list[NumericBound] = []
    rem_skip = Counter(shared)
    for b in removed_bounds:
        key = (b.direction, b.subject, b.value, b.inclusive)
        if rem_skip[key] > 0:
            rem_skip[key] -= 1
        else:
            rem_left.append(b)

    add_left: list[NumericBound] = []
    add_skip = Counter(shared)
    for b in added_bounds:
        key = (b.direction, b.subject, b.value, b.inclusive)
        if add_skip[key] > 0:
            add_skip[key] -= 1
        else:
            add_left.append(b)

    weakened: list[tuple[NumericBound, NumericBound]] = []
    used_rem: set[int] = set()
    used_add: set[int] = set()

    # Mark removed bounds already satisfied by an added equality (e.g. `>= 100` -> `== 100`)
    # BEFORE Pass 1 pairing so adding `== 100` alongside `>= 1` does not falsely pair the
    # strengthened `>= 100` against `>= 1`, nor leak into Pass 2.
    if eqs:
        for ri, rb in enumerate(rem_left):
            if _bound_satisfied_by_equalities(rb, eqs):
                used_rem.add(ri)

    # Pass 1: pair by exact (direction, subject).
    for ri, rb in enumerate(rem_left):
        if ri in used_rem:
            continue
        for ai, ab in enumerate(add_left):
            if ai in used_add:
                continue
            if rb.direction == ab.direction and rb.subject == ab.subject:
                used_rem.add(ri)
                used_add.add(ai)
                if _is_weakened_bound(rb, ab):
                    weakened.append((rb, ab))
                break

    # Pass 2 (same-block only): pair remaining unmatched bounds of the same direction (e.g. renamed variable).
    if allow_subject_mismatch:
        for direction in ("floor", "ceil"):
            rem_un = [(ri, rb) for ri, rb in enumerate(rem_left) if ri not in used_rem and rb.direction == direction]
            add_un = [(ai, ab) for ai, ab in enumerate(add_left) if ai not in used_add and ab.direction == direction]
            for (ri, rb), (ai, ab) in zip(rem_un, add_un):
                used_rem.add(ri)
                used_add.add(ai)
                if _is_weakened_bound(rb, ab):
                    weakened.append((rb, ab))

    unmatched_rem = [rb for ri, rb in enumerate(rem_left) if ri not in used_rem]
    unmatched_add = [ab for ai, ab in enumerate(add_left) if ai not in used_add]
    return weakened, unmatched_rem, unmatched_add


def detect_weakened_bounds(
    removed_bounds: list[NumericBound],
    added_bounds: list[NumericBound],
    *,
    allow_subject_mismatch: bool = True,
    added_equalities: list[NumericEquality] | None = None,
) -> list[tuple[NumericBound, NumericBound]]:
    """Pair old and new numeric bounds in a hunk and return weakened (old, new) pairs."""
    weakened, _, _ = _pair_bounds_step(
        removed_bounds,
        added_bounds,
        allow_subject_mismatch=allow_subject_mismatch,
        added_equalities=added_equalities,
    )
    return weakened


def _split_top_level_semicolons(code_raw: str, code_no_str: str) -> list[tuple[str, str]]:
    """Split a single logical statement on top-level `;` (outside parens/brackets/braces)."""
    parts: list[tuple[str, str]] = []
    depth = 0
    start = 0
    n = min(len(code_raw), len(code_no_str))
    for i in range(n):
        ch = code_no_str[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == ";" and depth == 0:
            r_seg = code_raw[start:i]
            s_seg = code_no_str[start:i]
            if s_seg.strip():
                parts.append((r_seg, s_seg))
            start = i + 1
    r_tail = code_raw[start:]
    s_tail = code_no_str[start:]
    if s_tail.strip():
        parts.append((r_tail, s_tail))
    return parts


def _find_matching_delim(text: str, open_idx: int, open_ch: str, close_ch: str) -> int | None:
    n = len(text)
    if open_idx < 0 or open_idx >= n or text[open_idx] != open_ch:
        return None
    depth = 0
    for i in range(open_idx, n):
        ch = text[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                return i if ch == close_ch else None
            if depth < 0:
                return None
    return None


def _extract_callback_body_in_parens(
    code_raw: str,
    code_no_str: str,
    open_paren: int,
    close_paren: int,
) -> tuple[tuple[str, str], tuple[str, str]] | None:
    """Extract an inline braced closure/function body (`=> {}`, `function() {}`, `func() {}`, `|...| {}`) inside `(...)`."""
    depth = 0
    i = open_paren + 1
    while i < close_paren:
        ch = code_no_str[i]
        if depth == 0 and code_no_str[i : i + 2] == "=>":
            j = i + 2
            while j < close_paren and code_no_str[j].isspace():
                j += 1
            if j < close_paren and code_no_str[j] == "{":
                close_brace = _find_matching_delim(code_no_str, j, "{", "}")
                if close_brace is not None and close_brace < close_paren:
                    return (
                        (code_raw[j + 1 : close_brace], code_no_str[j + 1 : close_brace]),
                        (code_raw[close_paren + 1 :], code_no_str[close_paren + 1 :]),
                    )
            i += 2
            continue
        if depth == 0 and code_no_str[i] == "|":
            # Rust closure `|args| { ... }` or `|| -> T { ... }`.
            p_depth = 0
            k = i + 1
            while k < close_paren:
                ck = code_no_str[k]
                if ck in "([<":
                    p_depth += 1
                elif ck in ")]>":
                    p_depth = max(0, p_depth - 1)
                elif p_depth == 0 and ck == "|":
                    break
                elif p_depth == 0 and ck in ";{}":
                    k = close_paren
                    break
                k += 1
            if k < close_paren and code_no_str[k] == "|":
                j = k + 1
                ann_depth = 0
                while j < close_paren:
                    c = code_no_str[j]
                    if c in "([<":
                        ann_depth += 1
                    elif c in ")]>":
                        ann_depth = max(0, ann_depth - 1)
                    elif ann_depth == 0 and c == "{":
                        break
                    elif ann_depth == 0 and c in ",;":
                        j = close_paren
                        break
                    j += 1
                if j < close_paren and code_no_str[j] == "{":
                    close_brace = _find_matching_delim(code_no_str, j, "{", "}")
                    if close_brace is not None and close_brace < close_paren:
                        return (
                            (code_raw[j + 1 : close_brace], code_no_str[j + 1 : close_brace]),
                            (code_raw[close_paren + 1 :], code_no_str[close_paren + 1 :]),
                        )
        if depth == 0:
            for kw in ("function", "func"):
                kw_len = len(kw)
                if code_no_str[i : i + kw_len] != kw:
                    continue
                before_ok = i == open_paren + 1 or not (code_no_str[i - 1].isalnum() or code_no_str[i - 1] in "_$")
                after_ok = i + kw_len == close_paren or not (
                    code_no_str[i + kw_len].isalnum() or code_no_str[i + kw_len] in "_$"
                )
                if not (before_ok and after_ok):
                    continue
                body_open = _find_func_body_open_brace(code_no_str, i + kw_len, close_paren, kw=kw)
                if body_open is not None and body_open < close_paren:
                    close_brace = _find_matching_delim(code_no_str, body_open, "{", "}")
                    if close_brace is not None and close_brace < close_paren:
                        return (
                            (code_raw[body_open + 1 : close_brace], code_no_str[body_open + 1 : close_brace]),
                            (code_raw[close_paren + 1 :], code_no_str[close_paren + 1 :]),
                        )
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        i += 1
    return None


def _extract_inline_braced_body(
    code_raw: str,
    code_no_str: str,
) -> tuple[tuple[str, str], tuple[str, str]] | None:
    """If a statement is a single-line braced function, JS test call, or non-assertion callback, return ((body), (tail))."""
    m_def = DEF_LINE_RE.match(code_no_str)
    if m_def and m_def.group("kw") in ("function", "fn", "func"):
        brace_idx = _find_func_body_open_brace(code_no_str, m_def.end(), kw=m_def.group("kw"))
        if brace_idx is None:
            return None
        close_idx = _find_matching_delim(code_no_str, brace_idx, "{", "}")
        if close_idx is None:
            return None
        return (
            (code_raw[brace_idx + 1 : close_idx], code_no_str[brace_idx + 1 : close_idx]),
            (code_raw[close_idx + 1 :], code_no_str[close_idx + 1 :]),
        )

    m_js = JS_TEST_CALL_RE.match(code_no_str)
    if m_js:
        open_paren = m_js.end() - 1
        close_paren = _find_matching_delim(code_no_str, open_paren, "(", ")")
        while close_paren is not None:
            nxt = close_paren + 1
            while nxt < len(code_no_str) and code_no_str[nxt].isspace():
                nxt += 1
            if nxt < len(code_no_str) and code_no_str[nxt] == "(":
                next_close = _find_matching_delim(code_no_str, nxt, "(", ")")
                if next_close is not None:
                    open_paren, close_paren = nxt, next_close
                    continue
            break
        if close_paren is None:
            return None
        return _extract_callback_body_in_parens(code_raw, code_no_str, open_paren, close_paren)

    # Single-line non-assertion callback calls (e.g. `items.forEach((item) => { ... });`, `iter().for_each(|x| { ... });`).
    pos = 0
    n = len(code_no_str)
    while pos < n:
        open_paren = code_no_str.find("(", pos)
        if open_paren == -1:
            break
        if ASSERTION_LINE_RE.search(code_no_str[: open_paren + 1]) is not None:
            return None
        close_paren = _find_matching_delim(code_no_str, open_paren, "(", ")")
        if close_paren is None:
            return None
        extracted = _extract_callback_body_in_parens(code_raw, code_no_str, open_paren, close_paren)
        if extracted is not None:
            return extracted
        pos = close_paren + 1
    return None


def _expand_statement_parts(code_raw: str, code_no_str: str) -> list[tuple[str, str]]:
    """Split on top-level `;` and recursively unwrap inline braced test/function bodies."""
    out: list[tuple[str, str]] = []
    for r_seg, s_seg in _split_top_level_semicolons(code_raw, code_no_str):
        unwrapped = _extract_inline_braced_body(r_seg, s_seg)
        if unwrapped is None:
            out.append((r_seg, s_seg))
            continue
        (body_raw, body_no_str), (tail_raw, tail_no_str) = unwrapped
        if body_no_str.strip():
            out.extend(_expand_statement_parts(body_raw, body_no_str))
        if tail_no_str.strip():
            out.extend(_expand_statement_parts(tail_raw, tail_no_str))
    return out


def _match_scope_boundary(code_no_str: str, lang: str) -> bool:
    """Return True if `code_no_str` starts a function/test scope boundary for `lang`."""
    if not SCOPE_BOUNDARY_RE.match(code_no_str):
        return False
    if DEF_LINE_RE.match(code_no_str):
        return True
    return lang in ("js", "other")


def _extract_scope_key(code_raw: str, code_no_str: str) -> tuple[str, str] | None:
    """Return a normalized `(kind, name)` key for a scope boundary line, or None."""
    m_def = DEF_LINE_RE.match(code_no_str)
    if m_def:
        kw = m_def.group("kw")
        rest = code_no_str[m_def.end() :]
        if kw == "func":
            rest = re.sub(r"^\s*\([^)]*\)", "", rest)
        m_name = re.match(r"^\s*([A-Za-z_$][\w$]*)", rest)
        if m_name:
            return (kw, m_name.group(1))
        return (kw, re.sub(r"\s+", " ", code_no_str.strip()))

    m_js = JS_TEST_CALL_RE.match(code_no_str)
    if m_js:
        call = re.sub(r"\s+", "", m_js.group("call") or m_js.group("bdd_call") or "test")
        open_paren = m_js.end() - 1
        close_paren = _find_matching_delim(code_no_str, open_paren, "(", ")")
        arg_pos = open_paren + 1
        if close_paren is not None:
            nxt = close_paren + 1
            while nxt < len(code_no_str) and code_no_str[nxt].isspace():
                nxt += 1
            if nxt < len(code_no_str) and code_no_str[nxt] == "(":
                arg_pos = nxt + 1
        tail = code_raw[arg_pos:].lstrip()
        if tail and tail[0] in ('"', "'", "`"):
            end_q = _find_closed_single_quote_end(tail, 0, tail[0])
            if end_q is not None:
                return (call, tail[1 : end_q - 1])
        m_obj_name = re.match(r"""\{\s*name\s*:\s*(['"`])((?:\\.|(?!\1).)*)\1""", tail)
        if m_obj_name:
            return (call, m_obj_name.group(2))
        m_fn_name = re.match(r"(?:async\s+)?function\s+([A-Za-z_$][\w$]*)", tail)
        if m_fn_name:
            return (call, m_fn_name.group(1))
        m_ident = re.match(r"([A-Za-z_$][\w$.]*)", tail)
        if m_ident:
            return (call, m_ident.group(1))
        return (call, re.sub(r"\s+", " ", tail))

    return None


def _is_block_open_header(first_no_str: str, cur_stripped: str, lang: str) -> bool:
    """Return True if an unclosed `(`/`[` header ends with `{` opening a body block."""
    if not cur_stripped.endswith("{"):
        return False
    if _match_scope_boundary(first_no_str, lang):
        return True
    if lang in ("python", "shell"):
        return False
    if ASSERTION_LINE_RE.search(first_no_str) is not None:
        return False
    return _BLOCK_CLOSURE_OPEN_RE.search(cur_stripped) is not None


def _build_logical_statements(lines: list[LexedLine], lang: str) -> list[LogicalStmt]:
    """Reconstruct logical statements by joining unclosed `(...)` / `[...]` and trailing backslash lines."""
    stmts: list[LogicalStmt] = []
    buf: list[LexedLine] = []
    depth = 0

    def flush() -> None:
        if not buf:
            return
        raw_pieces: list[str] = []
        no_str_pieces: list[str] = []
        first_lineno = buf[0].lineno
        report_lineno = first_lineno
        has_change = False
        has_added_line = False
        exempt_id: int | None = None
        change_blocks: set[int] = set()
        seg_id = buf[0].seg_id
        first_hunk_idx = buf[0].hunk_idx
        last_hunk_idx = buf[-1].hunk_idx

        for entry in buf:
            if entry.kind == "+":
                has_added_line = True
            if entry.kind != " " or entry.is_migrated:
                if not has_change:
                    report_lineno = entry.lineno
                has_change = True
                if entry.edit_block_id >= 0:
                    change_blocks.add(entry.edit_block_id)
            if entry.exempt_source_id is not None and exempt_id is None:
                exempt_id = entry.exempt_source_id
            r_txt = entry.code_raw
            s_txt = entry.code_no_str
            if lang in ("python", "shell") and s_txt.rstrip().endswith(_BS):
                bs_end = len(s_txt.rstrip()) - 1
                r_txt = r_txt[:bs_end]
                s_txt = s_txt[:bs_end]
            if s_txt.strip():
                ltrim = len(r_txt) - len(r_txt.lstrip())
                rtrim = len(r_txt.rstrip())
                if ltrim < rtrim:
                    raw_pieces.append(r_txt[ltrim:rtrim])
                    no_str_pieces.append(s_txt[ltrim:rtrim])

        if no_str_pieces:
            joined_raw = " ".join(raw_pieces)
            joined_no_str = " ".join(no_str_pieces)
            sub_stmts = _expand_statement_parts(joined_raw, joined_no_str)
            for sub_raw, sub_no_str in sub_stmts:
                stmts.append(
                    LogicalStmt(
                        code_raw=sub_raw,
                        code_no_str=sub_no_str,
                        first_lineno=first_lineno,
                        report_lineno=report_lineno,
                        has_change=has_change,
                        exempt_source_id=exempt_id,
                        change_blocks=frozenset(change_blocks),
                        seg_id=seg_id,
                        first_hunk_idx=first_hunk_idx,
                        last_hunk_idx=last_hunk_idx,
                        has_added_line=has_added_line,
                    )
                )
        buf.clear()

    for entry in lines:
        stripped = entry.code_no_str.strip()
        if not stripped:
            if depth > 0:
                buf.append(entry)
            continue

        if buf and entry.seg_id != buf[0].seg_id:
            flush()
            depth = 0

        buf.append(entry)
        for ch in entry.code_no_str:
            if ch in "([":
                depth += 1
            elif ch in ")]":
                depth = max(0, depth - 1)

        if depth > 0 and _is_block_open_header(buf[0].code_no_str, stripped, lang):
            flush()
            depth = 0
            continue

        cont = lang in ("python", "shell") and entry.code_no_str.rstrip().endswith(_BS)
        if depth == 0 and not cont:
            flush()

    flush()
    return stmts


def _is_single_line_complete_scope(code_no_str: str) -> bool:
    """Return True if a scope boundary line opens and closes its entire body on one line."""
    m_def = DEF_LINE_RE.match(code_no_str)
    if m_def:
        if m_def.group("kw") in ("def", "class"):
            return bool(_strip_def_header(code_no_str).strip())
        return _extract_inline_braced_body(code_no_str, code_no_str) is not None
    m_js = JS_TEST_CALL_RE.match(code_no_str)
    if m_js:
        open_paren = m_js.end() - 1
        return _find_matching_delim(code_no_str, open_paren, "(", ")") is not None
    return False


_ROOT_SCOPE_KEY: tuple[str, str, int] = ("__root__", "", 0)


def _scope_kind_family(kind: str) -> str:
    if kind in ("def", "class", "function", "fn", "func"):
        return kind
    if kind in ("test", "it", "describe", "suite", "context", "specify", "Deno.test"):
        return "js_test"
    return kind


@dataclasses.dataclass
class _SideLexRow:
    hunk_idx: int
    kind: str
    lineno: int
    code_raw: str
    code_no_str: str
    comment: str
    exempt_source_id: int | None
    raw_blk: int
    scope_key: tuple[str, str, int]


@dataclasses.dataclass
class _SideLexResult:
    rows: list[_SideLexRow]
    by_idx: dict[int, _SideLexRow]
    scope_open_info: dict[tuple[str, str, int], tuple[str, int, int]]
    scope_order: list[tuple[str, str, int]]
    exemption_raw_scopes: dict[int, tuple[tuple[str, str, int], int]]
    consumed_exemptions: set[int]
    inline_findings: list[Finding]
    block_entry_raw_scope: dict[int, tuple[str, str, int]]
    block_entry_has_added_code: dict[int, bool]


@dataclasses.dataclass
class _ScopeFrame:
    level: int
    key: tuple[str, str, int]
    entered_brace: bool = False


def _lex_hunk_side(
    hunk: Hunk,
    side: str,
    lang: str,
    init_state: LexState,
    line_edit_block: list[int],
    path: str,
) -> _SideLexResult:
    """Independently lex one side ('old' or 'new') of a hunk with an explicit scope stack."""
    rows: list[_SideLexRow] = []
    by_idx: dict[int, _SideLexRow] = {}
    scope_occ: Counter[tuple[str, str]] = Counter()
    scope_open_info: dict[tuple[str, str, int], tuple[str, int, int]] = {}
    scope_order: list[tuple[str, str, int]] = []
    exemption_raw_scopes: dict[int, tuple[tuple[str, str, int], int]] = {}
    consumed_exemptions: set[int] = set()
    inline_findings: list[Finding] = []
    block_entry_raw_scope: dict[int, tuple[str, str, int]] = {}
    block_entry_has_added_code: dict[int, bool] = {}

    state = init_state
    pending_exemption_id: int | None = None

    # Python uses indentation level (and paren_depth == 0); braced langs use brace_depth.
    stack = [_ScopeFrame(-10**9, _ROOT_SCOPE_KEY)]
    paren_depth = 0
    brace_depth = 0
    seen_blocks: set[int] = set()

    for idx, dline in enumerate(hunk.lines):
        if side == "old" and dline.kind == "+":
            continue
        if side == "new" and dline.kind == "-":
            continue

        raw_blk = line_edit_block[idx]
        if side == "new" and raw_blk >= 0 and raw_blk not in seen_blocks:
            seen_blocks.add(raw_blk)
            block_entry_raw_scope[raw_blk] = stack[-1].key
            block_entry_has_added_code[raw_blk] = False

        code_raw, code_no_str, comment, state = split_code_and_comment(dline.text, lang, state)
        stripped = code_no_str.strip()

        # Python indentation-based scope pop on dedent (outside unclosed parens/brackets/braces).
        if lang == "python" and paren_depth == 0:
            should_pop = bool(stripped) or (
                bool(comment.strip())
                and (has_exemption(comment) or detect_lint_suppression(code_no_str, comment, lang) is not None)
            )
            if should_pop:
                expanded = dline.text.expandtabs(4)
                ind = len(expanded) - len(expanded.lstrip(" "))
                while len(stack) > 1 and stack[-1].level >= ind:
                    stack.pop()
                # If an exemption comment popped back into an outer scope at the start of an edit block,
                # record that outer scope as the block's entry scope.
                if (
                    side == "new"
                    and raw_blk >= 0
                    and dline.kind == "+"
                    and not block_entry_has_added_code.get(raw_blk, False)
                    and not stripped
                    and has_exemption(comment)
                ):
                    block_entry_raw_scope[raw_blk] = stack[-1].key

        is_boundary = _match_scope_boundary(code_no_str, lang)
        single_line = is_boundary and _is_single_line_complete_scope(code_no_str)
        if is_boundary:
            base_key = _extract_scope_key(code_raw, code_no_str) or ("__anon__", str(idx))
            occ = scope_occ[base_key]
            scope_occ[base_key] += 1
            full_key: tuple[str, str, int] = (base_key[0], base_key[1], occ)
            line_scope = full_key
            scope_open_info[full_key] = (dline.kind, raw_blk, idx)
            scope_order.append(full_key)
            if not single_line:
                if lang == "python":
                    expanded = dline.text.expandtabs(4)
                    ind = len(expanded) - len(expanded.lstrip(" "))
                    stack.append(_ScopeFrame(ind, full_key))
                else:
                    stack.append(_ScopeFrame(brace_depth, full_key))
        else:
            line_scope = stack[-1].key

        if lang == "python":
            for ch in code_no_str:
                if ch in "([{":
                    paren_depth += 1
                elif ch in ")]}":
                    paren_depth = max(0, paren_depth - 1)
        else:
            opens = code_no_str.count("{")
            closes = code_no_str.count("}")
            brace_depth += opens - closes
            for frame in stack[1:]:
                if brace_depth > frame.level or opens > 0:
                    frame.entered_brace = True
            while len(stack) > 1 and stack[-1].entered_brace and brace_depth <= stack[-1].level:
                stack.pop()

        lineno = (
            (dline.old_lineno or hunk.old_start)
            if side == "old"
            else (dline.new_lineno or hunk.new_start)
        )

        exempt_source_id: int | None = None
        if side == "new":
            if dline.kind == " ":
                if stripped:
                    exempt_source_id = pending_exemption_id
                    pending_exemption_id = None
                elif not dline.text.strip():
                    pending_exemption_id = None
            else:
                if not is_boundary and line_scope == block_entry_raw_scope.get(raw_blk) and stripped:
                    block_entry_has_added_code[raw_blk] = True

                line_exempt = has_exemption(comment)
                if line_exempt:
                    exemption_raw_scopes[idx] = (line_scope, raw_blk)

                exempt_source_id = idx if line_exempt else pending_exemption_id
                exempt_here = exempt_source_id is not None

                consumed_here = False
                skip_hit = detect_skip_marker(code_no_str, lang)
                if skip_hit:
                    if (
                        exempt_here
                        and exempt_source_id is not None
                        and exempt_source_id not in consumed_exemptions
                    ):
                        consumed_exemptions.add(exempt_source_id)
                        consumed_here = True
                    else:
                        inline_findings.append(
                            Finding(
                                path,
                                lineno,
                                "added-skip-marker",
                                f"added skip/xfail/ignore marker {skip_hit!r}",
                            )
                        )

                supp_hit = detect_lint_suppression(code_no_str, comment, lang)
                if supp_hit:
                    if (
                        exempt_here
                        and exempt_source_id is not None
                        and exempt_source_id not in consumed_exemptions
                    ):
                        consumed_exemptions.add(exempt_source_id)
                        consumed_here = True
                    else:
                        inline_findings.append(
                            Finding(
                                path,
                                lineno,
                                "added-lint-suppression",
                                f"added lint/type suppression {supp_hit!r} in test file",
                            )
                        )

                if consumed_here:
                    pending_exemption_id = None
                elif line_exempt and not stripped:
                    pending_exemption_id = idx
                elif stripped or not dline.text.strip():
                    pending_exemption_id = None

        row = _SideLexRow(
            hunk_idx=idx,
            kind=dline.kind,
            lineno=lineno,
            code_raw=code_raw,
            code_no_str=code_no_str,
            comment=comment,
            exempt_source_id=exempt_source_id,
            raw_blk=raw_blk,
            scope_key=line_scope,
        )
        rows.append(row)
        by_idx[idx] = row

    return _SideLexResult(
        rows=rows,
        by_idx=by_idx,
        scope_open_info=scope_open_info,
        scope_order=scope_order,
        exemption_raw_scopes=exemption_raw_scopes,
        consumed_exemptions=consumed_exemptions,
        inline_findings=inline_findings,
        block_entry_raw_scope=block_entry_raw_scope,
        block_entry_has_added_code=block_entry_has_added_code,
    )


class _GitBlobReader:
    """Lazy cached reader for base/head file blobs in `--base` mode to compute exact pre-hunk LexState."""

    def __init__(self, repo: Path, merge_base: str) -> None:
        self._repo = repo
        self._merge_base = merge_base
        self._env = git_env()
        self._lines_cache: dict[tuple[str, str], list[str]] = {}
        self._lex_cursor: dict[tuple[str, str, str], tuple[int, LexState]] = {}

    def _load_lines(self, side: str, rel_path: str) -> list[str]:
        key = (side, rel_path)
        if key in self._lines_cache:
            return self._lines_cache[key]
        rev = self._merge_base if side == "old" else "HEAD"
        try:
            proc = subprocess.run(
                ["git", "-C", str(self._repo), "show", f"{rev}:{rel_path}"],
                capture_output=True,
                env=self._env,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"cannot read {side} blob for {rel_path!r}: {exc}") from exc
        if proc.returncode != 0 or b"\x00" in proc.stdout:
            raise RuntimeError(f"cannot inspect {side} blob for {rel_path!r}")
        text = proc.stdout.decode("utf-8")
        lines = re.split(r"\r?\n", text)
        self._lines_cache[key] = lines
        return lines

    def state_before_line(
        self,
        side: str,
        rel_path: str | None,
        start_lineno: int,
        lang: str,
    ) -> LexState:
        if not rel_path or start_lineno <= 1:
            return LexState()
        lines = self._load_lines(side, rel_path)
        target = min(start_lineno - 1, len(lines))
        ckey = (side, rel_path, lang)
        cur_idx, st = self._lex_cursor.get(ckey, (0, LexState()))
        if target < cur_idx:
            cur_idx, st = 0, LexState()
        while cur_idx < target:
            _, _, _, st = split_code_and_comment(lines[cur_idx], lang, st)
            cur_idx += 1
        self._lex_cursor[ckey] = (cur_idx, st)
        return st


def _is_relevant_file_diff(file_diff: FileDiff) -> bool:
    if file_diff.is_deleted or not (is_test_file(file_diff.new_path) or is_test_file(file_diff.old_path)):
        return False
    if file_diff.is_binary or any(
        "\x00" in line.text or re.search(r"[\udc80-\udcff]", line.text)
        for hunk in file_diff.hunks for line in hunk.lines
    ):
        raise PatchParseError(f"uninspectable binary test diff: {file_diff.display_path!r}")
    return bool(file_diff.hunks)


def lint_file_diff(
    file_diff: FileDiff,
    file_reader: _GitBlobReader | None = None,
) -> list[Finding]:
    if not _is_relevant_file_diff(file_diff):
        return []
    path = file_diff.display_path
    lang = lang_for(file_diff.new_path) if file_diff.new_path else "other"
    if lang == "other" and file_diff.old_path:
        lang = lang_for(file_diff.old_path)

    findings: list[Finding] = []

    for hunk in file_diff.hunks:
        # Resolve exact pre-hunk LexState from git blobs in `--base` mode when available,
        # falling back cleanly to two-state visible-code scoring in `--diff-file` mode.
        old_init_state: LexState | None = None
        new_init_state: LexState | None = None
        if file_reader is not None and lang in ("python", "js", "rust", "go"):
            if not file_diff.is_new and file_diff.old_path:
                old_init_state = file_reader.state_before_line("old", file_diff.old_path, hunk.old_start, lang)
            if not file_diff.is_deleted and file_diff.new_path:
                new_init_state = file_reader.state_before_line("new", file_diff.new_path, hunk.new_start, lang)
        if old_init_state is None or new_init_state is None:
            inferred = _infer_initial_lex_state(hunk, lang)
            if old_init_state is None:
                old_init_state = inferred
            if new_init_state is None:
                new_init_state = inferred

        # Step 1: Assign contiguous edit_block_id for `-`/`+` runs and track last edit block before each line.
        line_edit_block: list[int] = []
        last_edit_block_before: list[int] = []
        block_hunk_spans: dict[int, list[int]] = {}
        edit_block_id = -1
        in_edit_block = False
        last_blk = -1
        for idx, dline in enumerate(hunk.lines):
            if dline.kind == " ":
                in_edit_block = False
                line_edit_block.append(-1)
                last_edit_block_before.append(last_blk)
            else:
                if not in_edit_block:
                    edit_block_id += 1
                    in_edit_block = True
                    block_hunk_spans[edit_block_id] = [idx, idx]
                else:
                    block_hunk_spans[edit_block_id][1] = idx
                last_blk = edit_block_id
                line_edit_block.append(edit_block_id)
                last_edit_block_before.append(edit_block_id)

        # Step 2: Independently lex the old side and new side with full scope stacks.
        old_side = _lex_hunk_side(hunk, "old", lang, old_init_state, line_edit_block, path)
        new_side = _lex_hunk_side(hunk, "new", lang, new_init_state, line_edit_block, path)
        findings.extend(new_side.inline_findings)

        # Step 3: Pair old and new scopes into canonical seg_ids.
        #   3a) Identical (kind, name, occ) keys pair directly.
        #   3b) Pure rename: if an edit block has exactly 1 unpaired old-only named scope and
        #       1 unpaired new-only named scope of the same kind family, pair them.
        old_seg_map: dict[tuple[str, str, int], int] = {_ROOT_SCOPE_KEY: 0}
        new_seg_map: dict[tuple[str, str, int], int] = {_ROOT_SCOPE_KEY: 0}
        next_seg = 1

        old_key_set = set(old_side.scope_open_info)
        new_key_set = set(new_side.scope_open_info)
        for key in old_side.scope_order:
            if key in new_key_set and key not in old_seg_map:
                old_seg_map[key] = next_seg
                new_seg_map[key] = next_seg
                next_seg += 1

        unpaired_old = [k for k in old_side.scope_order if k not in old_seg_map and k[0] != "__anon__"]
        unpaired_new = [k for k in new_side.scope_order if k not in new_seg_map and k[0] != "__anon__"]
        if len(unpaired_old) == 1 and len(unpaired_new) == 1:
            ok, nk = unpaired_old[0], unpaired_new[0]
            o_kind, o_blk, _ = old_side.scope_open_info[ok]
            n_kind, n_blk, _ = new_side.scope_open_info[nk]
            if (
                o_kind == "-"
                and n_kind == "+"
                and o_blk >= 0
                and o_blk == n_blk
                and _scope_kind_family(ok[0]) == _scope_kind_family(nk[0])
            ):
                old_seg_map[ok] = next_seg
                new_seg_map[nk] = next_seg
                next_seg += 1

        for key in old_side.scope_order:
            if key not in old_seg_map:
                old_seg_map[key] = next_seg
                next_seg += 1
        for key in new_side.scope_order:
            if key not in new_seg_map:
                new_seg_map[key] = next_seg
                next_seg += 1

        # Track per-canonical-seg open blocks on old/new sides to handle relocated scopes and
        # deleted-function standalone exemption borrowing.
        old_seg_open_info: dict[int, tuple[str, int]] = {}
        new_seg_open_info: dict[int, tuple[str, int]] = {}
        block_opened_old_segs: dict[int, list[int]] = {}
        hunk_new_segs: set[int] = set(new_seg_map.values())
        for ok, (okind, oblk, _) in old_side.scope_open_info.items():
            seg = old_seg_map[ok]
            old_seg_open_info.setdefault(seg, (okind, oblk))
            if okind == "-" and oblk >= 0:
                lst = block_opened_old_segs.setdefault(oblk, [])
                if seg not in lst:
                    lst.append(seg)
        for nk, (nkind, nblk, _) in new_side.scope_open_info.items():
            seg = new_seg_map[nk]
            new_seg_open_info.setdefault(seg, (nkind, nblk))

        # Step 4: Construct canonical LexedLine lists for old and new sides, detecting migrated
        # context lines (where old_seg != new_seg) and disabled context assertions.
        old_lexed: list[LexedLine] = []
        new_lexed: list[LexedLine] = []
        disabled_ctx_in_seg_block: Counter[tuple[int, int]] = Counter()
        disabled_ctx_lineno: dict[tuple[int, int], int] = {}

        for row in old_side.rows:
            o_seg = old_seg_map[row.scope_key]
            eff_blk = row.raw_blk
            migrated = False
            if row.kind == " ":
                n_row = new_side.by_idx.get(row.hunk_idx)
                n_seg = new_seg_map[n_row.scope_key] if n_row is not None else o_seg
                if n_row is not None and is_assertion_line(row.code_no_str) and not is_assertion_line(n_row.code_no_str):
                    lblk = last_edit_block_before[row.hunk_idx]
                    if lblk >= 0:
                        key = (o_seg, lblk)
                        disabled_ctx_in_seg_block[key] += _count_assertion_clauses(row.code_no_str, lang)
                        disabled_ctx_lineno.setdefault(key, n_row.lineno)
                if o_seg != n_seg:
                    migrated = True
                    o_open = old_seg_open_info.get(o_seg)
                    if o_open is not None and o_open[1] >= 0:
                        eff_blk = o_open[1]
                    else:
                        eff_blk = max(0, last_edit_block_before[row.hunk_idx])
            old_lexed.append(
                LexedLine(
                    row.kind,
                    row.lineno,
                    row.code_raw,
                    row.code_no_str,
                    row.comment,
                    None,
                    eff_blk,
                    o_seg,
                    row.hunk_idx,
                    is_migrated=migrated,
                )
            )

        for row in new_side.rows:
            n_seg = new_seg_map[row.scope_key]
            eff_blk = row.raw_blk
            migrated = False
            if row.kind == " ":
                o_row = old_side.by_idx.get(row.hunk_idx)
                o_seg = old_seg_map[o_row.scope_key] if o_row is not None else n_seg
                if o_seg != n_seg:
                    migrated = True
                    n_open = new_seg_open_info.get(n_seg)
                    if n_open is not None and n_open[1] >= 0:
                        eff_blk = n_open[1]
                    else:
                        eff_blk = max(0, last_edit_block_before[row.hunk_idx])
            new_lexed.append(
                LexedLine(
                    row.kind,
                    row.lineno,
                    row.code_raw,
                    row.code_no_str,
                    row.comment,
                    row.exempt_source_id,
                    eff_blk,
                    n_seg,
                    row.hunk_idx,
                    is_migrated=migrated,
                )
            )

        exemption_seg_blocks: dict[int, tuple[int, int]] = {
            eid: (new_seg_map[rscope], eblk)
            for eid, (rscope, eblk) in new_side.exemption_raw_scopes.items()
        }
        consumed_exemptions = set(new_side.consumed_exemptions)

        old_stmts = _build_logical_statements(old_lexed, lang)
        new_stmts = _build_logical_statements(new_lexed, lang)

        def _stmt_effective_blocks(st: LogicalStmt) -> set[int]:
            blks = set(st.change_blocks)
            if st.first_hunk_idx < st.last_hunk_idx:
                for blk, (b_min, b_max) in block_hunk_spans.items():
                    if st.first_hunk_idx <= b_max and b_min <= st.last_hunk_idx:
                        blks.add(blk)
            return blks

        # Unify edit blocks within a segment when:
        #   (a) a single multiline statement spans multiple edit blocks, OR
        #   (b) a whole scope was relocated (deleted on `-` in one block and re-opened on `+` in another).
        blk_parent: dict[tuple[int, int], int] = {}

        def _find_blk(seg: int, blk: int) -> int:
            key = (seg, blk)
            root = blk_parent.get(key, blk)
            if root != blk:
                root = _find_blk(seg, root)
                blk_parent[key] = root
            return root

        def _union_blks(seg: int, blks: set[int]) -> int:
            ordered = sorted(blks)
            base = _find_blk(seg, ordered[0])
            for other in ordered[1:]:
                ro = _find_blk(seg, other)
                if ro != base:
                    lo, hi = (base, ro) if base < ro else (ro, base)
                    blk_parent[(seg, hi)] = lo
                    base = lo
            return base

        old_stmt_blocks: list[set[int]] = [_stmt_effective_blocks(st) for st in old_stmts]
        new_stmt_blocks: list[set[int]] = [_stmt_effective_blocks(st) for st in new_stmts]
        for st, blks in zip(old_stmts, old_stmt_blocks):
            if len(blks) > 1:
                _union_blks(st.seg_id, blks)
        for st, blks in zip(new_stmts, new_stmt_blocks):
            if len(blks) > 1:
                _union_blks(st.seg_id, blks)

        for seg, (okind, oblk) in old_seg_open_info.items():
            n_open = new_seg_open_info.get(seg)
            if n_open is None:
                continue
            nkind, nblk = n_open
            if okind == "-" and nkind == "+" and oblk >= 0 and nblk >= 0 and oblk != nblk:
                seg_blks: set[int] = {oblk, nblk}
                for st, blks in zip(old_stmts, old_stmt_blocks):
                    if st.seg_id == seg and blks:
                        seg_blks.update(blks)
                for st, blks in zip(new_stmts, new_stmt_blocks):
                    if st.seg_id == seg and blks:
                        seg_blks.update(blks)
                _union_blks(seg, seg_blks)

        old_bounds_by_group: dict[tuple[int, int], list[NumericBound]] = {}
        new_bounds_by_group: dict[tuple[int, int], list[NumericBound]] = {}
        new_eqs_by_seg: dict[int, list[NumericEquality]] = {}
        removed_in_group: Counter[tuple[int, int]] = Counter()
        added_in_group: Counter[tuple[int, int]] = Counter()
        removed_stmts_in_group: dict[tuple[int, int], Counter[str]] = {}
        added_stmts_in_group: dict[tuple[int, int], Counter[str]] = {}
        disabled_in_group: Counter[tuple[int, int]] = Counter()
        group_report_lineno: dict[tuple[int, int], int] = {}

        for (seg, blk), count in disabled_ctx_in_seg_block.items():
            grp = (seg, _find_blk(seg, blk))
            disabled_in_group[grp] += count
            group_report_lineno.setdefault(grp, disabled_ctx_lineno[(seg, blk)])

        for st, blks in zip(old_stmts, old_stmt_blocks):
            if is_assertion_line(st.code_no_str) and blks:
                grp = (st.seg_id, _find_blk(st.seg_id, min(blks)))
                clauses = _count_assertion_clauses(st.code_no_str, lang)
                removed_in_group[grp] += clauses
                norm_stmt = _canonicalize_stmt(st.code_raw, lang)
                removed_stmts_in_group.setdefault(grp, Counter())[norm_stmt] += clauses
                group_report_lineno.setdefault(grp, st.report_lineno)
                bounds = extract_numeric_bounds(st.code_no_str, st.report_lineno, code_raw=st.code_raw, lang=lang)
                if bounds:
                    old_bounds_by_group.setdefault(grp, []).extend(bounds)

        for st, blks in zip(new_stmts, new_stmt_blocks):
            if st.has_added_line:
                vac_hit = detect_vacuous_assertion(st.code_raw, st.code_no_str, lang)
                if vac_hit:
                    if (
                        st.exempt
                        and st.exempt_source_id is not None
                        and st.exempt_source_id not in consumed_exemptions
                    ):
                        consumed_exemptions.add(st.exempt_source_id)
                    else:
                        findings.append(
                            Finding(
                                path,
                                st.report_lineno,
                                "vacuous-assertion",
                                f"added vacuous assertion ({vac_hit})",
                            )
                        )
            if is_assertion_line(st.code_no_str) and blks:
                grp = (st.seg_id, _find_blk(st.seg_id, min(blks)))
                clauses = _count_assertion_clauses(st.code_no_str, lang)
                added_in_group[grp] += clauses
                norm_stmt = _canonicalize_stmt(st.code_raw, lang)
                added_stmts_in_group.setdefault(grp, Counter())[norm_stmt] += clauses
                group_report_lineno.setdefault(grp, st.report_lineno)
                bounds = extract_numeric_bounds(
                    st.code_no_str,
                    st.report_lineno,
                    st.exempt_source_id,
                    code_raw=st.code_raw,
                    lang=lang,
                )
                if bounds:
                    new_bounds_by_group.setdefault(grp, []).extend(bounds)
                eqs = extract_numeric_equalities(st.code_no_str, st.report_lineno, code_raw=st.code_raw, lang=lang)
                if eqs:
                    new_eqs_by_seg.setdefault(st.seg_id, []).extend(eqs)

        if not file_diff.is_new:
            def _record_weakened_bound(old_b: NumericBound, new_b: NumericBound) -> None:
                if (
                    new_b.exempt
                    and new_b.exempt_source_id is not None
                    and new_b.exempt_source_id not in consumed_exemptions
                ):
                    consumed_exemptions.add(new_b.exempt_source_id)
                    return
                kind_label = "lowered assertion floor" if old_b.direction == "floor" else "raised assertion ceiling"
                findings.append(
                    Finding(
                        path,
                        new_b.lineno,
                        "weakened-numeric-bound",
                        f"{kind_label}: {old_b.subject} {old_b.raw_op} {old_b.raw_val} -> "
                        f"{new_b.subject} {new_b.raw_op} {new_b.raw_val}",
                    )
                )

            unmatched_rem_by_seg: dict[int, list[tuple[NumericBound, tuple[int, int]]]] = {}
            unmatched_add_by_seg: dict[int, list[NumericBound]] = {}

            # Phase 1: exact cancellation & pairing per (seg_id, edit_block_id) so an exempted
            # edit block never cancels against an unexempted edit block.
            for grp in sorted(set(old_bounds_by_group) | set(new_bounds_by_group)):
                weakened, u_rem, u_add = _pair_bounds_step(
                    old_bounds_by_group.get(grp, []),
                    new_bounds_by_group.get(grp, []),
                    allow_subject_mismatch=True,
                    added_equalities=new_eqs_by_seg.get(grp[0], []),
                )
                for old_b, new_b in weakened:
                    _record_weakened_bound(old_b, new_b)
                if u_rem:
                    unmatched_rem_by_seg.setdefault(grp[0], []).extend((rb, grp) for rb in u_rem)
                # Only exclude an added bound from Phase-2 pairing if it holds a STRICTLY UNCONSUMED
                # exemption; an exemption already spent on `# noqa`, skip, vacuous, or another bound is GONE.
                unexempt_add = [
                    b
                    for b in u_add
                    if b.exempt_source_id is None or b.exempt_source_id in consumed_exemptions
                ]
                if unexempt_add:
                    unmatched_add_by_seg.setdefault(grp[0], []).extend(unexempt_add)

            # Strictly unconsumed exemptions per group after Phase 1: each unconsumed exemption in
            # `old_grp` can shield at most ONE removed bound (never an already-consumed exemption).
            unconsumed_eids_by_group: dict[tuple[int, int], list[int]] = {}
            for eid in sorted(exemption_seg_blocks):
                if eid not in consumed_exemptions:
                    eseg, eblk = exemption_seg_blocks[eid]
                    unconsumed_eids_by_group.setdefault((eseg, _find_blk(eseg, eblk)), []).append(eid)
            drop_bound_shield_budget: Counter[tuple[int, int]] = Counter(
                {grp: len(eids) for grp, eids in unconsumed_eids_by_group.items()}
            )

            # Phase 2: pair remaining unmatched bounds within the SAME function scope `seg_id`,
            # requiring IDENTICAL normalized subject (`allow_subject_mismatch=False`).
            for seg in sorted(set(unmatched_rem_by_seg) & set(unmatched_add_by_seg)):
                rem_tagged = unmatched_rem_by_seg[seg]
                rem_bounds = [rb for rb, _ in rem_tagged]
                rem_grp_by_id = {id(rb): rgrp for rb, rgrp in rem_tagged}
                p2_weakened = detect_weakened_bounds(
                    rem_bounds,
                    unmatched_add_by_seg[seg],
                    allow_subject_mismatch=False,
                    added_equalities=new_eqs_by_seg.get(seg, []),
                )
                for old_b, new_b in p2_weakened:
                    if (
                        new_b.exempt
                        and new_b.exempt_source_id is not None
                        and new_b.exempt_source_id not in consumed_exemptions
                    ):
                        consumed_exemptions.add(new_b.exempt_source_id)
                        continue
                    old_grp = rem_grp_by_id.get(id(old_b))
                    if old_grp is not None and drop_bound_shield_budget[old_grp] > 0:
                        drop_bound_shield_budget[old_grp] -= 1
                        # When old_grp did NOT drop assertion count, spend the exemption token here
                        # so it cannot be reused elsewhere. When old_grp dropped assertion count
                        # (e.g. `- assert count >= 100` / `+ # allow...` / `+ pass`), the same single
                        # exemption justifies that dropped bound's count-drop too.
                        if removed_in_group[old_grp] <= added_in_group[old_grp]:
                            eids = unconsumed_eids_by_group.get(old_grp, [])
                            while eids and eids[0] in consumed_exemptions:
                                eids.pop(0)
                            if eids:
                                consumed_exemptions.add(eids.pop(0))
                        continue
                    _record_weakened_bound(old_b, new_b)

            avail_exempt_in_group: Counter[tuple[int, int]] = Counter()
            for eid, (eseg, eblk) in exemption_seg_blocks.items():
                if eid not in consumed_exemptions:
                    avail_exempt_in_group[(eseg, _find_blk(eseg, eblk))] += 1

            # Within the SAME function scope `seg_id`, cancel identical removed/added assertion
            # statements between net-drop and net-surplus groups (preserving exact string contents).
            moved_cancelled_in_group: Counter[tuple[int, int]] = Counter()
            all_assert_segs = {grp[0] for grp in (set(removed_in_group) | set(added_in_group))}
            for seg in sorted(all_assert_segs):
                drop_caps: dict[tuple[int, int], int] = {}
                surplus_caps: dict[tuple[int, int], int] = {}
                rem_pools: dict[tuple[int, int], Counter[str]] = {}
                add_pools: dict[tuple[int, int], Counter[str]] = {}
                for grp in sorted(g for g in (set(removed_in_group) | set(added_in_group)) if g[0] == seg):
                    r_cnt = removed_in_group[grp]
                    a_cnt = added_in_group[grp]
                    d_cnt = disabled_in_group[grp]
                    r_pool = Counter(removed_stmts_in_group.get(grp, Counter()))
                    a_pool = Counter(added_stmts_in_group.get(grp, Counter()))
                    local_same = r_pool & a_pool
                    r_pool -= local_same
                    a_pool -= local_same
                    if r_cnt > a_cnt and r_pool:
                        drop_caps[grp] = r_cnt - a_cnt
                        rem_pools[grp] = r_pool
                    elif a_cnt > r_cnt + d_cnt and a_pool:
                        surplus_caps[grp] = a_cnt - (r_cnt + d_cnt)
                        add_pools[grp] = a_pool
                for dgrp in sorted(drop_caps):
                    for sgrp in sorted(surplus_caps):
                        if drop_caps[dgrp] <= 0:
                            break
                        if surplus_caps[sgrp] <= 0:
                            continue
                        shared_stmts = rem_pools[dgrp] & add_pools[sgrp]
                        for stmt_key in sorted(shared_stmts):
                            take = min(shared_stmts[stmt_key], drop_caps[dgrp], surplus_caps[sgrp])
                            if take > 0:
                                rem_pools[dgrp][stmt_key] -= take
                                add_pools[sgrp][stmt_key] -= take
                                drop_caps[dgrp] -= take
                                surplus_caps[sgrp] -= take
                                moved_cancelled_in_group[dgrp] += take

            # Map purely-deleted old-only scopes opened inside an edit block back to that block's
            # entry group ONLY when the entry scope itself has no added code in that block,
            # so a standalone exemption replacing an entire deleted test function covers it 1-to-1.
            sub_seg_entry_group: dict[tuple[int, int], tuple[int, int]] = {}
            for blk, opened in block_opened_old_segs.items():
                if new_side.block_entry_has_added_code.get(blk, False):
                    continue
                entry_raw = new_side.block_entry_raw_scope.get(blk, _ROOT_SCOPE_KEY)
                entry_seg = new_seg_map.get(entry_raw, 0)
                entry_grp = (entry_seg, _find_blk(entry_seg, blk))
                for s_seg in opened:
                    if s_seg not in hunk_new_segs:
                        sub_seg_entry_group[(s_seg, _find_blk(s_seg, blk))] = entry_grp

            # First satisfy each group's own drop from its own exemptions.
            uncovered_drops: list[tuple[tuple[int, int], int, int, int, int]] = []
            for grp in sorted(set(removed_in_group) | set(disabled_in_group)):
                grp_removed = removed_in_group[grp] + disabled_in_group[grp] - moved_cancelled_in_group[grp]
                grp_added = added_in_group[grp]
                if grp_removed > grp_added:
                    grp_drop = grp_removed - grp_added
                    own_covered = min(grp_drop, avail_exempt_in_group[grp])
                    avail_exempt_in_group[grp] -= own_covered
                    rem_drop = grp_drop - own_covered
                    if rem_drop > 0:
                        uncovered_drops.append((grp, rem_drop, grp_removed, grp_added, disabled_in_group[grp]))

            for grp, rem_drop, grp_removed, grp_added, grp_disabled in uncovered_drops:
                entry_grp = sub_seg_entry_group.get(grp)
                if entry_grp is not None and avail_exempt_in_group[entry_grp] > 0:
                    borrowed = min(rem_drop, avail_exempt_in_group[entry_grp])
                    avail_exempt_in_group[entry_grp] -= borrowed
                    rem_drop -= borrowed
                if rem_drop > 0:
                    if grp_disabled > 0:
                        detail = (
                            f"hunk disabled {grp_disabled} context assertion(s) "
                            f"(live assertions {grp_removed} -> {grp_added})"
                        )
                    else:
                        detail = (
                            f"hunk reduced live assertions from {grp_removed} "
                            f"to {grp_added}"
                        )
                    findings.append(
                        Finding(path, group_report_lineno.get(grp, hunk.new_start), "assertion-count-drop", detail)
                    )

    return findings


def lint_diff_text(
    diff_text: str,
    file_reader: _GitBlobReader | None = None,
) -> tuple[list[Finding], int]:
    file_diffs = parse_unified_diff(diff_text)
    checked = 0
    findings: list[Finding] = []
    for fd in file_diffs:
        if _is_relevant_file_diff(fd):
            checked += 1
            findings.extend(lint_file_diff(fd, file_reader=file_reader))
    return findings, checked


def git_env() -> dict[str, str]:
    """Keep hooks in the caller's repository from redirecting Git reads."""
    env = dict(os.environ)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE"):
        env.pop(key, None)
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def _resolve_merge_base(base_ref: str, repo: Path) -> str:
    env = git_env()
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), "merge-base", base_ref, "HEAD"],
            capture_output=True,
            env=env,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"cannot resolve merge base for {base_ref!r}: {exc}") from exc
    oid = proc.stdout.decode("ascii").strip()
    if proc.returncode != 0 or not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", oid):
        raise RuntimeError(f"cannot resolve merge base for {base_ref!r}")
    return oid


def read_git_diff(base_ref: str, repo: Path) -> str:
    env = git_env()
    try:
        proc = subprocess.run(
            [
                "git",
                "-c",
                "diff.noprefix=false",
                "-c",
                "diff.relative=false",
                "-C",
                str(repo),
                "diff",
                "--text",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
                "--unified=3",
                "--end-of-options", f"{base_ref}...HEAD", "--",
            ],
            capture_output=True,
            env=env,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"git diff failed: {exc}") from exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip() or f"exit {proc.returncode}"
        raise RuntimeError(f"git diff --unified=3 {base_ref}...HEAD failed: {err}")
    return proc.stdout.decode("utf-8", errors="surrogateescape")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Refuse diffs that silently weaken test assertions (BRO-4151)."
    )
    parser.add_argument(
        "--diff-file",
        help="Read unified diff from PATH (use '-' for stdin).",
    )
    parser.add_argument(
        "--base",
        help="Git base ref for `git diff --unified=3 <base>...HEAD` (default: origin/main).",
    )
    parser.add_argument(
        "--repo",
        default=".",
        help="Repository path for --base mode (default: current directory).",
    )
    args = parser.parse_args(argv)

    if args.base is not None and not args.base.strip():
        parser.error("empty base")
    if args.diff_file is not None and args.base is not None:
        print(
            "[lint-test-weakening] error: pass either --diff-file or --base, not both",
            file=sys.stderr,
        )
        return 2

    file_reader: _GitBlobReader | None = None
    try:
        if args.diff_file is not None:
            if args.diff_file == "-":
                diff_text = sys.stdin.buffer.read().decode("utf-8", errors="surrogateescape")
            else:
                diff_text = Path(args.diff_file).read_bytes().decode("utf-8", errors="surrogateescape")
        else:
            base_ref = args.base or "origin/main"
            repo_path = Path(args.repo)
            diff_text = read_git_diff(base_ref, repo_path)
            merge_base = _resolve_merge_base(base_ref, repo_path)
            file_reader = _GitBlobReader(repo_path, merge_base)
        _validate_diff_structure(diff_text)
        findings, checked = lint_diff_text(diff_text, file_reader=file_reader)
    except (OSError, UnicodeError, RuntimeError, PatchParseError) as exc:
        print(f"[lint-test-weakening] error: {exc}", file=sys.stderr)
        return 2

    if not findings:
        print(f"[lint-test-weakening] OK ({checked} test file(s) checked)")
        return 0

    for f in findings:
        print(f"{f.file_path}:{f.lineno}: [{f.rule_class}] {f.detail}")
        print(f"  {FIX_REMEDY}")
    print(f"[lint-test-weakening] FAIL: {len(findings)} finding(s) across {checked} test file(s)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
