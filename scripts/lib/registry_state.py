"""registry_state.py WORKSPACE: say what is at the rule registry's name, as the correct skill reads it.

The correct skill (correct.py registry_file) looks at <folder>/rules.yaml in each governance folder
in turn with stat(2): a missing entry (ENOENT, ENOTDIR) means look at the next folder, any other
error means the registry could not be looked for, and the first entry found is the registry. This
prints the same answer on one line, so bstack never re-derives it with shell tests:

  present <folder>/rules.yaml    a regular file (a link to one counts)
  notfile <folder>/rules.yaml    something else is at that name
  unknown <error>                a folder could not be looked into
  absent                         nothing at the name in any folder

The workspace is passed as an argument, so its bytes reach stat unchanged.
"""
import errno
import os
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from broomva_paths import REPO_DIR, REPO_LEGACY_DIR  # noqa: E402  (the generated path registry)

MISSING = (errno.ENOENT, errno.ENOTDIR)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: registry_state.py WORKSPACE", file=sys.stderr)
        return 2
    root = os.fsencode(argv[1])
    for folder in (REPO_DIR, REPO_LEGACY_DIR):
        name = f"{folder}/rules.yaml"
        try:
            found = os.stat(os.path.join(root, os.fsencode(name)))
        except OSError as exc:
            if exc.errno in MISSING:
                continue
            print(f"unknown {os.strerror(exc.errno or 0)} at {name}")
            return 0
        print(("present " if stat.S_ISREG(found.st_mode) else "notfile ") + name)
        return 0
    print("absent")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
