#!/usr/bin/env python3
"""Which primer files an agent harness loads at session start, and whether they fit.

A primer (AGENTS.md, CLAUDE.md, GEMINI.md) is injected into every session, so it
has a budget. The harnesses disagree on which files they load and on how much
they keep; references/primer-chain.json records the rules and this script
replays them over a checkout.

    primer_budget.py resolve --harness codex --cwd DIR     the files, in load order
    primer_budget.py check [--workspace DIR] [--strict]    every harness, against its limits

`check` exits 1 only with --strict, and only when a harness would drop or cut
text: Codex's shared 32 KiB chain budget or Antigravity's per-file cap. Claude
Code's 200-line figure is a target, reported and never failed on.

Standard library only; run with `python3 -I`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

CHAIN = Path(__file__).resolve().parent.parent / "references" / "primer-chain.json"
IMPORT_LINE = re.compile(r"^@(\S+)\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")


def load_rules(path: Path = CHAIN) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["harnesses"]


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


def expand_imports(path: Path, max_depth: int, seen: frozenset = frozenset()) -> tuple[str, list[Path]]:
    """Text of `path` with `@file` lines replaced by that file's text, the way Claude Code loads it.

    Only a line that is nothing but `@path` counts, outside code fences. A cycle or
    a missing target leaves the line as written. Returns the text and the imported files.
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    if max_depth <= 0:
        return text, []
    out, imported, fenced = [], [], False
    for line in text.splitlines(keepends=True):
        if FENCE.match(line):
            fenced = not fenced
        match = None if fenced else IMPORT_LINE.match(line.rstrip("\n"))
        target = (path.parent / os.path.expanduser(match.group(1))) if match else None
        if target is None or not target.is_file() or target.resolve() in seen:
            out.append(line)
            continue
        body, nested = expand_imports(target, max_depth - 1, seen | {path.resolve(), target.resolve()})
        out.append(body if body.endswith("\n") else body + "\n")
        imported += [target, *nested]
    return "".join(out), imported


def resolve(harness: str, cwd: Path, rules: dict, home: Path | None = None, top: Path | None = None) -> list[dict]:
    """Primer files `harness` loads for a session started in `cwd`, in load order.

    Each entry: path, bytes and lines of what the file contributes (imports
    expanded for Claude Code), and `imports` when it pulled other files in.
    `top` bounds the ancestor walk of a filesystem-root harness, for tests.
    """
    rule = rules[harness]
    cwd = cwd.resolve()
    if rule["ancestors"] == "git-root":
        root = git_root(cwd)
        dirs = chain_dirs(cwd, root) if root else [cwd]
    else:
        dirs = chain_dirs(cwd, (top or Path(cwd.anchor)).resolve())
    depth = rule.get("imports", {}).get("max_depth", 0)
    entries, seen = [], set()

    def add(path: Path) -> None:
        real = path.resolve()
        if not path.is_file() or real in seen or path.stat().st_size == 0:
            return
        seen.add(real)
        text, imported = expand_imports(path, depth)
        entry = {"path": str(path), "bytes": len(text.encode("utf-8")), "lines": text.count("\n")}
        if imported:
            entry["imports"] = [str(p) for p in imported]
            seen.update(p.resolve() for p in imported)
        entries.append(entry)

    if home:
        user = [home / name for name in rule.get("user_files", [])]
        for path in user[:1] if harness == "codex" and user and user[0].is_file() else user:
            add(path)
    one_per_dir = harness == "codex"
    found_primary = False
    for folder in dirs:
        for name in rule["files"]:
            before = len(entries)
            add(folder / name)
            if len(entries) > before:
                found_primary = True
                if one_per_dir:
                    break
    if not found_primary:
        for folder in dirs:
            for name in rule.get("fallback_files", []):
                add(folder / name)
    return entries


def check(workspace: Path, rules: dict, home: Path | None = None, top: Path | None = None) -> list[dict]:
    """One finding per harness for a session started at `workspace`.

    level: ok, over-target (advice only) or over-limit (text is cut or dropped).
    """
    findings = []
    for harness, rule in rules.items():
        entries = resolve(harness, workspace, rules, home=home, top=top)
        limits = rule["limits"]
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
                f"{Path(worst['path']).name} is {worst['bytes']:,} bytes; each file is cut at "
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("resolve", "check"):
        p = sub.add_parser(name)
        p.add_argument("--home", type=Path, help="also count the harness's user-level file under this home")
        p.add_argument("--top", type=Path, help="stop a filesystem-root ancestor walk here")
        p.add_argument("--json", action="store_true")
    sub.choices["resolve"].add_argument("--harness", required=True)
    sub.choices["resolve"].add_argument("--cwd", type=Path, default=Path.cwd())
    sub.choices["check"].add_argument("--workspace", type=Path, default=Path.cwd())
    sub.choices["check"].add_argument("--strict", action="store_true", help="exit 1 when a harness would cut or drop text")
    sub.choices["check"].add_argument("--doctor", action="store_true", help="one 'level<TAB>message' line per harness")
    args = parser.parse_args(argv)
    rules = load_rules()

    if args.cmd == "resolve":
        if args.harness not in rules:
            print(f"unknown harness {args.harness!r}; known: {', '.join(rules)}", file=sys.stderr)
            return 2
        entries = resolve(args.harness, args.cwd, rules, home=args.home, top=args.top)
        if args.json:
            print(json.dumps(entries, indent=2))
        else:
            for e in entries:
                print(f"{e['bytes']:>8,} bytes  {e['lines']:>5} lines  {e['path']}")
        return 0

    findings = check(args.workspace.resolve(), rules, home=args.home, top=args.top)
    if args.json:
        print(json.dumps(findings, indent=2))
    else:
        for f in findings:
            line = f"{f['harness']}: {f['detail']}"
            print(f"{f['level']}\t{line}" if args.doctor else f"[{f['level']}] {line}")
    return 1 if args.strict and any(f["level"] == "over-limit" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
