#!/usr/bin/env python3
"""session-loops-hook.py — record a session's crons on the loops/session stream (BRO-2932).

Loop layer P3 (spec: broomva/workspace docs/specs/2026-10-07-unified-loop-layer.html
§5). A Claude Code session cron lives only in the session's memory: when the
session dies the cron dies with it, and nothing on disk ever said it existed
(10-06: the coordinator's cron 42152ef6 vanished on a restart and ~30 h passed
before anyone noticed). This hook writes what the harness forgets to
<BROOMVA_HOME>/ledger/loops/session.jsonl, through the BRO-2909 writer, so
Maestro can judge ORPHANED and EXPIRING against it. The writer is
scripts/broomva_home.py, a byte-identical copy of broomva/workspace's (the
source commit and its sha256 are pinned in tests/session-loops-hook.test.sh):
importing the workspace checkout's copy would make every write depend on
which branch that checkout happens to be on.

Events (measured on Claude Code 2.1.280; payloads in tests/fixtures/session-loops/):

  PostToolUse CronCreate  tool_response.id         -> loop.session.cron_created (via CronCreate)
  PostToolUse CronDelete  tool_input.id            -> loop.session.cron_deleted (via CronDelete)
  Stop                    session_crons, every turn -> on change only:
                            a cron the cache lacks  -> loop.session.cron_created (via snapshot)
                            a cron gone from it     -> loop.session.cron_deleted (via snapshot:
                                                       expired, a one-shot that fired, or
                                                       deleted where no PostToolUse saw it)
                            then                    -> loop.session.snapshot
  UserPromptSubmit        prompt == a cron's prompt -> loop.run.started (a cron fire carries
                                                       no origin field; equality is the
                                                       correlation, §5)
  SessionEnd              reason                    -> loop.session.ended (only for a session
                                                       that ever had a cron)

The per-session cache (<BROOMVA_HOME>/cache/session-loops/<sid>.json) holds the
last snapshot's digest and the crons it listed. Most turns compare one digest
and write nothing: a session that never had a cron never creates a cache file.

Never a secret: a prompt is recorded as prompt_sha256 plus prompt_head (its
first 120 characters, "[redacted]" whole if the full prompt matches one of the
writer's secret patterns). Under a private-scope checkout (a root listed in the
workspace's `private_scope_roots` file, resolved through scripts/broomva_paths.py)
the record says scope: sri and prompt_head is omitted. The roots live in the
workspace, not here, so the public plugin ships no client paths (BRO-4316).
When the roots file exists but cannot be read, or git cannot say where a
checkout lives, the checkout counts as private for that call (fail closed).

Writes only into a BROOMVA_HOME that already exists: the hook never creates it,
so a machine that installed the plugin without the Broomva workspace gets no
files from it (BRO-4316).

Never blocks: every path exits 0, and an error is one line on stderr.

Run as `python3 -I`: the hook's cwd is the session's repository, and a json.py
committed there must not replace the standard library (BRO-2652).
"""

import json
import os
import re
import sys
import time

# hashlib and subprocess are imported where used: most calls (a Stop in a session
# that never had a cron) need neither, and they are a third of the import time.

STREAM = "loops/session"
CRON_LIFE_S = 7 * 24 * 3600  # CronCreate: "Recurring tasks auto-expire after 7 days"
PRUNE_AFTER_S = CRON_LIFE_S + 24 * 3600
PROMPT_HEAD = 120
# The hook's own deadline, under hooks.json's 5 s timeout. The writer's flock has
# no timeout and every session shares one stream lock, so a writer stuck holding
# it would otherwise hold every turn on the machine for the full 5 s.
DEADLINE_S = 3
# Session and cron ids become a file name and part of an envelope subject.
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
AGENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+=-]{0,127}")
# The workspace file that lists private-scope roots, by its paths.toml name. One
# root per line: "~" or "~/..." is HOME, any other relative path is relative to
# the workspace (BRO-4316).
SCOPE_ROOTS_NAME = "private_scope_roots"
# The answer when private roots may apply but cannot be read: fail closed.
UNKNOWN = object()
# git reads these from the environment ahead of -C.
GIT_ENV = (
    "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM",
)


