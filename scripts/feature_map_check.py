#!/usr/bin/env -S python3 -I
"""Validate a project's feature map without third-party packages.

The accepted YAML subset is deliberately small and predictable:

    source_roots:
      - src
    features:
      accounts:
        paths:
          - src/accounts/**
        verify_cmd: python3 -m pytest tests/accounts
        surface: account API
        evidence_kind: tests

With --base or --diff-files, changed files under source_roots must match at
least one feature path. Every declared path glob must also match a file.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
from functools import lru_cache
from pathlib import Path, PurePosixPath
import re
import runpy
import subprocess
import sys


class FeatureMapError(ValueError):
    pass


def _scalar(value: str, line_no: int) -> str:
    value = value.strip()
    if value.startswith('"'):
        try:
            return json.loads(value)
        except ValueError as exc:
            raise FeatureMapError(f"line {line_no}: invalid quoted scalar") from exc
    if value.startswith("'"):
        if not re.fullmatch(r"'(?:[^']|'')*'", value):
            raise FeatureMapError(f"line {line_no}: invalid quoted scalar")
        return value[1:-1].replace("''", "'")
    value = re.split(r"(?:^|\s)#", value, maxsplit=1)[0].strip()
    if re.search(r":(?:\s|$)", value) or value.startswith(("[", "{", "&", "!", "- ", "|", ">")):
        raise FeatureMapError(f"line {line_no}: expected a scalar, quote complex values")
    # Quote numeric-looking strings so other YAML readers see the same type.
    if (value.lower() in {"null", "~", "false", "true", ".nan", ".inf", "+.inf", "-.inf"}
            or re.fullmatch(r"[+-]?(?:(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|0x[0-9A-Fa-f]+|0o[0-7]+)", value)):
        raise FeatureMapError(f"line {line_no}: expected a string")
    return value


def _path(value: str, line_no: int) -> str:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or "\x00" in value:
        raise FeatureMapError(f"line {line_no}: expected repository-relative path")
    return path.as_posix()


def parse_feature_map(text: str) -> tuple[list[str], dict[str, dict[str, object]]]:
    """Parse the documented, dependency-free YAML subset and reject unknown syntax."""
    roots: list[str] = []
    features: dict[str, dict[str, object]] = {}
    sections = set()
    section = ""
    feature = ""
    field = ""
    for line_no, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if raw[indent:].startswith("\t"):
            raise FeatureMapError(f"line {line_no}: tabs are not valid indentation")
        line = raw.strip()
        if indent == 0:
            if line not in ("source_roots:", "features:"):
                raise FeatureMapError(f"line {line_no}: expected source_roots: or features:")
            section = line[:-1]
            if section in sections:
                raise FeatureMapError(f"line {line_no}: duplicate section")
            sections.add(section)
            feature = field = ""
            continue
        if section == "source_roots":
            if indent != 2 or not line.startswith("- "):
                raise FeatureMapError(f"line {line_no}: expected a two-space source root item")
            root = _path(_scalar(line[2:], line_no), line_no)
            if any(c in root for c in "*?["):
                raise FeatureMapError(f"line {line_no}: roots must be literal directories")
            roots.append(root)
            continue
        if section != "features":
            raise FeatureMapError(f"line {line_no}: content outside a section")
        if indent == 2:
            match = re.fullmatch(r"([A-Za-z0-9_.-]+):", line)
            if not match:
                raise FeatureMapError(f"line {line_no}: expected a feature name followed by ':'")
            feature = match.group(1)
            if feature in features:
                raise FeatureMapError(f"line {line_no}: duplicate feature {feature!r}")
            features[feature] = {}
            field = ""
        elif indent == 4:
            if not feature:
                raise FeatureMapError(f"line {line_no}: feature field without a feature")
            match = re.fullmatch(r"(paths|verify_cmd|surface|evidence_kind):(?:\s+(.*))?", line)
            if not match:
                raise FeatureMapError(f"line {line_no}: unknown field or indentation")
            field, raw_value = match.group(1), match.group(2) or ""
            if field == "paths":
                if raw_value or field in features[feature]:
                    raise FeatureMapError(f"line {line_no}: paths must be a list")
                features[feature][field] = []
            else:
                if field in features[feature]:
                    raise FeatureMapError(f"line {line_no}: duplicate field {field!r}")
                if raw_value.startswith("*"):
                    raise FeatureMapError(f"line {line_no}: YAML aliases are unsupported")
                features[feature][field] = _scalar(raw_value, line_no)
        elif indent == 6 and field == "paths" and line.startswith("- "):
            pattern = _path(_scalar(line[2:], line_no), line_no)
            paths = features[feature]["paths"]
            assert isinstance(paths, list)
            paths.append(pattern)
        else:
            raise FeatureMapError(f"line {line_no}: invalid indentation or list item")
    if not roots:
        raise FeatureMapError("source_roots must declare at least one source root")
    if not features:
        raise FeatureMapError("features must declare at least one feature")
    return roots, features


def _matches(path: str, pattern: str) -> bool:
    """Match whole path segments. Only ** spans directories, including zero."""
    parts, tokens = path.split("/"), pattern.split("/")

    @lru_cache(None)
    def match(i: int, j: int) -> bool:
        if j == len(tokens):
            return i == len(parts)
        if tokens[j] == "**":
            return match(i, j + 1) or (i < len(parts) and match(i + 1, j))
        return i < len(parts) and fnmatch.fnmatchcase(parts[i], tokens[j]) and match(i + 1, j + 1)

    return match(0, 0)


def _files(root: Path):
    for directory, dirs, files in os.walk(root):
        if ".git" in dirs:
            dirs.remove(".git")
        for name in files:
            path = Path(directory) / name
            if not path.is_symlink() and path.is_file():
                yield path.relative_to(root).as_posix()


def validate(root: Path, map_path: Path, changed_files: list[str] | None = None) -> list[str]:
    errors: list[str] = []
    try:
        roots, features = parse_feature_map(map_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, FeatureMapError) as exc:
        return [f"cannot read feature map: {exc}"]

    patterns: set[str] = set()
    for name, feature in features.items():
        paths = feature.get("paths")
        if not isinstance(paths, list) or not paths:
            errors.append(f"feature {name!r} must declare at least one path glob")
            paths = []
        for required in ("verify_cmd", "surface", "evidence_kind"):
            value = feature.get(required)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"feature {name!r} is missing a non-blank {required}")
        for pattern in paths:
            if not isinstance(pattern, str):
                errors.append(f"feature {name!r} has a non-string path glob")
                continue
            patterns.add(pattern)

    # Stop walking as soon as each glob has a witness, even on large checkouts.
    pending = patterns.copy()
    for file in _files(root):
        pending = {pattern for pattern in pending if not _matches(file, pattern)}
        if not pending:
            break
    for pattern in sorted(pending):
        errors.append(f"path glob matches no files: {pattern}")

    for changed in changed_files or []:
        if not changed or PurePosixPath(changed).is_absolute() or ".." in PurePosixPath(changed).parts:
            errors.append(f"invalid changed path: {changed!r}")
            continue
        changed = PurePosixPath(changed).as_posix()
        if any(source_root == "." or changed == source_root or changed.startswith(source_root + "/") for source_root in roots):
            if not any(_matches(changed, pattern) for pattern in patterns):
                errors.append(f"changed source file maps to no feature: {changed}")
    return errors


def _changed_from_base(root: Path, base: str) -> list[str]:
    git = ["git", "-c", "diff.relative=false", "-C", str(root)]
    if re.fullmatch(r"0{40}|0{64}", base):
        command = ["ls-tree", "-r", "--name-only", "-z", "HEAD"]
    else:
        # Ownership applies to the resulting tree. A deleted feature no longer
        # has a live glob, and a move needs coverage at its destination.
        command = ["diff", "--name-only", "-z", "--no-renames", "--diff-filter=d", "--no-ext-diff",
                   "--no-textconv", "--end-of-options", f"{base}...HEAD", "--"]
    # Hooks can export repository paths that take precedence over git -C.
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE"):
        env.pop(key, None)
    proc = subprocess.run(
        git + command,
        env=env,
        capture_output=True,
        check=False,
    )
    if proc.returncode:
        raise FeatureMapError(os.fsdecode(proc.stderr).strip() or f"git diff failed with exit {proc.returncode}")
    return [os.fsdecode(line) for line in proc.stdout.split(b"\0") if line]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="project repository root (default: cwd)")
    parser.add_argument("--map", help="override the registered feature map path relative to --root")
    parser.add_argument("--base", help="compare changed paths from BASE...HEAD")
    parser.add_argument("--diff-files", nargs="+", help="explicit changed paths to check")
    args = parser.parse_args(argv)
    if args.base == "":
        parser.error("empty base")
    if args.base and args.diff_files:
        parser.error("--base and --diff-files are mutually exclusive")
    root = Path(args.root).resolve()
    try:
        if args.map:
            map_path = root / args.map
        else:
            reader = runpy.run_path(str(Path(__file__).with_name("broomva_paths.py")))
            # Bootstrap preserves existing readers. Supply the missing entry
            # in memory so older readers still resolve each file independently.
            reader["REPO"].setdefault("feature_map", ("feature-map.yaml", True, False))
            map_path = reader["repo_path"]("repo.feature_map", root)
        changed = _changed_from_base(root, args.base) if args.base else args.diff_files
    except (OSError, FeatureMapError) as exc:
        print(f"feature-map: {exc}", file=sys.stderr)
        return 2
    errors = validate(root, map_path, changed)
    if errors:
        for error in errors:
            print(f"feature-map: {error}", file=sys.stderr)
        return 1
    print("feature-map: valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
