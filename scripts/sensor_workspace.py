#!/usr/bin/env python3
"""sensor_workspace.py — which workspace the leverage sensors measure (BRO-4249).

One resolver for scripts/leverage-sensor.py and scripts/leverage-ship-sensor.py.
They load this file by path, as they load context_ledger.py: the hooks start
them with `python3 -I`, which leaves the script directory off sys.path.

The order is --workspace, then BSTACK_WORKSPACE / BROOMVA_WORKSPACE, then the
git top level, then the current directory when it is governed (holds the
caller's marker folder, the same test hooks/bstack-hook-guard.sh applies).

$HOME is never a workspace, however it is reached. ~/.broomva is the machine
state root, and a legacy state folder in $HOME is the defect doctor reports;
a session started in $HOME used to write there. The test is file identity
(os.path.samefile) against both $HOME and the password database's home, so a
symlink, a case-insensitive alias, or a redirected or unset $HOME does not hide
it. A path containing `..` is resolved physically, as the file system and the
hooks' `-ef` resolve it; abspath would collapse `link/..` lexically.

resolve() returns (workspace, why):
  (path, None)             a workspace
  (None, "none")           nothing named or found one
  (None, "home-implicit")  the git top level or current directory is $HOME
  (None, "home-explicit")  --workspace or the environment named $HOME
Callers refuse "home-explicit" always: the caller asked for $HOME by name.
"""
import os
import subprocess


def is_home(path):
    """True when `path` is the user's home directory, by file identity."""
    homes = [os.path.expanduser("~")]
    try:
        import pwd
        homes.append(pwd.getpwuid(os.getuid()).pw_dir)
    except Exception:
        pass
    for home in homes:
        try:
            if home and os.path.samefile(path, home):
                return True
        except OSError:
            pass
    return False


def _normalize(raw):
    if ".." in raw.replace("\\", "/").split("/"):
        return os.path.realpath(raw)
    return os.path.abspath(raw)


def resolve(arg, marker):
    raw = arg or os.environ.get("BSTACK_WORKSPACE") or os.environ.get("BROOMVA_WORKSPACE")
    if raw:
        cand = _normalize(raw)
        return (None, "home-explicit") if is_home(cand) else (cand, None)
    cand = None
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        cand = top or None
    except Exception:
        pass
    if cand is None:
        cwd = os.getcwd()
        if os.path.isdir(os.path.join(cwd, marker)):
            cand = cwd
    if cand is None:
        return None, "none"
    if is_home(cand):
        return None, "home-implicit"
    return cand, None