def home_dir():
    """BROOMVA_HOME if set, else ~/.broomva: the writer's own rule.

    None for a relative BROOMVA_HOME, which the writer refuses: resolved here it
    would land the cache inside the session's repository (the hook's cwd).
    """
    raw = os.environ.get("BROOMVA_HOME", "")
    path = os.path.expanduser(raw) if raw else os.path.join(os.path.expanduser("~"), ".broomva")
    # A relative HOME is refused too: the default would follow the cwd.
    return path if os.path.isabs(path) else None


def cache_path(sid):
    return os.path.join(home_dir(), "cache", "session-loops", sid + ".json")


def load_cache(sid):
    try:
        with open(cache_path(sid), encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(cache, dict) or not isinstance(cache.get("crons"), dict):
        return None
    return cache


def save_cache(sid, cache):
    path = cache_path(sid)
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cache, f, sort_keys=True, separators=(",", ":"))
    os.replace(tmp, path)


def prune_caches(now):
    """Drop caches untouched for longer than a cron can live."""
    directory = os.path.dirname(cache_path("x"))
    try:
        names = os.listdir(directory)
    except OSError:
        return
    for name in names:
        path = os.path.join(directory, name)
        try:
            if now - os.stat(path).st_mtime > PRUNE_AFTER_S:
                os.unlink(path)
        except OSError:
            continue


def sha256(text):
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def workspace():
    """The workspace root as a string, None when this machine has none, or UNKNOWN.

    Order: the workspace env vars (BROOMVA_WORKSPACE, MAESTRO_WORKSPACE,
    BSTACK_WORKSPACE, through scripts/broomva_paths.py), else the `workspace:`
    key of ~/.bstack/config.yaml, else the default ~/broomva. A value that is
    set but cannot be resolved (relative, ~user, a home directory) is UNKNOWN:
    someone meant a workspace, so its private roots may apply (fail closed).
    """
    bp = load_paths()
    if bp is None:
        return UNKNOWN
    try:
        if any(os.environ.get(k) for k in bp.WORKSPACE_ENV):
            root = str(bp.workspace_root())
            return root if os.path.isdir(root) else UNKNOWN  # configured but gone: fail closed
        configured = configured_workspace(bp)
        if configured is UNKNOWN:
            return UNKNOWN
        if configured is not None:
            root = expand(bp, configured)
            if root is UNKNOWN or bp._is_home(bp.Path(root)):
                return UNKNOWN
            # A configured workspace that is gone is a misconfiguration, not "no
            # workspace": its roots may apply, so fail closed (BRO-4321 review).
            return root if os.path.isdir(root) else UNKNOWN
        root = bp.workspace_root()
    except ValueError:
        return UNKNOWN
    return str(root) if os.path.isdir(str(root)) else None


def read_input(path):
    """Read a file the scope decision depends on: exactly one of three answers.

    None    the file is absent (the path does not exist);
    UNKNOWN it may exist but cannot be trusted: a stat or read error, a decode
            error, or a NUL byte (no path or config value holds one);
    (lines, token) its lines and a fingerprint (path, mtime, size).
    Every reader of a scope input goes through here, so no branch can turn an
    unreadable input into "nothing private" (BRO-4316 rounds 1-3).
    """
    try:
        st = os.stat(path)
    except FileNotFoundError:
        # Absent, unless a dangling symlink is there: a link to an unmounted or
        # moved target is an input that cannot be read, not a missing one.
        return UNKNOWN if os.path.lexists(path) else None
    except (OSError, ValueError):
        return UNKNOWN
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, ValueError):
        return UNKNOWN
    if "\x00" in text:
        return UNKNOWN
    return text.splitlines(), "%s:%d:%d" % (path, st.st_mtime_ns, st.st_size)


def expand(bp, value, base=None):
    """An absolute path for a configured value, or UNKNOWN.

    "~" and "~/..." go through the path reader's home (an empty HOME falls back to
    the account's home, never "/"); "~user" is refused as the reader refuses it; a
    relative value is joined to base, or refused without one.
    """
    try:
        path = bp._expand(value)
    except ValueError:
        return UNKNOWN
    if not path.is_absolute():
        if base is None:
            return UNKNOWN
        path = os.path.join(base, str(path))
    return os.path.normpath(str(path))



