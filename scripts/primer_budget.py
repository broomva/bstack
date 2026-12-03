#!/usr/bin/env python3
"""Which primer files an agent harness loads at session start, and whether they fit.

A primer (AGENTS.md, CLAUDE.md, GEMINI.md) is injected into every session, so it
has a budget. The harnesses disagree on which files they load and on how much
they keep; references/primer-chain.json records the rules and this script
replays them over a checkout.

    primer_budget.py resolve --harness codex --cwd DIR     the files, in load order
    primer_budget.py check [--workspace DIR] [--strict]    every harness, against its limits
    primer_budget.py expand FILE [--require-import NAME]   FILE as Claude Code loads it

`check` exits 1 only with --strict, and only when a harness would drop or cut
text: Codex's shared chain budget or Antigravity's per-file cap. Claude Code's
200-line figure is a target, reported and never failed on. Any command exits 2
when a primer file exists and cannot be read. `expand --require-import` exits 3
when FILE does not import NAME.

Only the checkout's own files are counted. A harness's user-level file belongs
to the machine's owner and is outside every checkout's budget; Codex's
config.toml is read (from $CODEX_HOME, else ~/.codex) because it changes the
budget itself.

This is a model of the harnesses, held to them by scripts/primer-chain-probe.sh.
references/primer-chain.md lists what it leaves out.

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
# Antigravity: only `@[label](path)` inlines a file; a bare `@file` is a mention.
AT_LINK = re.compile(r"@\[[^\]\n]*\]\(([^)\n]+)\)")
# Matched against the raw text, so the body keeps its bytes; a BOM and CRLF line
# endings are allowed around the fences.
FRONTMATTER = re.compile(r"\A\ufeff?---[ \t]*\r?\n(.*?\r?\n)?---[ \t]*(?:\r?\n|\Z)", re.S)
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


def frontmatter(text: str) -> tuple[str, str]:
    """(YAML frontmatter with LF line endings, body as written).

    The frontmatter is read for its keys, so its line endings are normalised; the
    body is counted, so it is returned byte for byte. "" when the file has none.
    """
    match = FRONTMATTER.match(text)
    if not match:
        return "", text
    return (match.group(1) or "").replace("\r\n", "\n"), text[match.end():]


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


def expand(path: Path, syntax: str | None, depth: int, seen: frozenset = frozenset()) -> tuple[str, list[Path]]:
    """Text of `path` with its imports inlined, and the files that were inlined.

    `syntax` is the harness's import form: "at-path" (Claude Code: `@path` in
    prose, outside code spans and fences), "at-link" (Antigravity:
    `@[label](path)`, the included file's frontmatter stripped) or None. A cycle,
    a missing target or the depth limit leaves the reference as written.
    """
    text = read(path)
    if syntax is None or depth <= 0:
        return text, []
    pattern = AT_PATH if syntax == "at-path" else AT_LINK
    seen = seen | {path.resolve()}
    imported: list[Path] = []

    def inline(match: re.Match) -> str:
        found = import_target(match.group(1), path.parent)
        if found is None or found[0].resolve() in seen:
            return match.group(0)
        target, trailing = found
        body, nested = expand(target, syntax, depth - 1, seen)
        if syntax == "at-link":
            body = frontmatter(body)[1]
        imported.extend([target, *nested])
        return body + trailing

    def outside_spans(line: str) -> str:
        parts, at = [], 0
        for span in CODE_SPAN.finditer(line):
            parts += [pattern.sub(inline, line[at:span.start()]), span.group(0)]
            at = span.end()
        return "".join(parts) + pattern.sub(inline, line[at:])

    lines = text.splitlines(keepends=True)
    out = [line if fenced else outside_spans(line) for line, fenced in zip(lines, fence_states(lines))]
    return "".join(out), imported


def rule_applies(path: Path, harness: str) -> bool:
    """Whether a file in a rules folder is loaded at session start.

    Claude Code loads a rule with no `paths:` frontmatter; Antigravity loads one
    whose frontmatter says `trigger: always_on` and discards one with no trigger.
    """
    head = frontmatter(read(path))[0]
    if harness == "claude-code":
        return not re.search(r"^paths[ \t]*:", head, re.M)
    return bool(re.search(r"""^trigger[ \t]*:[ \t]*["']?always_on["']?[ \t]*$""", head, re.M))


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def codex_config(home: Path | None = None) -> dict:
    """`project_doc_max_bytes` and `project_doc_fallback_filenames` from Codex's config.toml."""
    config = (home or codex_home()) / "config.toml"
    if not config.is_file():
        return {}
    try:
        import tomllib
        data = tomllib.loads(read(config))
    except Exception:  # an unparseable config changes nothing here; Codex reports it itself
        return {}
    return {k: data[k] for k in ("project_doc_max_bytes", "project_doc_fallback_filenames") if k in data}


def resolve(harness: str, cwd: Path, rules: dict, top: Path | None = None, codex: Path | None = None) -> list[dict]:
    """The checkout's primer files `harness` loads for a session started in `cwd`, in load order.

    Each entry: path, bytes and lines of what the file contributes (imports
    expanded), and `imports` when it pulled other files in. `top` bounds the
    ancestor walk of a filesystem-root harness, and `codex` names Codex's home
    folder; both are for tests.
    """
    rule = rules[harness]
    cwd = cwd.resolve()
    if rule["ancestors"] == "git-root":
        root = git_root(cwd)
        dirs = chain_dirs(cwd, root) if root else [cwd]
    else:
        dirs = chain_dirs(cwd, (top or Path(cwd.anchor)).resolve())
    imports = rule.get("imports") or {}
    syntax, depth = imports.get("syntax"), imports.get("max_depth", 0)
    entries, seen = [], set()

    def add(path: Path) -> bool:
        if not path.is_file() or path.resolve() in seen or path.stat().st_size == 0:
            return False
        seen.add(path.resolve())
        text, imported = expand(path, syntax, depth)
        entry = {"path": str(path), "bytes": size(text), "lines": text.count("\n")}
        if imported:
            entry["imports"] = [str(p) for p in imported]
            seen.update(p.resolve() for p in imported)
        entries.append(entry)
        return True

    def add_rules(folder: Path) -> None:
        if folder.is_dir():
            for path in sorted(folder.rglob("*.md")):
                if path.is_file() and rule_applies(path, harness):
                    add(path)

    names = list(rule["files"])
    if harness == "codex":
        names += [n for n in codex_config(codex).get("project_doc_fallback_filenames", []) if isinstance(n, str)]

    found_primary = False
    for folder in dirs:
        for name in names:
            if add(folder / name):
                found_primary = True
                if harness == "codex":  # at most one file per folder
                    break
        # Claude Code's docs name the project's own rules folder only; Antigravity's name every level.
        if harness != "claude-code" or folder == cwd:
            for name in rule.get("rule_dirs", []):
                add_rules(folder / name)
    if not found_primary:
        for folder in dirs:
            for name in rule.get("fallback_files", []):
                add(folder / name)
    return entries


def limits_for(harness: str, rules: dict, codex: Path | None = None) -> dict:
    limits = dict(rules[harness]["limits"])
    override = codex_config(codex).get("project_doc_max_bytes") if harness == "codex" else None
    if isinstance(override, int) and not isinstance(override, bool) and override > 0:
        limits["chain_bytes"] = override
    return limits


def check(workspace: Path, rules: dict, top: Path | None = None, codex: Path | None = None) -> list[dict]:
    """One finding per harness for a session started at `workspace`.

    level: ok, over-target (advice only) or over-limit (text is cut or dropped).
    """
    findings = []
    for harness in rules:
        entries = resolve(harness, workspace, rules, top=top, codex=codex)
        limits = limits_for(harness, rules, codex)
        total = sum(e["bytes"] for e in entries)
        finding = {"harness": harness, "files": entries, "bytes": total, "level": "ok", "detail": ""}
        if not entries:
            finding["detail"] = "loads no primer file here"
        elif "chain_bytes" in limits and total > limits["chain_bytes"]:
            finding["level"] = "over-limit"
            finding["detail"] = (
                f"{total:,} bytes across {len(entries)} file(s); the chain shares {limits['chain_bytes']:,} bytes, "
                "so the end of the last file is cut and any file after it is dropped. "
                "Move reference text out of the primer into a file it links to."
            )
        elif "file_bytes" in limits and any(e["bytes"] > limits["file_bytes"] for e in entries):
            worst = max(entries, key=lambda e: e["bytes"])
            finding["level"] = "over-limit"
            finding["detail"] = (
                f"{Path(worst['path']).name} is {worst['bytes']:,} bytes with its includes; each file is cut at "
                f"{limits['file_bytes']:,} bytes. Move reference text out of the primer into a file it links to."
            )
        elif "target_lines_per_file" in limits and any(e["lines"] > limits["target_lines_per_file"] for e in entries):
            worst = max(entries, key=lambda e: e["lines"])
            finding["level"] = "over-target"
            finding["detail"] = (
                f"{Path(worst['path']).name} loads {worst['lines']} lines; the documented target is under "
                f"{limits['target_lines_per_file']} per file, and longer files are followed less closely."
            )
        if finding["level"] == "ok" and entries:
            finding["detail"] = f"{total:,} bytes in {len(entries)} file(s)"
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
    sub.choices["check"].add_argument("--strict", action="store_true", help="exit 1 when a harness would cut or drop text")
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
            imports = rules["claude-code"]["imports"]
            text, imported = expand(args.file, imports["syntax"], imports["max_depth"])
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
    return 1 if args.strict and any(f["level"] == "over-limit" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
