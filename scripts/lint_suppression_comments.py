#!/usr/bin/env -S python3 -I
"""lint_suppression_comments.py — refuse diffs that introduce viral lint/type suppressions in production code.

Deterministic, stdlib-only unified-diff lint over non-test source files
(.py, .ts, .tsx, .js, .jsx, .mjs, .cjs, .rs, .sh, .bash, .zsh, .go).
Test files are partitioned exclusively to scripts/lint_test_weakening.py via its
canonical `is_test_file` classifier over BOTH old and new paths so no supported
file diff (including renames) slips through both gates or is double-owned.

Why: coding agents treat the codebase as memory and copy local workarounds.
One unreviewed `# noqa: BLE001`, `@ts-ignore`, `eslint-disable`, or
`#[allow(clippy::unwrap_used)]` multiplies across future diffs.

Flags newly added (`+`) suppression directives unless exempted by an inline or
immediately preceding pure-comment `allow-suppression: <reason> (<ticket>)`
directive (reason >= 6 non-space chars and >= 2 words; ticket like BRO-1234 or #123):

  - Python (.py):
      * bare-noqa          — `# noqa` / `# ruff: noqa` without a rule code
      * blind-except-noqa  — `# noqa` suppressing `BLE001`
      * added-noqa         — other `# noqa: <codes>` (sole `# noqa: E402` is allowed
                             only on a complete single-line `import` / `from ... import`
                             statement, never file-wide `# ruff: noqa: E402`)
      * bare-type-ignore   — `# type: ignore` / `# pyright: ignore` without `[code]`
      * added-type-ignore  — `# type: ignore[...]` / `# pyright: ignore[...]`
  - JS / TS (.ts, .tsx, .js, .jsx, .mjs, .cjs):
      * ts-ignore          — `@ts-ignore` / `@ts-nocheck`
      * ts-expect-error    — `@ts-expect-error`
      * eslint-disable     — `eslint-disable`, `eslint-disable-next-line`, `eslint-disable-line`
      * biome-ignore       — `biome-ignore`, `biome-ignore-all`
  - Rust (.rs):
      * rust-allow-lint    — `#[allow(...)]` / `#![allow(...)]` (single- or multi-line,
                             including whitespace/newlines between `#`, `!`, and `[`) for
                             `clippy::`, `warnings`, `dead_code`, `unused*`, `deprecated`,
                             `unsafe_code`, `unwrap_used`
  - Shell (.sh, .bash, .zsh):
      * shellcheck-disable — `# shellcheck disable=`
  - Go (.go):
      * go-nolint          — `//nolint` / `// nolint`

Usage:
  lint_suppression_comments.py --diff-file PATH
  lint_suppression_comments.py --base REF [--repo PATH]
  lint_suppression_comments.py --diff-file -

Exit codes:
  0  no violations
  1  one or more violations found
  2  usage, malformed patch, uninspectable binary source diff, decoding, git, or I/O error
"""
from __future__ import annotations

import argparse
import ast
import dataclasses
import hashlib
import importlib.util
import io
import os
import pathlib
import re
import subprocess
import sys
import tokenize
from typing import Iterable

_LTW_SPEC = importlib.util.spec_from_file_location(
    "_lint_test_weakening_shared",
    pathlib.Path(__file__).resolve().parent / "lint_test_weakening.py",
)
assert _LTW_SPEC is not None and _LTW_SPEC.loader is not None
_ltw = importlib.util.module_from_spec(_LTW_SPEC)
sys.modules["_lint_test_weakening_shared"] = _ltw
_LTW_SPEC.loader.exec_module(_ltw)

is_test_file = _ltw.is_test_file

CODE_EXTENSIONS: dict[str, str] = {
    ".py": "python",
    ".ts": "js",
    ".tsx": "js",
    ".js": "js",
    ".jsx": "js",
    ".mjs": "js",
    ".cjs": "js",
    ".rs": "rust",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".go": "go",
}


EXEMPTION_RE = re.compile(
    r"\ballow-suppression:\s*([^\r\n(]+?)\s*\((BRO-\d+|#\d+|[A-Z][A-Z0-9]+-\d+)\)",
    re.IGNORECASE,
)

# Python comment directive syntax (anchored at start of comment or after directive separator `#`).
PY_NOQA_RE = re.compile(
    r"^\s*(?P<filewide>(?:ruff|flake8)\s*:\s*)?noqa\b(?P<colon>\s*:\s*(?P<rest>.*))?",
    re.IGNORECASE,
)
# Case-insensitive lint code tokens (comma- or whitespace-separated, e.g. `E402 F401`, `E402, BLE001`).
# Stops before explanatory prose such as `# noqa: E402  one strict parser`.
PY_RULE_CODE_LIST_RE = re.compile(
    r"^\s*([A-Z]+[0-9]+\b(?:(?:\s*,\s*|\s+)[A-Z]+[0-9]+\b)*)",
    re.IGNORECASE | re.ASCII,
)
PY_IMPORT_STMT_RE = re.compile(r"^\s*(?:from\s+[.\w]+\s+import\s+\S|import\s+[A-Za-z_][\w.]*)")
PY_TYPE_IGNORE_RE = re.compile(
    r"^\s*(?:type|pyright)\s*:\s*ignore\b(?:\s*\[([^\]]*)\])?",
    re.IGNORECASE,
)

# JS/TS directive syntax (anchored at comment start, allowing JSDoc leading `*` in `/** biome-ignore-all */`).
JS_COMMENT_LEAD_RE = re.compile(r"^[\s*]*")
JS_TS_IGNORE_RE = re.compile(r"^(?:/\s*)?@ts-(?:ignore|nocheck)\b")
JS_TS_EXPECT_RE = re.compile(r"^(?:/\s*)?@ts-expect-error\b")
JS_ESLINT_RE = re.compile(r"^eslint-disable(?:-next-line|-line)?\b")
JS_BIOME_RE = re.compile(r"^biome-ignore(?:-all)?\b")
JS_REGEX_PREFIX_KW = frozenset(
    {"return", "throw", "case", "typeof", "void", "delete", "in", "of", "new", "yield", "await", "else", "do"}
)