def configured_workspace(bp):
    """The last `workspace:` value in ~/.bstack/config.yaml, read as YAML reads it.

    The value is the rest of the line: surrounding quotes are dropped, a `#` that
    follows whitespace starts a comment, and spaces inside the path are kept
    (bstack-config set writes the value verbatim, spaces included). An empty value
    is unset. None when there is no config file or no value; UNKNOWN when the file
    may exist but cannot be read (a relative BSTACK_STATE_DIR, an unreadable or
    undecodable file) or the line is malformed (an unterminated quote, or text after
    the closing quote that is not a comment).
    """
    state = expand(bp, os.environ.get("BSTACK_STATE_DIR") or "~/.bstack")
    if state is UNKNOWN:
        return UNKNOWN
    read = read_input(os.path.join(state, "config.yaml"))
    if read is None or read is UNKNOWN:
        return read
    lines = read[0]
    found = None
    for line in lines:  # the last workspace: line wins, as for bstack-config get
        if not line.startswith("workspace:"):
            continue
        value = line[len("workspace:"):].strip()
        if value[:1] in ("'", '"'):
            end = value.find(value[0], 1)
            tail = value[end + 1:] if end > 0 else None
            rest = tail.strip() if tail is not None else None
            # Only a comment may follow the closing quote, and YAML starts one only
            # after whitespace: '"/ws"#x' is malformed, not "/ws" plus a comment.
            if rest is None or (rest and not (rest.startswith("#") and tail[:1].isspace())):
                found = UNKNOWN
                continue
            value = value[1:end]
        else:
            value = "" if value.startswith("#") else re.sub(r"\s+#.*$", "", value).strip()
        found = value or None
    return found


