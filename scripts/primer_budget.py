#!/usr/bin/env python3
"""Which primer files an agent harness loads at session start, and whether they fit.

A primer (AGENTS.md, CLAUDE.md, GEMINI.md) is injected into every session, so it
has a budget. The harnesses disagree on which files they load and on how much
they keep; references/primer-chain.json records the rules and this script
replays them over a checkout.

    primer_budget.py resolve --harness codex --cwd DIR     the files, in load order
    primer_budget.py check [--workspace DIR] [--strict]    every harness, against its limits
    primer_budget.py expand FILE [--require-import NAME]   FILE as Claude Code loads it

What it counts is the primer files themselves, in the places real sessions were
seen to load them, with Claude Code's `@path` imports expanded. It does not
interpret a rules folder (`.claude/rules`, `.agents/rules`) or an Antigravity
`@[label](path)` include: it reports that one is present, and the result for
that harness is then `partial`, a floor and never a pass.

`check --strict` exits 1 when a harness would cut or drop text (Codex's shared
chain budget, Antigravity's per-file cap) and 3 when nothing is over a limit
but a result is partial. Without --strict it exits 0. Claude Code's 200-line
figure is a target, reported and never failed on. Any command exits 2 when a
primer file exists and cannot be read. `expand --require-import` exits 3 when
FILE does not import NAME.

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
# Antigravity inlines `@[label](path)`. Seen, reported, not followed.
AT_LINK = re.compile(r"@\[[^\]\n]*\]\([^)\n]+\)")
STALE_AFTER_DAYS = 180


def load_chain(path: Path = CHAIN) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_rules(path: Path = CHAIN) -> dict:
    return load_chain(path)["harnesses"]


def read(path: Path) -> str:
    """The file's text with its bytes intact: no newline translation, and bytes that
    are not UTF-8 survive the round trip, so sizes are the sizes on disk."""
    return path.read_bytes().decode("utf-8", "surrogateescape")


def size(text: str) -> int:
    return len(text.encode("utf-8", "surrogateescape"))


def git_root(start: Path) -> Path | None:
    """The nearest folder at or above `start` holding a .git entry, as the harnesses see it."""
    for folder in (start, *start.parents):
        if (folder / ".git").exists():
            return folder
    return None


def chain_dirs(cwd: Path, top: Path) -> list[Path]:
    """Folders from `top` down to `cwd`, inclusive; just `cwd` when it is not under `top`."""
    if cwd != top and top not in cwd.parents:
        return [cwd]
    dirs = [cwd]
    while dirs[-1] != top:
        dirs.append(dirs[-1].parent)
    return dirs[::-1]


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


def expand(path: Path, depth: int, seen: frozenset = frozenset()) -> tuple[str, list[Path]]:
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


def codex_budget(default: int) -> tuple[int, str]:
    """Codex's chain budget and where the figure came from.

    `project_doc_max_bytes` in config.toml (under $CODEX_HOME, else ~/.codex)
    replaces the default. That is from Codex's documentation; no session measured it.
    """
    config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    if not config.is_file():
        return default, "the default"
    try:
        import tomllib
    except ImportError:  # Python older than 3.11
        return default, "the default; config.toml was not read, which needs Python 3.11"
    try:
        value = tomllib.loads(read(config)).get("project_doc_max_bytes")
    except (OSError, ValueError):  # unreadable or not TOML: Codex reports that itself
        value = None
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value, "project_doc_max_bytes in config.toml"
    return default, "the default"


def resolve(harness: str, cwd: Path, rules: dict, top: Path | None = None) -> list[dict]:
    """The checkout's primer files `harness` loads for a session started in `cwd`, in load order.

    Each entry: path, bytes and lines of what the file contributes (Claude Code's
    imports expanded), and `imports` when it pulled other files in. `top` bounds
    the ancestor walk of a filesystem-root harness, for tests.
    """
    rule = rules[harness]
    cwd = cwd.resolve()
    if rule["ancestors"] == "git-root":
        root = git_root(cwd)
        dirs = chain_dirs(cwd, root) if root else [cwd]
    else:
        dirs = chain_dirs(cwd, (top or Path(cwd.anchor)).resolve())
    depth = (rule.get("imports") or {}).get("max_depth", 0)
    # The user-level file is the machine owner's: outside every checkout's budget,
    # and by Claude Code's documentation it does not stand in for a project CLAUDE.md.
    user_level = {(Path.home() / name).resolve() for name in rule.get("user_files", [])}
    entries, seen = [], set()

    def add(path: Path) -> bool:
        real = path.resolve()
        if not path.is_file() or real in seen or real in user_level or path.stat().st_size == 0:
            return False
        seen.add(real)
        text, imported = expand(path, depth)
        entry = {"path": str(path), "bytes": size(text), "lines": text.count("\n")}
        if imported:
            entry["imports"] = [str(p) for p in imported]
            seen.update(p.resolve() for p in imported)
        entries.append(entry)
        return True

    found = False
    for folder in dirs:
        for name in rule["files"]:
            if add(folder / name):
                found = True
                if rule.get("one_per_folder"):
                    break
    if not found:
        for folder in dirs:
            for name in rule.get("fallback_files", []):
                add(folder / name)
    return entries


def uncounted(harness: str, cwd: Path, rules: dict, entries: list[dict]) -> list[str]:
    """What is present that the harness may load and this script does not count.

    Presence only: a rules folder holding Markdown, or include syntax in a
    counted file. Whether the harness loads it depends on frontmatter and
    registration rules this script does not interpret.
    """
    rule = rules[harness]
    cwd = cwd.resolve()
    root = git_root(cwd)
    folders = [cwd] if rule["ancestors"] != "git-root" else (chain_dirs(cwd, root) if root else [cwd])
    notes = []
    for folder in folders:
        for name in rule.get("uncounted_dirs", []):
            if (folder / name).is_dir() and any((folder / name).rglob("*.md")):
                notes.append(f"the rules folder {name}/")
    if rule.get("uncounted_includes"):
        for entry in entries:
            if any(AT_LINK.search(piece) for piece, is_prose in prose(read(Path(entry["path"]))) if is_prose):
                notes.append(f"`@[label](path)` includes in {Path(entry['path']).name}")
    return list(dict.fromkeys(notes))


def check(workspace: Path, rules: dict, top: Path | None = None) -> list[dict]:
    """One finding per harness for a session started at `workspace`.

    level: ok, over-target (advice only), partial (something present is not
    counted, so the size is a floor) or over-limit (text is cut or dropped).
    """
    findings = []
    for harness, rule in rules.items():
        entries = resolve(harness, workspace, rules, top=top)
        limits = dict(rule["limits"])
        source = "the default"
        if "chain_bytes" in limits:
            limits["chain_bytes"], source = codex_budget(limits["chain_bytes"])
        total = sum(e["bytes"] for e in entries)
        missing = uncounted(harness, workspace, rules, entries)
        finding = {"harness": harness, "files": entries, "bytes": total, "uncounted": missing, "level": "ok", "detail": ""}
        if not entries:
            finding["detail"] = "loads no primer file here"
        elif "chain_bytes" in limits and total > limits["chain_bytes"]:
            finding["level"] = "over-limit"
            finding["detail"] = (
                f"{total:,} bytes across {len(entries)} file(s); the chain shares {limits['chain_bytes']:,} bytes "
                f"({source}), so the end of the last file is cut and any file after it is dropped. "
                "Move reference text out of the primer into a file it links to"
            )
        elif "file_bytes" in limits and any(e["bytes"] > limits["file_bytes"] for e in entries):
            worst = max(entries, key=lambda e: e["bytes"])
            finding["level"] = "over-limit"
            finding["detail"] = (
                f"{Path(worst['path']).name} is {worst['bytes']:,} bytes; the documented cut is at "
                f"{limits['file_bytes']:,} bytes per file. Move reference text out of the primer into a file it links to"
            )
        elif "target_lines_per_file" in limits and any(e["lines"] > limits["target_lines_per_file"] for e in entries):
            worst = max(entries, key=lambda e: e["lines"])
            finding["level"] = "over-target"
            finding["detail"] = (
                f"{Path(worst['path']).name} loads {worst['lines']} lines; the documented target is under "
                f"{limits['target_lines_per_file']} per file, and longer files are followed less closely"
            )
        else:
            finding["detail"] = f"{total:,} bytes in {len(entries)} file(s)"
            if source != "the default":
                finding["detail"] += f"; the limit is {limits['chain_bytes']:,} bytes ({source})"
        if missing:
            if finding["level"] in ("ok", "over-target"):
                finding["level"] = "partial"
            finding["detail"] += f". Not counted: {'; '.join(missing)}. The harness may load more, so this size is a floor"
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
    for name in ("resolve", "check"):
        p = sub.add_parser(name)
        p.add_argument("--top", type=Path, help="stop a filesystem-root ancestor walk here")
        p.add_argument("--json", action="store_true")
    sub.choices["resolve"].add_argument("--harness", required=True)
    sub.choices["resolve"].add_argument("--cwd", type=Path, default=Path.cwd())
    sub.choices["check"].add_argument("--workspace", type=Path, default=Path.cwd())
    sub.choices["check"].add_argument("--strict", action="store_true",
                                      help="exit 1 when a harness would cut or drop text, 3 when a result is only partial")
    sub.choices["check"].add_argument("--doctor", action="store_true", help="one 'level<TAB>message' line per finding")
    sub.choices["check"].add_argument("--today", type=datetime.date.fromisoformat, default=datetime.date.today(),
                                      help=argparse.SUPPRESS)
    p = sub.add_parser("expand")
    p.add_argument("file", type=Path)
    p.add_argument("--require-import", metavar="NAME", help="exit 3 unless FILE imports NAME from its own folder")
    args = parser.parse_args(argv)
    chain = load_chain()
    rules = chain["harnesses"]

    try:
        if args.cmd == "expand":
            text, imported = expand(args.file, rules["claude-code"]["imports"]["max_depth"])
            wanted = (args.file.parent / args.require_import).resolve() if args.require_import else None
            if wanted and wanted not in {p.resolve() for p in imported}:
                return 3
            sys.stdout.write(text)
            return 0
        if args.cmd == "resolve":
            if args.harness not in rules:
                print(f"unknown harness {args.harness!r}; known: {', '.join(rules)}", file=sys.stderr)
                return 2
            entries = resolve(args.harness, args.cwd, rules, top=args.top)
            if args.json:
                print(json.dumps(entries, indent=2))
            else:
                for e in entries:
                    print(f"{e['bytes']:>8,} bytes  {e['lines']:>5} lines  {e['path']}")
            return 0
        findings = check(args.workspace.resolve(), rules, top=args.top)
    except OSError as exc:
        print(f"primer_budget: cannot read {exc.filename or 'a primer file'}: {exc.strerror or exc}", file=sys.stderr)
        return 2

    notice = stale_notice(chain, args.today)
    if args.json:
        print(json.dumps({"findings": findings, "stale": notice}, indent=2))
    else:
        for f in findings:
            line = f"{f['harness']}: {f['detail']}"
            print(f"{f['level']}\t{line}" if args.doctor else f"[{f['level']}] {line}")
        if notice:
            print(f"stale\t{notice}" if args.doctor else f"[stale] {notice}")
    if args.strict and any(f["level"] == "over-limit" for f in findings):
        return 1
    if args.strict and any(f["level"] == "partial" for f in findings):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