# Rust attribute patterns.
RS_ALLOW_ATTR_RE = re.compile(r"^#\s*!?\s*\[\s*allow\s*\(([\s\S]*)\)\s*\]\s*$")
RS_RISKY_LINT_RE = re.compile(
    r"\b(?:clippy\s*::|warnings\b|dead_code\b|unused(?:_[a-z_]+)?\b|deprecated\b|unsafe_code\b|unwrap_used\b)"
)

# Shell directive syntax (anchored at comment start).
SH_SHELLCHECK_RE = re.compile(
    r"^\s*shellcheck\s+(?:[\w-]+=\S*\s+)*disable\s*=", re.IGNORECASE
)
SH_HEREDOC_DELIM_RE = re.compile(r"^(-?)\s*(?:\\([^\s;&|<>()]+)|'([^']+)'|\"([^\"]+)\"|([^\s;&|<>()]+))")

# Go directive syntax (anchored at comment start).
GO_NOLINT_RE = re.compile(r"^\s*nolint\b")

PatchParseError = _ltw.PatchParseError


@dataclasses.dataclass(frozen=True)
class Finding:
    path: str
    line_no: int
    category: str
    snippet: str

    def format(self) -> str:
        return (
            f"{self.path}:{self.line_no}: [{self.category}] {self.snippet.strip()} — "
            "Fix: resolve the underlying lint/type error instead of suppressing it, "
            "or document a bounded exception with "
            "'allow-suppression: <reason> (<ticket>)'"
        )


def lang_for(path: str | None) -> str | None:
    if not path:
        return None
    suffix = pathlib.PurePosixPath(path).suffix.lower()
    return CODE_EXTENSIONS.get(suffix)


def is_owned_nontest_file(path: str | None) -> bool:
    """Return True iff single `path` is a supported source file owned by this non-test gate."""
    return lang_for(path) is not None and not is_test_file(path)


def is_owned_file_diff(file_diff: _ltw.FileDiff) -> bool:
    """Return True iff `file_diff` is owned exclusively by this non-test gate (exact-XOR with lint_test_weakening)."""
    if file_diff.is_deleted:
        return False
    if is_test_file(file_diff.new_path) or is_test_file(file_diff.old_path):
        return False
    return lang_for(file_diff.new_path) is not None


def has_valid_exemption(text: str) -> bool:
    for m in EXEMPTION_RE.finditer(text):
        reason = m.group(1).strip()
        words = [w for w in re.split(r"\s+", reason) if w]
        non_space = re.sub(r"\s+", "", reason)
        if len(words) >= 2 and len(non_space) >= 6:
            return True
    return False


# ── Python lexer (standalone fallback; full-blob mode uses stdlib tokenize) ───
@dataclasses.dataclass(frozen=True)
class _PyState:
    triple_delim: str | None = None
    single_delim: str | None = None
    # Active f-string stack across lines: ((outer_quote, brace_depth), ...)
    f_stack: tuple[tuple[str, int], ...] = ()


def _split_py_line(line: str, state: _PyState) -> tuple[str, list[str], bool, _PyState]:
    """Split a Python line into (code_no_str, comments, has_any_code_token, next_state)."""
    i = 0
    n = len(line)
    triple = state.triple_delim
    single = state.single_delim
    f_stack = list(state.f_stack)
    code_chars: list[str] = []
    has_any_code = False

    while i < n:
        ch = line[i]
        if triple is not None:
            has_any_code = True
            if line.startswith(triple, i):
                triple = None
                i += 3
                continue
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            i += 1
            continue

        if single is not None:
            has_any_code = True
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "\\" and i + 1 == n:
                return "".join(code_chars), [], True, _PyState(None, single, tuple(f_stack))
            if ch == single:
                single = None
                i += 1
                continue
            i += 1
            continue

        if f_stack and f_stack[-1][1] == 0:
            outer_q = f_stack[-1][0]
            has_any_code = True
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "\\" and i + 1 == n and len(outer_q) == 1:
                return "".join(code_chars), [], True, _PyState(None, None, tuple(f_stack))
            if ch == "{" and i + 1 < n and line[i + 1] == "{":
                i += 2
                continue
            if ch == "{":
                f_stack[-1] = (outer_q, 1)
                i += 1
                continue
            if ch == "}" and i + 1 < n and line[i + 1] == "}":
                i += 2
                continue
            if line.startswith(outer_q, i):
                f_stack.pop()
                i += len(outer_q)
                continue
            i += 1
            continue

        if f_stack and f_stack[-1][1] > 0:
            has_any_code = True
            if ch == "{":
                outer_q, depth = f_stack[-1]
                f_stack[-1] = (outer_q, depth + 1)
                i += 1
                continue
            if ch == "}":
                outer_q, depth = f_stack[-1]
                f_stack[-1] = (outer_q, depth - 1)
                i += 1
                continue
            if ch == "#":
                return "".join(code_chars), [line[i + 1 :]], has_any_code, _PyState(None, None, tuple(f_stack))
            if ch in ("'", '"'):
                if line.startswith(ch * 3, i):
                    triple = ch * 3
                    i += 3
                    continue
                single = ch
                i += 1
                continue
            code_chars.append(ch)
            i += 1
            continue

        if ch == "#":
            return "".join(code_chars), [line[i + 1 :]], has_any_code, _PyState(None, None, tuple(f_stack))

        if ch in "rRfFbBuU":
            j = i
            while j < n and line[j] in "rRfFbBuU" and j - i < 2:
                j += 1
            if j < n and line[j] in ("'", '"'):
                prefix = line[i:j].lower()
                q = line[j]
                is_f = "f" in prefix
                has_any_code = True
                if line.startswith(q * 3, j):
                    if is_f:
                        f_stack.append((q * 3, 0))
                    else:
                        triple = q * 3
                    i = j + 3
                    continue
                if is_f:
                    f_stack.append((q, 0))
                else:
                    single = q
                i = j + 1
                continue

        if ch in ("'", '"'):
            has_any_code = True
            if line.startswith(ch * 3, i):
                triple = ch * 3
                i += 3
                continue
            single = ch
            i += 1
            continue

        if not ch.isspace():
            has_any_code = True
        code_chars.append(ch)
        i += 1

    # Single-quote f-strings without trailing backslash reset at EOL; triple-quote f-strings persist.
    persisted_f = tuple((q, d) for (q, d) in f_stack if len(q) == 3 or d > 0)
    return "".join(code_chars), [], has_any_code, _PyState(triple, None, persisted_f)