def load_module(name):
    """A bundled script module, imported by absolute path (never via sys.path), or None."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "scripts", name + ".py")
    if not os.path.isfile(path):
        return None
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_writer():
    """The bundled BRO-2909 writer, or None."""
    return load_module("broomva_home")


_PATHS = []


def load_paths():
    """The bundled path reader (scripts/broomva_paths.py, generated from paths.toml), or None."""
    if not _PATHS:
        try:
            _PATHS.append(load_module("broomva_paths"))
        except Exception:
            _PATHS.append(None)
    return _PATHS[0]


def scope_roots(ws):
    """(roots, token) for the workspace's private-scope roots file.

    roots is a list of absolute paths, or UNKNOWN when the file exists but cannot
    be read or holds a line this reader cannot place. token fingerprints the
    file (path, mtime, size) so a cached answer is dropped when it changes; it is
    None when nothing was read, and then no answer is cached.
    """
    if ws is None:
        return [], None
    if ws is UNKNOWN:
        return UNKNOWN, None
    bp = load_paths()
    try:
        path = str(bp.repo_path(SCOPE_ROOTS_NAME, ws))
    except (ValueError, OSError):
        return UNKNOWN, None
    read = read_input(path)
    if read is None:
        return [], None
    if read is UNKNOWN:
        return UNKNOWN, None
    lines, token = read
    roots = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if re.search(r"\s#", line):
            # A comment after a root, or a path that contains " #"? Either reading
            # can make a private checkout public, so neither is guessed.
            return UNKNOWN, None
        root = expand(bp, line, base=ws)
        if root is UNKNOWN or bp._is_home(bp.Path(root)):
            return UNKNOWN, None
        roots.append(root)
    return roots, token


def in_sri(cwd, ws, scoped=None):
    """(whether cwd is a private-scope checkout, cache token or None).

    Fails closed: when the roots cannot be known (an unreadable file, a workspace
    that is set but unresolvable) or git cannot say where a checkout lives, the
    cwd counts as private for this call only (token None), so a prompt head is
    withheld rather than leaked.
    """
    if not cwd:
        return False, None
    roots, token = scoped if scoped is not None else scope_roots(ws)
    if roots is UNKNOWN:
        return True, None
    if not roots:
        return False, None
    roots = roots + [os.path.realpath(r) for r in roots]

    def under(path):
        path = os.path.normpath(path)
        return any(path == r or path.startswith(r.rstrip(os.sep) + os.sep) for r in roots)

    if under(cwd) or under(os.path.realpath(cwd)):
        return True, token
    # A worktree can live anywhere; its common dir points back at the main checkout.
    if not os.path.isdir(cwd):
        return False, token
    import subprocess

    try:
        p = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--git-common-dir"],
            capture_output=True, text=True, timeout=2,
            env=dict({k: v for k, v in os.environ.items() if k not in GIT_ENV and k != "LANGUAGE"},
                     LC_ALL="C"),
        )
    except Exception:
        return True, None
    if p.returncode != 0:
        if "not a git repository" in p.stderr:
            return False, token  # not a git checkout, so not a worktree of one
        return True, None  # dubious ownership, a broken shim: cannot rule it out
    g = p.stdout.strip()
    if not g:
        return True, None
    if not os.path.isabs(g):
        g = os.path.join(cwd, g)
    main = os.path.dirname(os.path.normpath(g))
    return under(main) or under(os.path.dirname(os.path.realpath(g))), token


def cron_view(cron):
    """The recorded shape of one session_crons entry, or None if it is malformed."""
    if not isinstance(cron, dict):
        return None
    cid = cron.get("id")
    if not isinstance(cid, str) or not ID_RE.fullmatch(cid):
        return None
    prompt = cron.get("prompt") if isinstance(cron.get("prompt"), str) else ""
    schedule = cron.get("schedule") if isinstance(cron.get("schedule"), str) else ""
    return {
        "id": cid,
        "schedule": schedule,
        "recurring": bool(cron.get("recurring")),
        "prompt_sha256": sha256(prompt),
        "_prompt": prompt,  # in memory only: never cached, never written whole
    }


def digest(views):
    rows = sorted((v["id"], v["schedule"], v["recurring"], v["prompt_sha256"]) for v in views)
    return sha256(json.dumps(rows, separators=(",", ":")))


class Session:
    """One hook call: the payload, the session's cache, and a lazy writer."""

    def __init__(self, payload, sid, cache):
        self.payload = payload
        self.sid = sid
        self.cache = cache
        self._writer = None
        self._sri = None
        agent = os.environ.get("PASEO_AGENT_ID", "")
        self.agent = agent if AGENT_RE.fullmatch(agent) else None
        try:
            self.pid = int(os.environ.get("CLAUDE_PID", ""))
        except ValueError:
            self.pid = None
        cwd = payload.get("cwd")
        self.cwd = cwd if isinstance(cwd, str) else None

    def start_cache(self):
        if self.cache is None:
            self.cache = {"crons": {}, "digest": None}
        return self.cache

    def writer(self):
        if self._writer is None:
            self._writer = load_writer() or False
        return self._writer or None

    def sri(self):
        # Kept per cwd in the cache: the git lookup costs ~10 ms, and a session's
        # cwd rarely changes.
        # The answer is kept only with the roots file's fingerprint: a roots file
        # added, edited or removed since then drops it (BRO-4316).
        if self._sri is None:
            ws = workspace()
            known = (self.cache or {}).get("sri")
            known = known if isinstance(known, dict) else {}
            scoped = scope_roots(ws) if self.cwd else ([], None)
            token = scoped[1]
            if (token is not None and known.get("cwd") == self.cwd and known.get("roots") == token
                    and isinstance(known.get("private"), bool)):
                self._sri = known["private"]
            else:
                self._sri, token = in_sri(self.cwd, ws, scoped)
                if self.cache is not None:
                    if token is not None and self.cwd:
                        self.cache["sri"] = {"cwd": self.cwd, "roots": token, "private": self._sri}
                    else:
                        self.cache.pop("sri", None)
        return self._sri

    def cron_data(self, view, prompt):
        data = {
            "cron": view.get("schedule", ""),
            "recurring": bool(view.get("recurring")),
            "prompt_sha256": view["prompt_sha256"],
        }
        if self.sri():
            data["scope"] = "sri"
        elif self.writer().secret_match(prompt):
            # Matched on the whole prompt, not the head: a secret cut at the
            # 120th character no longer matches its own pattern.
            data["prompt_head"] = "[redacted]"
        else:
            data["prompt_head"] = prompt[:PROMPT_HEAD]
        return data

    def emit(self, type_, subject, data, cause=None):
        writer = self.writer()
        data = dict(data)
        data["pid"] = self.pid
        data["cwd"] = self.cwd
        refs = {"session": "session:" + self.sid}
        if self.agent:
            refs["agent"] = "agent:" + self.agent
        actor = "agent:" + self.agent if self.agent else "hook:session-loops"
        return writer.append(STREAM, type_, subject, data, actor=actor, refs=refs, cause=cause)["id"]

    def subject(self, cid):
        return "loop:cc/%s/%s" % (self.sid, cid)


