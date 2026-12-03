#!/usr/bin/env python3
"""Measure a workspace's primer files against the sizes agent harnesses keep.

A primer (AGENTS.md, CLAUDE.md, GEMINI.md) is injected into every session, and
each harness cuts or drops text past its own limit. references/primer-chain.json
records those limits.

    primer_budget.py check [--workspace DIR] [--strict]    each primer file in DIR against the limits
    primer_budget.py expand FILE [--require-import NAME]   FILE as Claude Code loads it

`check` states facts about named files: this file is this many bytes, and that
is over or under the limit that applies to a file of that name. It does not work
out everything a harness loads. A harness also reads primer files from the
folders above, and may read rules folders, includes and names set in its own
configuration; none of that is examined, and every report says so.
references/primer-chain.md describes what the harnesses were seen to do.

`check --strict` exits 1 when a file in DIR is over a limit that cuts or drops
text. Claude Code's 200-line figure is a target, reported and never failed on.
Exit 2: DIR is not a folder or cannot be read, or a primer file in it cannot be read.
`expand --require-import` exits 3 when FILE does not import NAME.

Standard library only; run with `python3 -I`.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

CHAIN = Path(__file__).resolve().parent.parent / "references" / "primer-chain.json"
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# A code span opens with a run of backticks and closes with a run of the same length.
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)")
# Claude Code: `@path` in prose, at the start of a line or after whitespace. A
# quoted path is not an import; a space in a path is written `\ `.
AT_PATH = re.compile(r"""(?<!\S)@((?:\\ |[^\s"'`])+)""")
IMPORT_DEPTH = 4
STALE_AFTER_DAYS = 180
SCOPE = (
    "Checked: the primer files in this folder only. A harness also loads primer files from the folders "
    "above, and may load rules folders, includes and names from its own configuration; see references/primer-chain.md"
)


def load_chain(path: Path = CHAIN) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def read(path: Path) -> str:
    """The file's text with its bytes intact: no newline translation, and bytes that
    are not UTF-8 survive the round trip, so sizes are the sizes on disk."""
    return path.read_bytes().decode("utf-8", "surrogateescape")


def size(text: str) -> int:
    return len(text.encode("utf-8", "surrogateescape"))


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


def measure(workspace: Path, files: dict) -> list[dict]:
    """One finding per primer file present in `workspace`, in the order `files` lists them.

    `files` maps a file name to its limits (references/primer-chain.json):
    `cut_bytes`, a list of {bytes, harness, what}, and `target_lines`. A file
    marked `expand` is measured as Claude Code loads it, imports included. Each
    name is measured on its own, against its own limits, also when it is a link
    to another name.

    level: fits, over-target (advice only) or over-limit (a harness cuts or drops text).
    """
    findings = []
    for name, limits in files.items():
        path = workspace / name
        if not path.is_file():
            continue
        text, imported = expand(path) if limits.get("expand") else (read(path), [])
        finding = {"file": name, "bytes": size(text), "lines": text.count("\n"), "level": "fits",
                   "imports": [str(p) for p in imported]}
        what = f"{name} is {finding['bytes']:,} bytes" + (" with its imports" if imported else "")
        over = [cut for cut in limits.get("cut_bytes", []) if finding["bytes"] > cut["bytes"]]
        if over:
            finding["level"] = "over-limit"
            reasons = "; ".join(f"{cut['harness']} {cut['what']} at {cut['bytes']:,} bytes" for cut in over)
            finding["detail"] = f"{what} and {finding['lines']:,} lines: {reasons}. Move reference text into a file the primer links to"
        elif limits.get("target_lines") and finding["lines"] > limits["target_lines"]:
            finding["level"] = "over-target"
            finding["detail"] = (
                f"{what} and {finding['lines']:,} lines: Claude Code's documented target is under "
                f"{limits['target_lines']} lines per file, and longer files are followed less closely"
            )
        else:
            within = [f"{cut['harness']}'s {cut['bytes']:,}" for cut in limits.get("cut_bytes", [])]
            if limits.get("target_lines"):
                within.append(f"Claude Code's {limits['target_lines']}-line target ({finding['lines']:,} line{'' if finding['lines'] == 1 else 's'})")
            finding["detail"] = f"{what}, within {' and '.join(within)}" if within else what
        findings.append(finding)
    return findings


def stale_notice(chain: dict, today: datetime.date) -> str | None:
    """A sentence when the recorded limits are older than STALE_AFTER_DAYS, else None.

    The limits are measurements of other people's software; nothing else notices
    when a harness changes one.
    """
    try:
        verified = datetime.date.fromisoformat(chain["verified"])
    except (KeyError, TypeError, ValueError):
        return "references/primer-chain.json has no readable `verified` date; re-run scripts/primer-chain-probe.sh"
    age = (today - verified).days
    if age <= STALE_AFTER_DAYS:
        return None
    return (
        f"the harness limits were last measured on {verified.isoformat()} ({age} days ago); "
        "a newer bstack may carry fresh ones (`bstack upgrade`); a maintainer re-runs "
        "scripts/primer-chain-probe.sh and updates references/primer-chain.json"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check")
    p.add_argument("--workspace", type=Path, default=Path.cwd())
    p.add_argument("--strict", action="store_true", help="exit 1 when a file is over a limit that cuts or drops text")
    p.add_argument("--doctor", action="store_true", help="one 'level<TAB>message' line per finding")
    p.add_argument("--json", action="store_true")
    p.add_argument("--today", type=datetime.date.fromisoformat, default=datetime.date.today(), help=argparse.SUPPRESS)
    p = sub.add_parser("expand")
    p.add_argument("file", type=Path)
    p.add_argument("--require-import", metavar="NAME", help="exit 3 unless FILE imports NAME from its own folder")
    args = parser.parse_args(argv)

    try:
        if args.cmd == "expand":
            text, imported = expand(args.file)
            wanted = (args.file.parent / args.require_import).resolve() if args.require_import else None
            if wanted and wanted not in {p.resolve() for p in imported}:
                return 3
            sys.stdout.write(text)
            return 0
        if not args.workspace.is_dir():
            print(f"primer_budget: {args.workspace} is not a folder", file=sys.stderr)
            return 2
        if not os.access(args.workspace, os.R_OK | os.X_OK):
            print(f"primer_budget: cannot read the folder {args.workspace}", file=sys.stderr)
            return 2
        chain = load_chain()
        findings = measure(args.workspace.resolve(), chain["files"])
    except OSError as exc:
        print(f"primer_budget: cannot read {exc.filename or 'a primer file'}: {exc.strerror or exc}", file=sys.stderr)
        return 2

    notice = stale_notice(chain, args.today)
    if args.json:
        print(json.dumps({"findings": findings, "scope": SCOPE, "stale": notice}, indent=2))
    else:
        tag = (lambda level: f"{level}\t") if args.doctor else (lambda level: f"[{level}] ")
        for f in findings:
            print(tag(f["level"]) + f["detail"])
        if not findings:
            print(tag("none") + "no primer file in this folder")
        print(tag("scope") + SCOPE)
        if notice:
            print(tag("stale") + notice)
    return 1 if args.strict and any(f["level"] == "over-limit" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