# ── JS / TS / Rust / Go lexer ─────────────────────────────────────────────────
def _js_can_start_regex(code_so_far: str, previous: bool = True) -> bool:
    s = code_so_far.rstrip()
    if not s:
        return previous
    # Prefix negation and postfix TS non-null assertions both preserve
    # whether the preceding token expects an operand.
    s = s.rstrip("!").rstrip()
    if not s:
        return True
    if s.endswith(("++", "--")):
        return False
    last = s[-1]
    if last == ")":
        # A control statement can have an unbraced regex expression as its body.
        depth = 0
        for pos in range(len(s) - 1, -1, -1):
            depth += (s[pos] == ")") - (s[pos] == "(")
            if depth == 0:
                control = re.search(r"\b(?:if|while|for|with)\s*$", s[:pos])
                return bool(control and not s[:control.start()].rstrip().endswith("."))
    if last in "([{:;,=!?&|+-*%^~<>}":
        return True
    m = re.search(r"([A-Za-z_$][\w$]*)$", s)
    if m and m.group(1) in JS_REGEX_PREFIX_KW:
        if m.group(1) == "of":
            # Contextual keyword only in a for-of loop.
            return bool(re.search(r"\bfor\s*(?:await\s*)?\([^;)]*\s+of$", s))
        # Member names such as data.return are operands, even when reserved.
        return not s[:m.start()].rstrip().endswith(".")
    return False


@dataclasses.dataclass(frozen=True)
class _CLikeState:
    block_depth: int = 0
    in_backtick: bool = False
    # JS/TS template interpolation `${ ... }` stack: each entry is open brace depth inside `${...}`.
    tmpl_brace_stack: tuple[int, ...] = ()
    # Rust multiline string states.
    rust_raw_hashes: int | None = None
    rust_in_double: bool = False
    # Nested JSX alternates tag attributes, literal children and JS expressions.
    jsx_modes: tuple[str, ...] = ()
    # A newline or a comment does not end a possible division expression.
    regex_allowed: bool = True
    continued_quote: str | None = None


def _split_c_like_line(
    line: str,
    lang: str,
    state: _CLikeState,
    *, jsx: bool = False, closing_tags: frozenset[str] = frozenset(),
) -> tuple[str, list[str], bool, _CLikeState]:
    """Split JS/TS/Rust/Go line into (code_no_str, comment_tokens, has_any_code_token, next_state)."""
    i = 0
    n = len(line)
    block_depth = state.block_depth
    in_backtick = state.in_backtick
    tmpl_stack = list(state.tmpl_brace_stack)
    rust_raw = state.rust_raw_hashes
    rust_double = state.rust_in_double
    modes = list(state.jsx_modes)
    in_str = state.continued_quote
    continued_quote = None
    code_chars: list[str] = []
    comments: list[str] = []
    has_any_code = False

    while i < n:
        ch = line[i]

        if block_depth > 0:
            buf: list[str] = []
            while i < n and block_depth > 0:
                if lang == "rust" and line.startswith("/*", i):
                    block_depth += 1
                    buf.append("/*")
                    i += 2
                    continue
                if line.startswith("*/", i):
                    block_depth -= 1
                    if block_depth > 0:
                        buf.append("*/")
                    i += 2
                    continue
                buf.append(line[i])
                i += 1
            comments.append("".join(buf))
            continue

        if rust_raw is not None:
            has_any_code = True
            closing = '"' + ("#" * rust_raw)
            end = line.find(closing, i)
            if end == -1:
                return "".join(code_chars), comments, True, _CLikeState(0, False, (), rust_raw, False)
            rust_raw = None
            i = end + len(closing)
            continue

        if rust_double:
            has_any_code = True
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                rust_double = False
            i += 1
            continue

        if in_backtick:
            has_any_code = True
            if lang == "js" and ch == "\\" and i + 1 < n:
                i += 2
                continue
            if lang == "js" and ch == "$" and i + 1 < n and line[i + 1] == "{":
                # Enter executable JS/TS template interpolation `${ ... }`.
                in_backtick = False
                tmpl_stack.append(1)
                if modes:
                    modes.append("expr")
                code_chars.append("{")
                i += 2
                continue
            if ch == "`":
                in_backtick = False
                if lang == "js":
                    code_chars.append("0")
                i += 1
                continue
            i += 1
            continue

        if in_str is not None:
            has_any_code = True
            if ch == "\\":
                if lang == "js" and i + 1 == n:
                    continued_quote = in_str
                i += 2
                continue
            if ch == in_str:
                in_str = None
                if lang == "js":
                    code_chars.append("0")
            i += 1
            continue

        if jsx:
            mode = modes[-1] if modes else "js"
            if mode == "text" and ch not in "<{":
                # Quotes and apparent comment openers are literal JSX text.
                has_any_code |= not ch.isspace()
                i += 1
                continue
            if mode == "text" and line.startswith("</", i):
                modes[-1] = "close"
                i += 2
                continue
            # JSX component type arguments may themselves contain generic types.
            if mode in ("tag", "unpaired", "type") and ch == "<":
                modes.append("type")
                i += 1
                continue
            if mode == "type" and ch == ">" and not line[:i].endswith("="):
                modes.pop()
                i += 1
                continue
            if ch == "<" and (mode == "text" or _js_can_start_regex("".join(code_chars), state.regex_allowed)):
                # Only enter literal JSX text if a closing tag exists. Both
                # type parameters and self-closing tags can span many lines.
                tag = re.match(r"<(>|[\w$.:\-]+(?=[\s/<>]|$))", line[i:])
                if tag:
                    name = tag.group(1)
                    constrained = mode != "text" and re.match(
                        r"<(?:const\s+)?[\w$]+(?:\s+extends\b|\s*[,=])", line[i:]
                    )
                    # Function signatures can reuse an actual component name.
                    signature = mode != "text" and re.match(
                        r"<[\w$]+\s*>\s*\([^;]*?\)\s*(?:=>|:)", line[i:]
                    )
                    paired = name == ">" or (name in closing_tags and not (constrained or signature))
                    modes.append("tag" if paired else "unpaired")
                    has_any_code = True
                    i += 1
                    continue
            if mode in ("tag", "unpaired", "close") and ch == ">":
                if mode != "tag" or line[:i].rstrip().endswith("/"):
                    modes.pop()
                else:
                    modes[-1] = "text"
                code_chars.append(">")
                i += 1
                continue
            if ch == "{" and modes:
                modes.append("expr")
            elif ch == "}" and mode == "expr":
                modes.pop()

        # Handle template interpolation brace tracking in JS/TS.
        if lang == "js" and tmpl_stack:
            if ch == "{":
                has_any_code = True
                tmpl_stack[-1] += 1
                code_chars.append(ch)
                i += 1
                continue
            if ch == "}":
                has_any_code = True
                tmpl_stack[-1] -= 1
                code_chars.append(ch)
                i += 1
                if tmpl_stack[-1] == 0:
                    tmpl_stack.pop()
                    in_backtick = True
                continue

        if ch == "/" and i + 1 < n:
            nxt = line[i + 1]
            if nxt == "/":
                comments.append(line[i + 2 :])
                break
            if nxt == "*":
                block_depth = 1
                i += 2
                continue
            # A JSX closing tag or fragment is not a regex. Consuming
            # through the next slash would swallow a trailing directive.
            closing_tag = i > 0 and line[i - 1] == "<" and re.match(
                r"/(?:[\w$.:\-]+)?\s*>", line[i:]
            )
            if lang == "js" and not closing_tag and _js_can_start_regex("".join(code_chars), state.regex_allowed):
                has_any_code = True
                j = i + 1
                in_cc = False
                closed = False
                while j < n:
                    rc = line[j]
                    if rc == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if rc == "[":
                        in_cc = True
                    elif rc == "]" and in_cc:
                        in_cc = False
                    elif rc == "/" and not in_cc:
                        j += 1
                        while j < n and line[j].isalpha():
                            j += 1
                        closed = True
                        break
                    j += 1
                if closed:
                    code_chars.append("0")
                    i = j
                    continue

        if lang == "rust" and ch in ("r", "b", "c"):
            m_raw = re.match(r"(?:b|c)?r(#*)\"", line[i:])
            if m_raw and (i == 0 or not (line[i - 1].isalnum() or line[i - 1] == "_")):
                has_any_code = True
                rust_raw = len(m_raw.group(1))
                i += m_raw.end()
                continue

        if ch == "`" and lang in ("js", "go"):
            has_any_code = True
            in_backtick = True
            i += 1
            continue

        if ch == '"' and lang == "rust":
            has_any_code = True
            rust_double = True
            i += 1
            continue

        if ch in ('"', "'"):
            if ch == "'" and lang in ("rust", "go"):
                m_ch = re.match(
                    r"'(?:\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|[0-7]{3}|.)|[^'\\])'",
                    line[i:],
                )
                if m_ch:
                    has_any_code = True
                    i += m_ch.end()
                    continue
                has_any_code = True
                code_chars.append(ch)
                i += 1
                continue
            has_any_code = True
            in_str = ch
            i += 1
            continue

        if not ch.isspace():
            has_any_code = True
        code_chars.append(ch)
        i += 1

    code = "".join(code_chars)
    regex_allowed = lang == "js" and _js_can_start_regex(code, state.regex_allowed)
    return (
        code,
        comments,
        has_any_code,
        _CLikeState(
            block_depth=block_depth, in_backtick=in_backtick, tmpl_brace_stack=tuple(tmpl_stack),
            rust_raw_hashes=rust_raw, rust_in_double=rust_double, jsx_modes=tuple(modes),
            regex_allowed=regex_allowed, continued_quote=continued_quote,
        ),
    )


