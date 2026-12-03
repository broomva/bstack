#!/usr/bin/env python3
"""Print a primer file as Claude Code loads it, with its `@path` imports expanded.

    primer_import.py FILE [--require-import NAME]

A CLAUDE.md that holds `@AGENTS.md` is one text for every harness: Claude Code
replaces the import with the file it names. `bstack doctor` uses this to read
such a CLAUDE.md the way Claude Code does. The rules followed are the ones in
references/primer-chain.md: an import is `@path` in prose, at the start of a
line or after whitespace; not inside a code span or a fenced block; not a
quoted path; four hops deep.

Exit 3 with --require-import when FILE does not import NAME from its own
folder. Exit 2 when a file cannot be read.

Standard library only; run with `python3 -I`.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# A code span opens with a run of backticks and closes with a run of the same length.
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)")
# `@path` in prose, at the start of a line or after whitespace. A quoted path is
# not an import; a space in a path is written `\ `.
AT_PATH = re.compile(r"""(?<!\S)@((?:\\ |[^\s"'`])+)""")
IMPORT_DEPTH = 4


def read(path: Path) -> str:
    """The file's text with its bytes intact: no newline translation, and bytes that
    are not UTF-8 survive the round trip."""
    return path.read_bytes().decode("utf-8", "surrogateescape")


def import_target(raw: str, base: Path) -> tuple[Path, str] | None:
    """(the existing file an import path names, the punctuation that followed it), or None.

    A path that is not a file as written is tried again without trailing sentence
    punctuation, which is then kept in the text.
    """
    for candidate in dict.fromkeys((raw, raw.rstrip(".,;:!?)"))):
        if not candidate:
            continue
        path = Path(os.path.expanduser(candidate.replace("\\ ", " ")))
        path = path if path.is_absolute() else base / path
        if path.is_file():
            return path, raw[len(candidate):]
    return None


def fence_states(lines: list[str]) -> list[bool]:
    """For each line, whether it is a fence line or lies inside a fenced code block.

    A fence closes only on a line of the same character, at least as long as the
    opener, with nothing after it; so a ``` line inside a ```` block is content.
    """
    states, opener = [], ""
    for line in lines:
        match = FENCE.match(line.rstrip("\r\n"))
        if opener:
            states.append(True)
            if match and match[1][0] == opener[0] and len(match[1]) >= len(opener) and not match[2].strip():
                opener = ""
        elif match and (match[1][0] == "~" or "`" not in match[2]):
            opener = match[1]
            states.append(True)
        else:
            states.append(False)
    return states


def prose(text: str) -> list[tuple[str, bool]]:
    """`text` cut into pieces, each marked True when it is prose: outside every
    fenced block and code span. Joined in order, the pieces are `text`."""
    pieces = []
    lines = text.splitlines(keepends=True)
    for line, fenced in zip(lines, fence_states(lines)):
        if fenced:
            pieces.append((line, False))
            continue
        at = 0
        for span in CODE_SPAN.finditer(line):
            pieces += [(line[at:span.start()], True), (span.group(0), False)]
            at = span.end()
        pieces.append((line[at:], True))
    return pieces


def expand(path: Path, depth: int = IMPORT_DEPTH, seen: frozenset = frozenset()) -> tuple[str, list[Path]]:
    """Text of `path` as Claude Code loads it: each `@path` in prose replaced by that
    file's text, `depth` hops deep. Returns the text and the files that were inlined.

    A cycle, a missing target or the depth limit leaves the reference as written.
    """
    text = read(path)
    if depth <= 0:
        return text, []
    seen = seen | {path.resolve()}
    imported: list[Path] = []

    def inline(match: re.Match) -> str:
        found = import_target(match.group(1), path.parent)
        if found is None or found[0].resolve() in seen:
            return match.group(0)
        target, trailing = found
        body, nested = expand(target, depth - 1, seen)
        imported.extend([target, *nested])
        return body + trailing

    return "".join(AT_PATH.sub(inline, piece) if is_prose else piece for piece, is_prose in prose(text)), imported


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("file", type=Path)
    parser.add_argument("--require-import", metavar="NAME", help="exit 3 unless FILE imports NAME from its own folder")
    args = parser.parse_args(argv)
    try:
        text, imported = expand(args.file)
    except OSError as exc:
        print(f"primer_import: cannot read {exc.filename or args.file}: {exc.strerror or exc}", file=sys.stderr)
        return 2
    wanted = (args.file.parent / args.require_import).resolve() if args.require_import else None
    if wanted and wanted not in {p.resolve() for p in imported}:
        return 3
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