def on_stop(s):
    crons = s.payload.get("session_crons")
    if not isinstance(crons, list):
        return  # not a harness that reports crons
    views = [v for v in (cron_view(c) for c in crons) if v]
    if s.cache is None and not views:
        return  # the common case: no crons, never had any
    new_digest = digest(views)
    if s.cache is not None and s.cache.get("digest") == new_digest:
        return
    if s.writer() is None:
        return
    # No snapshot of this session was ever recorded (no cache, or only a
    # PostToolUse's): a cron found now may predate the hook.
    first = s.cache is None or s.cache.get("digest") is None
    cache = s.start_cache()
    known = cache["crons"]
    live = {v["id"]: v for v in views}
    now = time.time()
    for cid, view in sorted(live.items()):
        if cid in known:
            continue
        if not view["recurring"]:
            # A one-shot (ScheduleWakeup's, every turn of a self-paced /loop):
            # the snapshot lists it and its fire is still correlated, but its
            # own created/deleted pair would be three fsync'd writes per turn
            # for a loop ORPHANED and EXPIRING never judge.
            known[cid] = {k: view[k] for k in ("schedule", "recurring", "prompt_sha256")}
            known[cid].update(created_event=None, seen_at=now)
            continue
        data = s.cron_data(view, view["_prompt"])
        data["via"] = "snapshot"
        if first:
            # No earlier turn of this session was seen: the cron may predate the
            # hook, so the time of this record is only a bound (§4 EXPIRING).
            data["created_at_lower_bound"] = True
        event = s.emit("loop.session.cron_created", s.subject(cid), data)
        known[cid] = {k: view[k] for k in ("schedule", "recurring", "prompt_sha256")}
        known[cid].update(created_event=event, seen_at=now)
    for cid in sorted(set(known) - set(live)):
        gone = known[cid]
        if not gone.get("recurring") and not gone.get("created_event"):
            del known[cid]  # a one-shot that fired: recorded by the snapshot alone
            continue
        s.emit("loop.session.cron_deleted", s.subject(cid),
               {"via": "snapshot", "recurring": bool(gone.get("recurring")),
                "prompt_sha256": gone.get("prompt_sha256", "")},
               cause=gone.get("created_event"))
        del known[cid]
    for cid, view in live.items():  # a schedule or prompt edited in place
        known[cid].update(schedule=view["schedule"], recurring=view["recurring"],
                          prompt_sha256=view["prompt_sha256"])
    s.emit("loop.session.snapshot", "session:" + s.sid, {
        "crons": [dict(s.cron_data(v, v["_prompt"]), id=v["id"]) for _, v in sorted(live.items())],
        "count": len(live),
    })
    cache["digest"] = new_digest