# ── Shell lexer (executable-syntax heredoc tracking) ──────────────────────────
@dataclasses.dataclass(frozen=True)
class _ShState:
    heredocs: tuple[tuple[str, bool], ...] = ()  # ((delimiter, strip_tabs), ...)
    arithmetic: int = 0
    quote: str | None = None
    # Expansion terminator and enclosing quote to restore on return.
    expansions: tuple[tuple[str, str | None], ...] = ()


def _split_sh_line(line: str, state: _ShState) -> tuple[str, list[str], bool, _ShState]:
    """Split a shell line into (code, comment_tokens, has_any_code_token, next_state).

    Recognizes `<<` heredoc redirections ONLY in unquoted executable shell syntax,
    excluding quoted strings, `<<<` here-strings, and `$(( ... << ... ))` arithmetic shifts.
    """
    if state.heredocs:
        delim, strip_tabs = state.heredocs[0]
        candidate = line.lstrip("\t") if strip_tabs else line
        if candidate == delim:
            return "", [], True, dataclasses.replace(state, heredocs=state.heredocs[1:])
        return "", [], True, state

    i = 0
    n = len(line)
    in_str = state.quote
    expansions = list(state.expansions)
    arith_depth = state.arithmetic
    code_chars: list[str] = []
    comments: list[str] = []
    has_any_code = False
    new_heredocs: list[tuple[str, bool]] = list(state.heredocs)

    while i < n:
        ch = line[i]
        # A substitution inside double quotes has its own quote context.
        if in_str in (None, '"') and line.startswith(("$(", "${"), i) and not line.startswith("$((", i):
            expansions.append((")" if line[i + 1] == "(" else "}", in_str))
            in_str = None
            has_any_code = True
            i += 2
            continue
        if in_str is None and expansions and not arith_depth:
            end, outer = expansions[-1]
            # A case arm ends its pattern with ')' even without an opening
            # parenthesis. Keep the outer substitution open until esac.
            if end in (")", "esac") and ch in "ce":
                prefix = line[:i].rstrip()
                if not prefix or prefix[-1] in "(;|&)":
                    if re.match(r"case\s", line[i:]):
                        expansions.append(("esac", None))
                    elif end == "esac" and re.match(r"esac(?=[\s;|&)]|$)", line[i:]):
                        expansions.pop()
            if ch == end:
                expansions.pop()
                in_str = outer
                has_any_code = True
                i += 1
                continue
            if ch == "(" and end == ")" and not line.startswith("((", i):
                expansions.append((")", None))
        if in_str is not None:
            has_any_code = True
            # Backslashes are literal only inside ordinary single quotes.
            if in_str != "'" and ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_str[-1]:
                in_str = None
            i += 1
            continue
        # Apostrophes in double-quoted parameter defaults are literal.
        if expansions and expansions[-1] == ("}", '"') and ch == "'":
            has_any_code = True
            i += 1
            continue
        if line.startswith("$'", i):
            has_any_code = True
            in_str = "$'"
            i += 2
            continue
        if ch == "\\" and i + 1 < n:
            has_any_code = True
            code_chars.append(line[i : i + 2])
            i += 2
            continue
        if ch in ("'", '"'):
            has_any_code = True
            in_str = ch
            i += 1
            continue
        # Parameter defaults contain literal text. Nested command substitutions
        # push their own closing parenthesis and still recognize shell syntax.
        if expansions and expansions[-1][0] == "}":
            has_any_code = True
            i += 1
            continue
        if line.startswith(("$((", "(("), i):
            opener = "$((" if ch == "$" else "(("
            has_any_code = True
            arith_depth += 2
            code_chars.append(opener)
            i += len(opener)
            continue
        # Grouping parentheses can close next to one another before a shift.
        if arith_depth and ch in "()":
            has_any_code = True
            arith_depth += 1 if ch == "(" else -1
            code_chars.append(ch)
            i += 1
            continue
        if ch == "#" and (i == 0 or line[i - 1].isspace() or line[i - 1] in ";|&()"):
            comments.append(line[i + 1 :])
            break
        # Shell here-string `<<<`: consume all 3 chars so `i+1` is never re-parsed as `<<`.
        if arith_depth == 0 and line.startswith("<<<", i):
            has_any_code = True
            code_chars.append("<<<")
            i += 3
            continue
        # Executable heredoc redirection: `<<` not followed by `<` (`<<<`), not inside `$((...))`.
        if arith_depth == 0 and line.startswith("<<", i):
            has_any_code = True
            m_hd = SH_HEREDOC_DELIM_RE.match(line[i + 2 :])
            if m_hd:
                strip_tabs = m_hd.group(1) == "-"
                delim = next(g for g in m_hd.groups()[1:] if g is not None)
                new_heredocs.append((delim, strip_tabs))
                code_chars.append("<<")
                i += 2 + m_hd.end()
                continue
        if not ch.isspace():
            has_any_code = True
        code_chars.append(ch)
        i += 1

    return "".join(code_chars), comments, has_any_code, _ShState(tuple(new_heredocs), arith_depth, in_str, tuple(expansions))


# ── Directive classifiers (strict directive syntax, not explanatory prose) ────
def _is_complete_single_line_py_import(code_line: str) -> bool:
    stripped = code_line.strip()
    if not stripped or not PY_IMPORT_STMT_RE.match(stripped) or stripped.endswith("\\"):
        return False
    try:
        tree = ast.parse(stripped, mode="exec")
    except SyntaxError:
        return False
    return len(tree.body) == 1 and isinstance(tree.body[0], (ast.Import, ast.ImportFrom))


def _split_unquoted_hash_segments(comment: str) -> list[str]:
    """Split chained inline directives on whitespace-preceded `#` outside backtick code spans."""
    segments: list[str] = []
    start = 0
    in_backtick = False
    for idx, ch in enumerate(comment):
        if ch == "`":
            in_backtick = not in_backtick
            continue
        if not in_backtick and ch == "#" and idx > start and comment[idx - 1].isspace():
            segments.append(comment[start:idx])
            start = idx + 1
    segments.append(comment[start:])
    return segments


def _check_python_comment(comment: str, code_line: str) -> list[str]:
    """Check one Python `# ...` comment for directive-syntax noqa / type: ignore / pyright: ignore."""
    cats: list[str] = []
    # Split chained inline directives on whitespace-preceded `#` outside backtick spans.
    segments = _split_unquoted_hash_segments(comment)

    for seg in segments:
        m = PY_NOQA_RE.match(seg)
        if m:
            filewide = bool(m.group("filewide"))
            has_colon = m.group("colon") is not None
            rest = (m.group("rest") or "").strip()
            if not has_colon or not rest:
                cats.append("bare-noqa")
            else:
                m_codes = PY_RULE_CODE_LIST_RE.match(rest)
                if not m_codes:
                    cats.append("bare-noqa")
                else:
                    codes = re.split(r"[\s,]+", m_codes.group(1).upper())
                    if "BLE001" in codes:
                        cats.append("blind-except-noqa")
                    elif (not filewide and codes == ["E402"]
                          and not rest[m_codes.end():].lstrip().startswith(",")
                          and _is_complete_single_line_py_import(code_line)):
                        pass
                    else:
                        cats.append("added-noqa")
            continue

        m_ti = PY_TYPE_IGNORE_RE.match(seg)
        if m_ti:
            bracket = (m_ti.group(1) or "").strip()
            if not bracket:
                cats.append("bare-type-ignore")
            else:
                cats.append("added-type-ignore")
    return cats


def _check_js_comments(comments: list[str]) -> list[str]:
    cats: list[str] = []
    for raw_comment in comments:
        # Check each line inside a block comment (e.g. `/**\n * biome-ignore-all ...\n */`).
        for part in re.split(r"\r?\n", raw_comment):
            lead = JS_COMMENT_LEAD_RE.sub("", part)
            if JS_TS_IGNORE_RE.match(lead):
                cats.append("ts-ignore")
            if JS_TS_EXPECT_RE.match(lead):
                cats.append("ts-expect-error")
            if JS_ESLINT_RE.match(lead):
                cats.append("eslint-disable")
            if JS_BIOME_RE.match(lead):
                cats.append("biome-ignore")
    return cats


def _check_sh_comments(comments: list[str]) -> list[str]:
    cats: list[str] = []
    for comment in comments:
        if SH_SHELLCHECK_RE.match(comment):
            cats.append("shellcheck-disable")
    return cats


def _check_go_comments(comments: list[str]) -> list[str]:
    cats: list[str] = []
    for comment in comments:
        if GO_NOLINT_RE.match(comment):
            cats.append("go-nolint")
    return cats