def on_tool(s):
    tool = s.payload.get("tool_name")
    ti = s.payload.get("tool_input") if isinstance(s.payload.get("tool_input"), dict) else {}
    tr = s.payload.get("tool_response") if isinstance(s.payload.get("tool_response"), dict) else {}
    if tool == "CronCreate":
        view = cron_view({"id": tr.get("id"), "schedule": ti.get("cron"),
                          "recurring": tr.get("recurring", ti.get("recurring")),
                          "prompt": ti.get("prompt")})
        if view is None or s.writer() is None:
            return
        cache = s.start_cache()
        if view["id"] in cache["crons"]:
            return
        data = s.cron_data(view, view["_prompt"])
        data["via"] = "CronCreate"
        event = s.emit("loop.session.cron_created", s.subject(view["id"]), data)
        cache["crons"][view["id"]] = {"schedule": view["schedule"], "recurring": view["recurring"],
                                      "prompt_sha256": view["prompt_sha256"],
                                      "created_event": event, "seen_at": time.time()}
        return
    if tool == "CronDelete":
        cid = ti.get("id") or tr.get("id")
        if not isinstance(cid, str) or not ID_RE.fullmatch(cid) or s.writer() is None:
            return
        # A cron the hook never saw (it predates the hook) is still worth the record.
        cache = s.start_cache()
        known = cache["crons"].get(cid, {})
        s.emit("loop.session.cron_deleted", s.subject(cid),
               {"via": "CronDelete", "recurring": bool(known.get("recurring")),
                "prompt_sha256": known.get("prompt_sha256", "")},
               cause=known.get("created_event"))
        cache["crons"].pop(cid, None)


def on_prompt(s):
    cache = s.cache
    if not cache or not cache["crons"]:
        return
    prompt = s.payload.get("prompt")
    if not isinstance(prompt, str) or not prompt:
        return
    digest_ = sha256(prompt)
    hits = sorted(cid for cid, c in cache["crons"].items() if c.get("prompt_sha256") == digest_)
    if not hits or s.writer() is None:
        return
    cid = hits[0]
    known = cache["crons"][cid]
    data = s.cron_data(dict(known), prompt)
    if len(hits) > 1:
        data["candidates"] = hits  # two crons share the prompt: the fire is one of them
    s.emit("loop.run.started", s.subject(cid), data, cause=known.get("created_event"))


def on_end(s):
    # main() only calls this when the cache file exists; an unreadable one still
    # means the session had a cron, so the end is recorded with crons unknown.
    if s.writer() is None:
        return
    reason = s.payload.get("reason")
    s.emit("loop.session.ended", "session:" + s.sid, {
        "reason": reason if isinstance(reason, str) else None,
        "crons": sorted(s.cache["crons"]) if s.cache else None,
    })
    s.cache = None
    try:
        os.unlink(cache_path(s.sid))
    except OSError:
        pass
    prune_caches(time.time())


HANDLERS = {"Stop": on_stop, "PostToolUse": on_tool, "UserPromptSubmit": on_prompt, "SessionEnd": on_end}


def main():
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return
    if not isinstance(payload, dict):
        return
    handler = HANDLERS.get(payload.get("hook_event_name"))
    sid = payload.get("session_id")
    if handler is None or not isinstance(sid, str) or not ID_RE.fullmatch(sid):
        return
    home = home_dir()
    if home is None or not os.path.isdir(home):
        return  # no Broomva home on this machine: the plugin writes nothing
    # The cheapest exit first: a prompt or a tool call in a session with no cache.
    if handler is on_prompt or handler is on_end:
        if not os.path.exists(cache_path(sid)):
            return
    s = Session(payload, sid, load_cache(sid))
    before = json.dumps(s.cache, sort_keys=True)
    try:
        handler(s)
    finally:
        # Handlers record each written event in s.cache as they go, so saving it
        # even after a later write failed keeps the next turn from writing the
        # same event twice.
        if s.cache is not None and json.dumps(s.cache, sort_keys=True) != before:
            save_cache(sid, s.cache)


class Deadline(Exception):
    pass


def _hard_exit(signum, frame):
    os._exit(0)


def _deadline(signum, frame):
    # Raise, not exit: main()'s finally then saves the cache, so an event written
    # before the deadline is not written again next turn. A second alarm is the
    # backstop in case saving itself hangs.
    import signal

    signal.signal(signal.SIGALRM, _hard_exit)
    signal.alarm(1)
    raise Deadline("gave up after %d s (stream lock held?)" % DEADLINE_S)


if __name__ == "__main__":
    try:
        import signal

        signal.signal(signal.SIGALRM, _deadline)
        signal.alarm(DEADLINE_S)
        main()
    except BaseException as exc:  # never break a session, whatever happened
        if not isinstance(exc, SystemExit) or exc.code not in (0, None):
            try:
                sys.stderr.write("session-loops-hook: %s: %s\n" % (type(exc).__name__, exc))
            except Exception:
                pass
    os._exit(0)