# ── Full-file Python tokenize helper ──────────────────────────────────────────
def _tokenize_python_blob(source: str) -> dict[int, tuple[list[str], bool, str]] | None:
    """Tokenize full Python source into {lineno: (comments, has_code_token, raw_line)}."""
    raw_lines = re.split(r"\r?\n", source)
    per_line_comments: dict[int, list[str]] = {}
    per_line_has_code: dict[int, bool] = {}
    ignored_types = {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENDMARKER,
        tokenize.ENCODING,
    }
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            start_line = tok.start[0]
            end_line = tok.end[0]
            if tok.type == tokenize.COMMENT:
                per_line_comments.setdefault(start_line, []).append(tok.string[1:])
            elif tok.type not in ignored_types:
                for ln in range(start_line, end_line + 1):
                    per_line_has_code[ln] = True
    except (tokenize.TokenError, IndentationError):
        return None

    result: dict[int, tuple[list[str], bool, str]] = {}
    for ln in range(1, len(raw_lines) + 1):
        result[ln] = (
            per_line_comments.get(ln, []),
            per_line_has_code.get(ln, False),
            raw_lines[ln - 1],
        )
    return result


class _GitNewBlobReader:
    """Read full new-side file contents from git HEAD for exact single-lexer scanning across all languages."""

    def __init__(self, repo: str | None) -> None:
        self._repo = repo
        self._cache: dict[str, str | None] = {}

    def read_new_file(self, path: str) -> str | None:
        if path in self._cache:
            return self._cache[path]
        cmd = ["git"]
        if self._repo:
            cmd.extend(["-C", self._repo])
        cmd.extend(["show", f"HEAD:{path}"])
        proc = subprocess.run(cmd, capture_output=True, check=False, env=_ltw.git_env())
        if proc.returncode != 0:
            self._cache[path] = None
            return None
        try:
            text = proc.stdout.decode("utf-8")
        except UnicodeDecodeError:
            self._cache[path] = None
            return None
        self._cache[path] = text
        return text


# ── Unified per-language line scanners ────────────────────────────────────────
def _scan_rust_lines(
    path: str,
    entries: list[tuple[int, str, bool]],
    init_block_depth: int,
) -> list[Finding]:
    """Scan Rust lines accumulating single- and multi-line attributes (including cross-line `#\\n[allow(...)]`)."""
    findings: list[Finding] = []
    state = _CLikeState(block_depth=init_block_depth)
    prev_exempt = False

    # Attribute opener state across lines:
    # pending_hash: saw `#`, optionally followed by `!` (`pending_bang`), waiting for `[`.
    pending_hash = False
    pending_bang = False
    pending_added_code: list[tuple[int, str]] = []
    pending_exempt = False

    attr_active = False
    attr_depth = 0
    attr_parts: list[str] = []
    attr_added_code: list[tuple[int, str]] = []
    attr_exempt = False

    for lineno, text, is_added in entries:
        code, comments, has_any_code, state = _split_c_like_line(text, "rust", state)
        line_exempt = any(has_valid_exemption(c) for c in comments)
        line_exempt_available = line_exempt
        line_reported = False

        # Scan non-string, non-comment code characters on this line.
        pos = 0
        n = len(code)
        while pos < n:
            ch = code[pos]
            if not attr_active:
                if pending_hash:
                    if ch.isspace():
                        pos += 1
                        continue
                    if ch == "!" and not pending_bang:
                        pending_bang = True
                        if is_added:
                            pending_added_code.append((lineno, text))
                        pos += 1
                        continue
                    if ch == "[":
                        attr_active = True
                        attr_depth = 1
                        prefix = "#![" if pending_bang else "#["
                        attr_parts = [prefix]
                        attr_added_code = list(pending_added_code)
                        if is_added:
                            attr_added_code.append((lineno, text))
                        # Consume at most one exemption for this attribute.
                        if pending_exempt:
                            attr_exempt = True
                        elif prev_exempt:
                            attr_exempt = True
                            prev_exempt = False
                        elif line_exempt_available:
                            attr_exempt = True
                            line_exempt_available = False
                        else:
                            attr_exempt = False
                        pending_hash = False
                        pending_bang = False
                        pending_added_code = []
                        pending_exempt = False
                        pos += 1
                        continue
                    # Not an attribute after `#` (e.g. macro punctuation); reset.
                    pending_hash = False
                    pending_bang = False
                    pending_added_code = []
                    pending_exempt = False
                    continue

                if ch == "#":
                    pending_hash = True
                    pending_bang = False
                    pending_added_code = [(lineno, text)] if is_added else []
                    pending_exempt = False
                    if prev_exempt:
                        pending_exempt = True
                        prev_exempt = False
                    elif line_exempt_available:
                        pending_exempt = True
                        line_exempt_available = False
                    pos += 1
                    continue

                pos += 1
                continue

            # Inside an active attribute `[...]`.
            attr_parts.append(ch)
            if not ch.isspace() and is_added and (not attr_added_code or attr_added_code[-1][0] != lineno):
                attr_added_code.append((lineno, text))
            if ch == "[":
                attr_depth += 1
            elif ch == "]":
                attr_depth -= 1
                if attr_depth == 0:
                    full_attr = "".join(attr_parts)
                    if not attr_exempt and line_exempt_available:
                        attr_exempt = True
                        line_exempt_available = False
                    m_allow = RS_ALLOW_ATTR_RE.match(full_attr)
                    if m_allow and RS_RISKY_LINT_RE.search(m_allow.group(1)):
                        # Only report if an added line contributed non-comment code tokens to this attribute
                        # (and if adding inside an existing attribute, require risky lint or allow head).
                        triggered: tuple[int, str] | None = None
                        for add_ln, add_txt in attr_added_code:
                            add_code, _, _, _ = _split_c_like_line(add_txt, "rust", _CLikeState())
                            if RS_RISKY_LINT_RE.search(add_code) or re.search(r"\ballow\b", add_code):
                                triggered = (add_ln, add_txt)
                                break
                        if triggered is None and attr_added_code:
                            # e.g. added closing `]` or `#` / `[` for a new attribute.
                            for add_ln, add_txt in attr_added_code:
                                add_code, _, _, _ = _split_c_like_line(add_txt, "rust", _CLikeState())
                                if re.search(r"[#\[\]()]|::", add_code):
                                    triggered = (add_ln, add_txt)
                                    break
                        if triggered is not None and not attr_exempt:
                            findings.append(
                                Finding(
                                    path=path,
                                    line_no=triggered[0],
                                    category="rust-allow-lint",
                                    snippet=triggered[1],
                                )
                            )
                            line_reported = True
                    attr_active = False
                    attr_parts = []
                    attr_added_code = []
                    attr_exempt = False
            pos += 1

        if attr_active:
            attr_parts.append("\n")
            if not attr_exempt and line_exempt_available:
                attr_exempt = True
                line_exempt_available = False

        # Single-use pure-comment exemption carry: only carries if not spent inline and line has no code.
        prev_exempt = line_exempt_available and not has_any_code and not line_reported

    return findings


def _scan_comment_lang_lines(
    path: str,
    lang: str,
    entries: list[tuple[int, str, bool]],
    init_lex: _ltw.LexState,
) -> list[Finding]:
    """Scan Python (fallback), JS/TS, Go, or Shell lines using our single unified lexer."""
    findings: list[Finding] = []
    py_state = _PyState(triple_delim=init_lex.triple_quote)
    c_state = _CLikeState(
        block_depth=init_lex.block_comment_depth,
        in_backtick=init_lex.in_backtick,
    )
    jsx = lang == "js" and not path.lower().endswith(".ts")
    sh_state = _ShState()
    prev_exempt = False

    closing_tags = frozenset(
        re.findall(r"</\s*([\w$.:\-]+)\s*>", "\n".join(text for _, text, _ in entries))
    ) if jsx else frozenset()
    for lineno, text, is_added in entries:
        if lang == "python":
            code, comments, has_any_code, py_state = _split_py_line(text, py_state)
            cats: list[str] = []
            for c in comments:
                cats.extend(_check_python_comment(c, code))
        elif lang == "js":
            code, comments, has_any_code, c_state = _split_c_like_line(
                text, "js", c_state, jsx=jsx, closing_tags=closing_tags
            )
            cats = _check_js_comments(comments) if comments else []
        elif lang == "go":
            code, comments, has_any_code, c_state = _split_c_like_line(text, "go", c_state)
            cats = _check_go_comments(comments) if comments else []
        elif lang == "shell":
            code, comments, has_any_code, sh_state = _split_sh_line(text, sh_state)
            cats = _check_sh_comments(comments) if comments else []
        else:
            comments, has_any_code, cats = [], bool(text.strip()), []

        line_exempt = any(has_valid_exemption(c) for c in comments)
        if is_added and cats:
            # Consume at most one exemption (inline or preceding) per single directive.
            exempt_budget = 1 if (line_exempt or prev_exempt) else 0
            for cat in cats:
                if exempt_budget > 0:
                    exempt_budget -= 1
                    continue
                findings.append(Finding(path=path, line_no=lineno, category=cat, snippet=text))
            prev_exempt = False
        else:
            # Pure-comment exemption line with no finding carries once to the immediately following line.
            prev_exempt = line_exempt and not has_any_code and not bool(cats)

    return findings


def lint_diff(
    diff_text: str,
    blob_reader: _GitNewBlobReader | None = None,
) -> list[Finding]:
    """Lint unified diff text and return all suppression findings in non-test source files."""
    _ltw._validate_diff_structure(diff_text)
    if not diff_text.strip():
        return []

    file_diffs = _ltw.parse_unified_diff(diff_text)
    findings: list[Finding] = []

    for fdiff in file_diffs:
        if not is_owned_file_diff(fdiff):
            continue
        path = fdiff.new_path
        assert path is not None
        lang = lang_for(path)
        assert lang is not None

        # B1: Fail closed on uninspectable binary patches for owned source files.
        if fdiff.is_binary or any(
            "\x00" in line.text for hunk in fdiff.hunks for line in hunk.lines
        ):
            raise PatchParseError(
                f"uninspectable binary diff for owned source file '{path}' — "
                "refusing silent bypass (remove -diff attribute or pass textual diff)"
            )
        if not fdiff.hunks:
            continue
        if any(re.search(r"[\udc80-\udcff]", line.text)
               for hunk in fdiff.hunks for line in hunk.lines if line.kind != "-"):
            raise PatchParseError(f"non-UTF-8 source in {path!r}")

        added_lines = {
            dl.new_lineno
            for h in fdiff.hunks
            for dl in h.lines
            if dl.kind == "+" and dl.new_lineno is not None
        }
        if not added_lines:
            continue

        # Unified full-blob scanning in `--base` mode across ALL 5 languages (fixes M1, M4, M5).
        full_src = blob_reader.read_new_file(path) if blob_reader is not None else None
        if blob_reader is not None and (full_src is None or "\x00" in full_src):
            raise PatchParseError(f"cannot inspect full source blob: {path!r}")
        # correct init installs a pinned fixture helper with two local-import
        # directives. In patch mode only a complete new file can match the pin.
        if fdiff.is_new and path == "scripts/rules_fixtures.py":
            fixture = full_src
            hunk = fdiff.hunks[0]
            if (fixture is None and len(fdiff.hunks) == 1 and not fdiff.missing_newline
                    and hunk.new_start == 1 and all(dl.kind == "+" for dl in hunk.lines)):
                fixture = "".join(dl.text + "\n" for dl in hunk.lines)
            if (fixture and hashlib.sha256(fixture.encode()).hexdigest()
                    == "4bb7173c4ba9ba83b831d398d7f0b0bf4e0ad28a02a84637be6d19aa8a512e2f"):
                continue
        if full_src is not None:
            if lang == "python":
                tok_map = _tokenize_python_blob(full_src)
                if tok_map is not None:
                    consumed_exempt_lines: set[int] = set()
                    for lineno in sorted(added_lines):
                        comments, _has_code, raw_line = tok_map.get(lineno, ([], False, ""))
                        if not comments:
                            continue
                        code_part = raw_line.split("#", 1)[0]
                        cats: list[str] = []
                        for c in comments:
                            cats.extend(_check_python_comment(c, code_part))
                        if not cats:
                            continue
                        inline_exempt = any(has_valid_exemption(c) for c in comments)
                        prev_exempt = False
                        if not inline_exempt and (lineno - 1) in tok_map and (lineno - 1) not in consumed_exempt_lines:
                            p_comments, p_has_code, p_raw = tok_map[lineno - 1]
                            p_cats: list[str] = []
                            for pc in p_comments:
                                p_cats.extend(_check_python_comment(pc, p_raw.split("#", 1)[0]))
                            if not p_has_code and not p_cats and any(has_valid_exemption(pc) for pc in p_comments):
                                prev_exempt = True
                                consumed_exempt_lines.add(lineno - 1)
                        exempt_budget = 1 if (inline_exempt or prev_exempt) else 0
                        for cat in cats:
                            if exempt_budget > 0:
                                exempt_budget -= 1
                                continue
                            findings.append(Finding(path=path, line_no=lineno, category=cat, snippet=raw_line))
                    continue

            raw_lines = re.split(r"\r?\n", full_src)
            entries = [(idx + 1, ln, (idx + 1) in added_lines) for idx, ln in enumerate(raw_lines)]
            if lang == "rust":
                findings.extend(_scan_rust_lines(path, entries, init_block_depth=0))
            else:
                findings.extend(_scan_comment_lang_lines(path, lang, entries, _ltw.LexState()))
            continue

        # Standalone `--diff-file` mode (no git blob available): scan per hunk.
        for hunk in fdiff.hunks:
            # For standalone Python diffs where the entire new file starts at line 1, try stdlib tokenize first.
            if lang == "python" and hunk.new_start == 1:
                hunk_new_lines = [dl.text for dl in hunk.lines if dl.kind in (" ", "+")]
                tok_map = _tokenize_python_blob("\n".join(hunk_new_lines))
                if tok_map is not None:
                    hunk_added = sorted(
                        dl.new_lineno for dl in hunk.lines if dl.kind == "+" and dl.new_lineno is not None
                    )
                    consumed_exempt_lines = set()
                    for lineno in hunk_added:
                        comments, _has_code, raw_line = tok_map.get(lineno, ([], False, ""))
                        if not comments:
                            continue
                        code_part = raw_line.split("#", 1)[0]
                        cats = []
                        for c in comments:
                            cats.extend(_check_python_comment(c, code_part))
                        if not cats:
                            continue
                        inline_exempt = any(has_valid_exemption(c) for c in comments)
                        prev_exempt = False
                        if not inline_exempt and (lineno - 1) in tok_map and (lineno - 1) not in consumed_exempt_lines:
                            p_comments, p_has_code, p_raw = tok_map[lineno - 1]
                            p_cats = []
                            for pc in p_comments:
                                p_cats.extend(_check_python_comment(pc, p_raw.split("#", 1)[0]))
                            if not p_has_code and not p_cats and any(has_valid_exemption(pc) for pc in p_comments):
                                prev_exempt = True
                                consumed_exempt_lines.add(lineno - 1)
                        exempt_budget = 1 if (inline_exempt or prev_exempt) else 0
                        for cat in cats:
                            if exempt_budget > 0:
                                exempt_budget -= 1
                                continue
                            findings.append(Finding(path=path, line_no=lineno, category=cat, snippet=raw_line))
                    continue

            init_lex = (
                _ltw._infer_initial_lex_state(hunk, lang)
                if lang in ("python", "js", "rust", "go")
                else _ltw.LexState()
            )
            entries = [
                (dl.new_lineno, dl.text, dl.kind == "+")
                for dl in hunk.lines
                if dl.kind in (" ", "+") and dl.new_lineno is not None
            ]
            if lang == "rust":
                findings.extend(_scan_rust_lines(path, entries, init_block_depth=init_lex.block_comment_depth))
            else:
                findings.extend(_scan_comment_lang_lines(path, lang, entries, init_lex))

    return findings


def _git_diff(base: str | None, repo: str | None) -> str:
    # B1: Force textual diff and disable external diff, textconv, and .gitattributes (`-diff`) bypasses.
    devnull = "/dev/null" if os.name == "posix" else os.devnull
    cmd = ["git"]
    if repo:
        cmd.extend(["-C", repo])
    revisions = ["HEAD"] if base is None else [f"{base}...HEAD"]
    if base is not None and re.fullmatch(r"0{40}|0{64}", base):
        # A first push has no parent. Compare the entire new tree.
        tree = subprocess.run(cmd + ["hash-object", "-t", "tree", "--stdin"],
                              input=b"", capture_output=True, check=True, env=_ltw.git_env())
        revisions = [tree.stdout.decode().strip(), "HEAD"]
    cmd.extend(
        [
            "-c",
            "diff.external=",
            "-c", "diff.relative=false",
            "-c",
            f"core.attributesFile={devnull}",
            "diff",
            "--text",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            # A move from tests into production must inspect the new source
            # even when no test-weakening job runs. Explicit patches retain
            # their original two-sided rename classification.
            "--no-renames",
            # Working-tree mode gets lexical context directly from the diff,
            # without opening untrusted files or following symlinks on disk.
            "--unified=1000000000" if base is None else "--unified=3",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--end-of-options",
            *revisions,
            "--",
            # Forced text must not try to decode unrelated binary assets as UTF-8.
            *(f":(top,icase)*{ext}" for ext in CODE_EXTENSIONS),
        ]
    )
    proc = subprocess.run(cmd, capture_output=True, check=False, env=_ltw.git_env())
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git diff failed ({proc.returncode}): {err}")
    # Preserve undecodable bytes until we know which checker owns the file.
    return proc.stdout.decode("utf-8", errors="surrogateescape")


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Refuse diffs adding unexempted lint/type suppression comments in non-test source files."
    )
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--diff-file", help="Path to a unified diff file, or '-' for stdin.")
    src.add_argument("--base", help="Git base ref to diff against HEAD (e.g. origin/main).")
    src.add_argument("--worktree", action="store_true", help="Compare tracked working-tree files with HEAD.")
    parser.add_argument("--repo", help="Git repository root for --base or --worktree.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.base is not None and not args.base.strip():
        parser.error("empty base")
    blob_reader: _GitNewBlobReader | None = None
    try:
        if args.diff_file is not None:
            if args.diff_file == "-":
                diff_text = sys.stdin.buffer.read().decode("utf-8")
            else:
                diff_text = pathlib.Path(args.diff_file).read_bytes().decode("utf-8")
        else:
            diff_text = _git_diff(args.base, args.repo)
            if not args.worktree:
                blob_reader = _GitNewBlobReader(repo=args.repo)
        findings = lint_diff(diff_text, blob_reader=blob_reader)
    except (OSError, subprocess.CalledProcessError, RuntimeError, UnicodeDecodeError, PatchParseError) as exc:
        print(f"lint_suppression_comments: error: {exc}", file=sys.stderr)
        return 2

    if findings:
        for finding in findings:
            print(finding.format())
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
