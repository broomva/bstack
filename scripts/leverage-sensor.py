#!/usr/bin/env python3
"""
leverage-sensor.py — the sensor h of the bstack self-improvement loop.

Reads raw Claude Code session transcripts (facts the agent cannot fake) and
computes behavioral + outcome metrics tagged by RCS recursion level, compares
them to the reference r in .control/leverage-setpoints.yaml, and emits the error
e = r - h plus a per-level closure verdict.

This REPLACES the l0/l1 audit hooks, which read fields Claude Code never emits
(l0 latency_ms = 100% null; l1 tool_call_count = 100% zero). Every number here is
derived from transcript STRUCTURE (message.content[].type, tool_result.is_error),
never from the agent's own prose — so h ⟂ U (the sensor is causally independent
of the controller it grades).

Portability: the workspace and its Claude Code transcript directory are derived,
not hardcoded — so this runs in any bstack workspace, not just the origin one.

Outputs:
  stdout : human summary (default) | --json | --brief (SessionStart wire) | --closure
  append : <workspace>/.control/leverage-metrics.jsonl  (time series)
  write  : <workspace>/.control/leverage-state.json      (latest snapshot + errors)

Usage:
  leverage-sensor.py [--workspace DIR] [--transcripts GLOB] [--window N]
                     [--json|--brief|--closure] [--cached] [--throttle SEC] [--no-store]
"""
import argparse
import glob
import json
import math
import os
import re
import runpy
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HOME = os.path.expanduser("~")
_START = time.monotonic()
# The Stop hook kills this process at 25s. The context ledger must finish, and the
# record be stored, inside that, so its budget is what is left of this deadline.
LEDGER_DEADLINE_S = 20.0


def transcript_glob(workspace, arg=None):
    """Claude Code stores transcripts at ~/.claude/projects/<mangled-abspath>/*.jsonl
    where the workspace absolute path is mangled by replacing every non-alnum/underscore
    char with '-'. Derive it so the sensor is workspace-agnostic."""
    if arg:
        return arg
    env = os.environ.get("CLAUDE_TRANSCRIPTS")
    if env:
        return env
    # Claude Code replaces EVERY non-alphanumeric char (incl. '_' and '.') with
    # '-'. Verified against a real projects dir: /private/var/folders/g9/_dhv_...
    # is stored as -private-var-folders-g9--dhv-... — so '_' must be hyphenated
    # too. Keeping '_' silently mismatches any path with an underscore (e.g.
    # work/data_vault, build_dir) → 0 files → false "sensor DEAD" forever.
    mangled = re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(workspace))
    return os.path.join(HOME, ".claude", "projects", mangled, "*.jsonl")


# --- detection patterns (transcript facts, not self-report) -----------------
CONTINUE_RE = re.compile(
    r"^\s*(continue|proceed|go on|go ahead|keep going|keep it up|carry on|"
    r"resume|next|go|ship it|do it|yes[,. ]*(continue|proceed|go|please)?|"
    r"lgtm|approved?)\s*(please|pls|now|thanks?)?[.!\s]*$",
    re.IGNORECASE,
)
READ_BEFORE_EDIT_RE = re.compile(
    r"not been read|read (it|the file)( yet)? (first|before)|"
    r"must read the file before|read .* before (edit|writ)|"
    r"has been modified since|modified since (you |it was )?read",
    re.IGNORECASE,
)
NUDGE_RE = re.compile(
    r"\b(continue|proceed|go ahead|keep going|keep it up|carry on|resume|"
    r"go on|ship it|lgtm)\b",
    re.IGNORECASE,
)
# Knowledge consumption: a Skill(kg/checkit) call OR a direct Read/Grep/Glob of
# the entity store (the kg LLM-as-index thesis). Detecting only the skill name is
# a carrier-state false-0.0. Path fragments are configurable via setpoints.knowledge_paths.
DEFAULT_KG_READ = r"research/entities|research/notes|docs/knowledge-index|knowledge"
KG_SKILLS = {"kg", "checkit"}

# Shell-mediated reads. Every instrument that watches agent work keys on NAMED
# STRUCTURED TOOLS and is blind on the shell; this sensor was no exception, and a
# harness that tells its agent to prefer Bash over Read moves the whole population
# into the blind spot. Same class as the governance-side misses (bash defeats the
# write fence; the L3 governor cannot see a Bash-authored edit).
#
# The hard part is not FINDING the path, it is deciding the path was READ. m5 makes
# knowledge PRODUCTION conditional on CONSUMPTION, so a detector that fires on
# production inverts the control loop: `git add docs/research/knowledge-index.md`
# is the canonical last step of an authoring session, and scoring it as a read
# makes the "stop authoring" governor read greener the more you author. A first
# draft of this did exactly that -- 8 of 15 sessions it newly counted were writes,
# `ls`, or a CI script whose FILENAME contains "knowledge".
#
# So this is an ALLOWLIST of read verbs, not a denylist of write verbs. Enumerating
# write syntax over arbitrary program text does not converge (a downstream workspace
# closed three
# rounds of it and kept finding more); enumerating the handful of ways an agent
# spells "show me this file" does. The failure direction is therefore UNDER-count:
# `awk '/x/' $F`, a path in a variable, or `find -exec cat` are all missed. That is
# the correct direction for a floor that gates a destructive actuator -- a false
# 1.0 is worse than a false 0.0 here, because the actuator fires on low readings
# and the remedy for a high one is to do nothing.
_READ_VERBS = {"cat", "bat", "head", "tail", "sed", "less", "more", "view",
               "grep", "egrep", "fgrep", "rg", "ag", "nl", "wc", "diff", "md5sum"}
# `git` only in its read subcommands: `git show <ref>:<path>`, `git diff -- <path>`,
# `git log -- <path>`, `git cat-file`. `git add` is the write this exists to exclude.
_GIT_READ_SUBS = {"show", "diff", "log", "cat-file", "blame"}
_SEGMENT_SPLIT_RE = re.compile(r"(?:\|\||&&|[;|\n])")
_HEREDOC_RE = re.compile(r"<<-?\s*['\"]?\w+['\"]?[\s\S]*", re.MULTILINE)
_REDIRECT_RE = re.compile(r"\d?>>?\s*\S+")
_STRIP_QUOTES_RE = re.compile(r"^['\"]|['\"]$")


def _segment_read_targets(seg):
    """Path-ish arguments of ONE command segment, if that segment is a read."""
    # A heredoc body is authored prose, not a target list -- a brief that merely
    # NAMES the catalog is not a read of it. Drop the body and everything after.
    seg = _HEREDOC_RE.sub(" ", seg)
    # `cmd > path` writes to path even when cmd is a read verb (`cat a > b`).
    seg = _REDIRECT_RE.sub(" ", seg)
    words = [w for w in seg.split() if w]
    if not words:
        return []
    verb = os.path.basename(words[0])
    if verb == "sudo" and len(words) > 1:
        words = words[1:]
        verb = os.path.basename(words[0])
    if verb == "git":
        subs = [w for w in words[1:] if not w.startswith("-")]
        if not subs or subs[0] not in _GIT_READ_SUBS:
            return []
        # `git cat-file -e/-t/-s` asks whether an object exists, or its type or size;
        # it prints no content. Counting it scored "did my PR land?" as a KG read.
        if subs[0] == "cat-file" and {"-e", "-t", "-s"} & set(words):
            return []
    elif verb not in _READ_VERBS:
        return []
    # `sed -i` rewrites the file in place: a write, not a read (`-i`, `-i.bak`,
    # `-ni`, `--in-place`). The bundled-flag test is sed-only; `grep -i` is a read.
    if verb == "sed" and any(w == "--in-place" or w.startswith("--in-place=") or
                             (w.startswith("-") and not w.startswith("--") and "i" in w[1:])
                             for w in words[1:]):
        return []
    # Quotes are stripped from ARGUMENTS here rather than deleted from the command:
    # for a read verb, `cat "docs/research/entities/x.md"` is an ordinary read, and
    # the earlier draft dropped it. The search-term risk the quote rule guarded
    # against is already gone -- a `grep PATTERN path` pattern is only counted when
    # it is itself a knowledge path, and grep's own target is the path that follows.
    return [_STRIP_QUOTES_RE.sub("", _STRIP_QUOTES_RE.sub("", w))
            for w in words[1:] if "/" in w]


def bash_read_targets(cmd):
    """Read targets of a shell command: allowlisted verbs only, writes excluded."""
    out = []
    for seg in _SEGMENT_SPLIT_RE.split(cmd):
        out.extend(_segment_read_targets(seg))
    return out


PRODUCT_EDIT_RE = re.compile(r"/(apps|core|work|freelance|crm|packages|services)/", re.IGNORECASE)
META_EDIT_RE = re.compile(
    r"/(research|docs|\.control|\.claude|skills|scripts|bstack)/|"
    r"/(CLAUDE|AGENTS|METALAYER)\.md$|/Makefile$",
    re.IGNORECASE,
)
INJECTED_MARKERS = ("<command-", "<local-command", "system-reminder",
                    "Autonomous loop", "autonomous-loop", "caveat:")

# Fallback level map (used when a setpoint omits `level:`). RCS recursion levels:
# L0 external plant (tool), L1 agent internal (reflex), L2 meta-control, L3 governance.
DEFAULT_LEVELS = {
    "m1": "L1", "m2": "L0", "m3": "L0", "m4": "L0", "m5": "L2", "m6": "L3",
    # context ledger (shadow): what injected context costs and whether it is used --
    # knowledge routing, so the same level as m5.
    "cl1": "L2", "cl2": "L2", "cl3": "L2",
    # BRO-3955: m7 is the L3 outward floor; w1-w3 measure how long agents wait on
    # the human, the loop between person and agent, so L1 beside m1's nudges.
    "m7": "L3", "w1": "L1", "w2": "L1", "w3": "L1",
}


MAX_WARNING_CHARS = 200      # per message
MAX_WARNINGS = 20            # total, per run
MAX_ACTUATOR_CHARS = 300     # a policy string rendered into the brief and stored
DEGRADED_SETPOINTS = {"window_days": 7, "metrics": []}


def _clip(text, limit):
    """Bound a policy-authored string that will be rendered or stored."""
    t = str(text)
    return t if len(t) <= limit else t[:limit] + f"… (+{len(t) - limit} chars)"


def _warn(bucket, msg):
    """Record a policy degradation AND print it.

    stderr alone is not enough: knowledge-wakeup-hook.sh runs the sensor as
    `... --brief --cached --no-store 2>/dev/null`, so every warning here is discarded
    and the brief then presents ordinary-looking grading computed from a policy that
    was silently altered. Degradations must reach the SAME channel as the grading they
    affect. (BRO-2168)"""
    # Byte-cap BEFORE emitting anywhere. The message embeds the OFFENDING VALUE, so
    # `window_days: "<100KB string>"` produces a 100KB message; truncating only on the
    # way into the bucket still dumped the full value to stderr (100,024 chars measured).
    # Capping the warning COUNT never addressed this at all.
    if len(msg) > MAX_WARNING_CHARS:
        msg = msg[:MAX_WARNING_CHARS] + f"… (+{len(msg) - MAX_WARNING_CHARS} chars)"
    # TOTAL cap as well as a per-message one. `metrics: [null, null, …]` with 10,000 rows
    # produced one warning each: ~909KB of stderr and a ~759KB stored record, every
    # message individually within the per-message cap. Bounding one axis does not bound
    # the product of two.
    if len(bucket) >= MAX_WARNINGS:
        if len(bucket) == MAX_WARNINGS:
            over = f"further policy warnings suppressed (>{MAX_WARNINGS} this run)"
            print(f"[leverage-sensor] WARN {over}", file=sys.stderr)
            bucket.append(over)
        return
    print(f"[leverage-sensor] WARN {msg}", file=sys.stderr)
    bucket.append(msg)


def coerce_setpoints(raw, path="<setpoints>"):
    """Normalize whatever YAML produced into the shape the rest of the file assumes.

    `yaml.safe_load` returns whatever the document says, and the document is
    hand-edited: a root list (`- id: m6`), a scalar, `metrics: [oops]`, or a metric
    entry with no `id` are all VALID YAML. Each one used to reach
    `{m["id"]: m for m in setpoints.get("metrics", [])}` and raise, which the
    SessionStart hook then swallows via `|| true` -- no brief, no error, no signal.

    Structural validity is checked ONCE here, on the only path that reads the file,
    rather than at each consumer. The cached path already refused a non-mapping policy
    (round 4); doing it only there was a one-site fix for a two-site defect.

    A malformed ENTRY is dropped with a warning while the rest of the policy stands,
    because one bad row should not disarm every other setpoint."""
    warnings = []
    if not isinstance(raw, dict):
        out = dict(DEGRADED_SETPOINTS)
        _warn(warnings, f"setpoints ({path}) is a {type(raw).__name__}, expected a mapping "
                        "— treating as empty")
        out["_warnings"] = warnings
        return out
    metrics = raw.get("metrics")
    if metrics is None:
        metrics = []
    elif not isinstance(metrics, list):
        _warn(warnings, f"setpoints.metrics is a {type(metrics).__name__}, expected a list "
                        "— treating as empty")
        metrics = []
    clean, seen = [], set()
    for i, m in enumerate(metrics):
        if not isinstance(m, dict):
            _warn(warnings, f"setpoints.metrics[{i}] is a {type(m).__name__}, expected a "
                            "mapping — skipped")
            continue
        mid = m.get("id")
        if not isinstance(mid, str) or not mid.strip():
            _warn(warnings, f"setpoints.metrics[{i}] has no usable id — skipped")
            continue
        mid = mid.strip()
        if mid in seen:
            _warn(warnings, f"setpoints.metrics[{i}] duplicates id {mid!r} — later entry skipped")
            continue
        seen.add(mid)
        # Values are kept VERBATIM here. Bounding belongs at render/store, not at
        # coercion: clipping `status` truncated `shadow-pending-m7` into an unrecognized
        # value that then graded live (breaking this change's own reason for existing),
        # and clipping `knowledge_paths` silently rewrote an operational regex. A bound
        # that changes a DECISION is not a bound, it is a bug.
        entry = dict(m)
        entry["id"] = mid
        # `level` and `name` are used as a dict key and in f-strings respectively; a
        # list value makes the first raise `unhashable type`. Coerce to str rather than
        # drop the setpoint -- a mistyped label should not disarm a live threshold.
        for field in ("level", "name"):
            if field in entry and not isinstance(entry[field], str):
                if entry[field] is None:
                    del entry[field]
                else:
                    _warn(warnings, f"setpoints.metrics[{i}].{field} is a "
                                    f"{type(entry[field]).__name__}, expected a string — coerced")
                    entry[field] = str(entry[field])
        clean.append(entry)
    out = dict(raw)
    out["metrics"] = clean
    # Top-level scalars are read straight into arithmetic and into re.compile, so a
    # list, None, or string here raises far from the file that caused it.
    if "window_days" in out:
        wd = out.get("window_days")
        ok = False
        if isinstance(wd, (int, float)) and not isinstance(wd, bool):
            try:
                f_wd = float(wd)
                ok = math.isfinite(f_wd) and 0 < f_wd <= _MAX_WINDOW_DAYS
            except OverflowError:
                ok = False
        if not ok:
            try:
                wd_repr = _clip(repr(wd), 60)
            except Exception:
                wd_repr = f"<{type(wd).__name__}>"
            _warn(warnings, f"setpoints.window_days {wd_repr} is not a positive number "
                            f"<= {_MAX_WINDOW_DAYS} — using {DEGRADED_SETPOINTS['window_days']}")
            out["window_days"] = DEGRADED_SETPOINTS["window_days"]
    kp = out.get("knowledge_paths")
    if kp is not None and not isinstance(kp, str):
        _warn(warnings, f"setpoints.knowledge_paths is a {type(kp).__name__}, expected a "
                        "regex string — using the default")
        out.pop("knowledge_paths")
    out["_warnings"] = warnings
    return out


def _import_yaml():
    """PyYAML, imported without letting the caller's directories in (BRO-2652).

    The hooks start this file with `python3 -I`: no cwd, script dir, PYTHONPATH or
    user site-packages on sys.path, so a json.py or yaml.py in the session's repo
    cannot replace a module. -I also hides a PyYAML installed with `pip install
    --user`, so on ImportError the user site is APPENDED (never inserted first): the
    standard library and the interpreter's own site-packages still win. If PyYAML is
    still missing, ImportError propagates to load_setpoints, which reports it."""
    try:
        import yaml
        return yaml
    except ImportError:
        import site
        user_site = site.getusersitepackages()
        if isinstance(user_site, str) and os.path.isdir(user_site) and user_site not in sys.path:
            sys.path.append(user_site)
        import yaml
        return yaml


def load_setpoints(path):
    try:
        yaml = _import_yaml()
        with open(path) as f:
            return coerce_setpoints(yaml.safe_load(f), path)
    except Exception as e:
        out = dict(DEGRADED_SETPOINTS)
        # Route through _warn so an unreadable file reaches the BRIEF too, not only the
        # stderr the SessionStart hook discards.
        out["_warnings"] = []
        _warn(out["_warnings"], f"could not load setpoints ({path}): {e}")
        return out


def iter_lines(path):
    try:
        with open(path, "r", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except Exception:
                    continue
    except OSError:
        return


def user_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [it.get("text", "") for it in content
                 if isinstance(it, dict) and it.get("type") == "text"]
        return " ".join(p for p in parts if p)
    return ""


def is_nudge(text):
    t = text.strip()
    if not t or len(t) >= 80:
        return False
    if any(m.lower() in t.lower() for m in INJECTED_MARKERS):
        return False
    return bool(CONTINUE_RE.match(t) or NUDGE_RE.search(t))


def _mtime(path):
    """A file's mtime, or None when it vanished between the glob and the stat (a
    worktree janitor) or is a dangling link: that one file is skipped, not the list."""
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def window_files(glob_pat, window_days):
    """Transcript files touched within the window. Computed ONCE per run and handed to
    both analyze() and the context ledger: the live session's file is being appended
    while the sensor runs, so two globs could disagree about which sessions exist."""
    cutoff = time.time() - window_days * 86400
    return [f for f in glob.glob(glob_pat) if (_mtime(f) or 0) >= cutoff]


def subagent_globs(glob_pat):
    """Claude Code writes a subagent's transcript to <project>/<session-id>/subagents/,
    and a workflow's agents one level further down, so the session glob reaches
    neither."""
    root = os.path.dirname(glob_pat)
    # `agent-*` only: a workflow directory also holds its journal.jsonl, which records
    # the workflow's steps and is not an agent transcript.
    return (os.path.join(root, "*", "subagents", "*.jsonl"),
            os.path.join(root, "*", "subagents", "workflows", "*", "agent-*.jsonl"))


def analyze(glob_pat, window_days, kg_read_re, files=None):
    if files is None:
        files = window_files(glob_pat, window_days)

    sessions = continue_nudges = tool_results = tool_errors = 0
    read_before_edit = sandbox_bypass = edits = kg_sessions = 0
    meta_sessions = product_sessions = 0

    for path in files:
        sessions += 1
        used_kg = edited_product = edited_meta = False
        for obj in iter_lines(path):
            t = obj.get("type")
            if t == "assistant":
                for it in obj.get("message", {}).get("content", []):
                    if not isinstance(it, dict) or it.get("type") != "tool_use":
                        continue
                    name = it.get("name", "")
                    inp = it.get("input", {}) if isinstance(it.get("input"), dict) else {}
                    if name == "Bash" and inp.get("dangerouslyDisableSandbox"):
                        sandbox_bypass += 1
                    if name in ("Edit", "Write", "MultiEdit"):
                        edits += 1
                        fp = str(inp.get("file_path", ""))
                        if PRODUCT_EDIT_RE.search(fp):
                            edited_product = True
                        elif META_EDIT_RE.search(fp):
                            edited_meta = True
                    if name == "Skill" and str(inp.get("skill", "")).lower() in KG_SKILLS:
                        used_kg = True
                    elif name in ("Read", "Grep", "Glob"):
                        # Match ONLY path-bearing fields, never the whole stringified
                        # input — a Grep(pattern="knowledge", path="/unrelated/src") is a
                        # search FOR the word, not a read OF the entity store. The pattern
                        # is agent-authored free text (would break h ⟂ U); the path is
                        # structural. Glob's `pattern` IS its path expression, so include it.
                        if name == "Read":
                            kg_target = str(inp.get("file_path", ""))
                        elif name == "Grep":
                            kg_target = str(inp.get("path", ""))
                        else:  # Glob
                            kg_target = str(inp.get("pattern", "")) + " " + str(inp.get("path", ""))
                        kt = kg_target.lower()
                        if kg_read_re.search(kt) or "kg load" in kt:
                            used_kg = True
                    elif name == "Bash":
                        # A shell read of the entity store counts exactly as a Read
                        # of it would — but ONLY a read. See bash_read_targets above:
                        # allowlisted verbs, heredoc bodies and redirect targets
                        # removed, so a write to the store can never score as a read.
                        cmd = str(inp.get("command", "")).lower()
                        if any(kg_read_re.search(t) for t in bash_read_targets(cmd)):
                            used_kg = True
            elif t == "user":
                content = obj.get("message", {}).get("content")
                if isinstance(content, list):
                    for it in content:
                        if isinstance(it, dict) and it.get("type") == "tool_result":
                            tool_results += 1
                            if it.get("is_error"):
                                tool_errors += 1
                                body = it.get("content")
                                text = body if isinstance(body, str) else json.dumps(body)
                                if READ_BEFORE_EDIT_RE.search(text or ""):
                                    read_before_edit += 1
                txt = user_text(content)
                if txt:
                    if is_nudge(txt):
                        continue_nudges += 1
                    if "/kg load" in txt.lower() or "kg load" in txt.lower():
                        used_kg = True
        if used_kg:
            kg_sessions += 1
        if edited_product:
            product_sessions += 1
        elif edited_meta:
            meta_sessions += 1

    s = max(sessions, 1)
    working = meta_sessions + product_sessions
    metrics = {
        "m1_continue_nudges_per_session": round(continue_nudges / s, 3),
        "m2_tool_error_rate": round(tool_errors / max(tool_results, 1), 4),
        "m3_read_before_edit_rate": round(read_before_edit / max(edits, 1), 4),
        "m4_permission_bypass_per_session": round(sandbox_bypass / s, 3),
        "m5_kg_load_rate": round(kg_sessions / s, 4),
        "m6_meta_work_session_ratio": round(meta_sessions / working, 4) if working else None,
    }
    raw = {
        "sessions_analyzed": sessions, "continue_nudges": continue_nudges,
        "tool_results": tool_results, "tool_errors": tool_errors,
        "read_before_edit_errors": read_before_edit, "sandbox_bypasses": sandbox_bypass,
        "edits": edits, "kg_sessions": kg_sessions,
        "meta_sessions": meta_sessions, "product_sessions": product_sessions,
    }
    return metrics, raw


def _load_context_ledger():
    """scripts/context_ledger.py, loaded by FILE PATH. The hooks start this file with
    `python3 -I`, which keeps its directory off sys.path, so a plain import would fail;
    loading by path adds nothing to sys.path (the test_lock.py pattern, BRO-2652)."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "context_ledger.py")
    spec = importlib.util.spec_from_file_location("context_ledger", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def ledger_budget_s(default, start=None):
    """Seconds the ledger may run: its own cap, or what is left before LEDGER_DEADLINE_S
    counted from process start, whichever is smaller. m1-m6 run first, so a slow
    analyze() leaves the ledger less time rather than pushing the run past the hook."""
    elapsed = time.monotonic() - (_START if start is None else start)
    return max(0.0, min(default, LEDGER_DEADLINE_S - elapsed))


def context_ledger_block(files, kg_read_re, subagent_files=(), budget_s=None, start=None):
    """The `context_ledger` block: injected-context bytes by source, pointer
    follow-through and retrieval reflexes. SHADOW -- it never grades.

    A failure here must not take m1-m6 down with it, and must not look like a quiet
    reading either: it returns status "error" with the reason, which doctor §29 fails
    on. A block that is missing or all-null is how BRO-1696's dead sensor passed.

    The ledger shares m5's kg skill names and m5's shell-READ detector, so a fix to
    how the sensor reads a shell read reaches both (the ledger parses a command only
    to find `kg load` / `ctx board`). It stops itself at its time budget (the Stop hook
    allows 25s, and m1-m6 are already computed when the ledger starts), reporting
    `partial` rather than being killed. main() passes `start` (when this process began),
    so the budget is what is left of the hook's deadline; a caller that passes neither
    `start` nor `budget_s` gets the ledger's own cap, independent of process age."""
    vocab = {"kg_skills": KG_SKILLS, "shell_read_targets": bash_read_targets}
    try:
        mod = _load_context_ledger()
        if budget_s is not None:
            budget = budget_s
        elif start is not None:
            budget = ledger_budget_s(mod.DEFAULT_BUDGET_S, start)
        else:
            budget = mod.DEFAULT_BUDGET_S
        return mod.analyze_context(files, kg_read_re, vocab, iter_lines, subagent_files, budget)
    except Exception as e:
        return {"status": "error", "headline": {},
                "status_reason": _clip(f"{type(e).__name__}: {e}", MAX_WARNING_CHARS)}


_DEFAULT_SHIP_PRODUCT = r"/(apps|core|work|freelance|crm|packages|services)/"
_DEFAULT_SHIP_META = (
    r"/(research|docs|\.control|\.claude|skills|scripts|bstack)/|"
    r"/(CLAUDE|AGENTS|METALAYER)\.md$|/Makefile$"
)
_DEFAULT_DOOR_RECEIPTS = "~/.config/broomva/door/receipts.jsonl"
_DEFAULT_WAIT_CAP_MIN = 30.0
_CACHE_SCHEMA_VERSION = 2
_MAX_WINDOW_DAYS = 3650
_MAX_FUTURE_SKEW_SEC = 300


def _safe_window_days(val, default=7):
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        try:
            f = float(val)
        except OverflowError:
            return default
        if math.isfinite(f) and 0 < f <= _MAX_WINDOW_DAYS:
            return f if isinstance(val, float) else int(val)
    return default


def _safe_pos_float(val, default):
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        try:
            f = float(val)
        except OverflowError:
            return float(default)
        if math.isfinite(f) and f > 0:
            return f
    return float(default)


def _safe_nonneg_float(val, default):
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        try:
            f = float(val)
        except OverflowError:
            return float(default)
        if math.isfinite(f) and f >= 0:
            return f
    return float(default)


def _norm_str_set(vals):
    if not isinstance(vals, (list, tuple)):
        return []
    return sorted({str(v).strip().lower() for v in vals
                   if isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v).strip()})


def _norm_prefix_list(raw_val):
    if not isinstance(raw_val, (list, tuple)):
        return []
    out = set()
    for x in raw_val:
        if isinstance(x, (str, int, float)) and not isinstance(x, bool):
            s = str(x).strip().rstrip("/")
            if s:
                out.add(s)
    return sorted(out)


def _resolve_door_receipts(dr, workspace=None):
    dr_s = dr.strip() if isinstance(dr, str) else ""
    p = os.path.expanduser(dr_s or _DEFAULT_DOOR_RECEIPTS)
    if not os.path.isabs(p) and workspace:
        p = os.path.join(workspace, p)
    return os.path.normpath(os.path.abspath(p))


def _ship_config_sig(setpoints, window):
    ss = (setpoints.get("ship_signal") if isinstance(setpoints, dict) else None) or {}
    if not isinstance(ss, dict):
        ss = {}
    tw = ss.get("tier_weights") if isinstance(ss.get("tier_weights"), dict) else {}
    return {
        "schema_version": _CACHE_SCHEMA_VERSION,
        "window_days": float(_safe_window_days(window)),
        "repos": _norm_str_set(ss.get("repos")),
        "author_allowlist": _norm_str_set(ss.get("author_allowlist")),
        "product_paths": str(ss.get("product_paths") or _DEFAULT_SHIP_PRODUCT),
        "meta_paths": str(ss.get("meta_paths") or _DEFAULT_SHIP_META),
        "tier_weights": {
            "green": _safe_pos_float(tw.get("green"), 1.0),
            "ungated": _safe_nonneg_float(tw.get("ungated"), 0.5),
        },
    }


def _outward_config_sig(setpoints, window, workspace=None):
    fleet = (setpoints.get("fleet") if isinstance(setpoints, dict) else None) or {}
    if not isinstance(fleet, dict):
        fleet = {}
    return {
        "schema_version": _CACHE_SCHEMA_VERSION,
        "window_days": float(_safe_window_days(window)),
        "product_repos": _norm_str_set(fleet.get("product_repos")),
        "author_allowlist": _norm_str_set(fleet.get("author_allowlist")),
        "door_receipts": _resolve_door_receipts(fleet.get("door_receipts"), workspace=workspace),
    }


def _fleet_config_sig(setpoints, window):
    fleet = (setpoints.get("fleet") if isinstance(setpoints, dict) else None) or {}
    if not isinstance(fleet, dict):
        fleet = {}
    if "scratch_prefixes" in fleet:
        prefixes = _norm_prefix_list(fleet.get("scratch_prefixes"))
    else:
        prefixes = _norm_prefix_list(["/tmp", "/private/tmp"])
    return {
        "schema_version": _CACHE_SCHEMA_VERSION,
        "window_days": float(_safe_window_days(window)),
        "product_repos": _norm_str_set(fleet.get("product_repos")),
        "meta_repos": _norm_str_set(fleet.get("meta_repos")),
        "external_repos": _norm_str_set(fleet.get("external_repos")),
        "scratch_prefixes": prefixes,
        "wait_cap_minutes": _safe_pos_float(fleet.get("wait_cap_minutes"), _DEFAULT_WAIT_CAP_MIN),
    }


def _fleet_m6_configured(setpoints):
    fleet = (setpoints.get("fleet") if isinstance(setpoints, dict) else None) or {}
    if not isinstance(fleet, dict):
        return False
    return bool(_norm_str_set(fleet.get("product_repos")) and _norm_str_set(fleet.get("meta_repos")))


def _config_matches_ship(sd, setpoints, window):
    eff_window = _safe_window_days(
        window if window is not None else (setpoints.get("window_days") if isinstance(setpoints, dict) else None)
    )
    sig = sd.get("ship_config") if isinstance(sd, dict) else None
    if not isinstance(sig, dict):
        return False
    return sig == _ship_config_sig(setpoints or {}, eff_window)


def _config_matches_outward(sd, setpoints, window, workspace=None):
    eff_window = _safe_window_days(
        window if window is not None else (setpoints.get("window_days") if isinstance(setpoints, dict) else None)
    )
    sig = sd.get("outward_config") if isinstance(sd, dict) else None
    if not isinstance(sig, dict):
        return False
    return sig == _outward_config_sig(setpoints or {}, eff_window, workspace=workspace)


def _config_matches_fleet(fd, setpoints, window):
    eff_window = _safe_window_days(
        window if window is not None else (setpoints.get("window_days") if isinstance(setpoints, dict) else None)
    )
    sig = fd.get("config") if isinstance(fd, dict) else None
    if not isinstance(sig, dict):
        return False
    return sig == _fleet_config_sig(setpoints or {}, eff_window)


def _repo_state_path(name, workspace, legacy_filename):
    """Resolve a repo-scoped path via broomva_paths; never swallow LayoutError."""
    import importlib.util
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "broomva_paths.py")
    try:
        spec = importlib.util.spec_from_file_location("broomva_paths", p)
        if spec is None or spec.loader is None:
            raise ImportError(p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except (ImportError, FileNotFoundError):
        return os.path.join(workspace, ".control", legacy_filename)
    return str(mod.repo_path(name, workspace))


def merge_ship_shadow(metrics, raw, workspace, max_age_sec=172800, setpoints=None, window=None):
    """BRO-1707 SHADOW: merge the exogenous ship-signal (leverage-ship-sensor.py →
    leverage-ship-state.json) as metric `m6s_meta_work_ship_ratio` if the
    state file is fresh (<48h) and matches current setpoints/window. metric_id()
    splits on the first "_" → "m6s", which has NO setpoint, so evaluate() marks it
    `no_setpoint` and it can never become `worst` or reach the SessionStart nudge.
    It is present only for calibration until BRO-1709 promotes it. Any error
    (missing/stale/malformed/unsigned/config-mismatch) leaves the sensor untouched;
    broomva_paths.LayoutError propagates."""
    ship_state = _repo_state_path("leverage_ship_state", workspace, "leverage-ship-state.json")
    try:
        with open(ship_state) as f:
            sd = json.load(f)
        age = time.time() - datetime.fromisoformat(sd["measured_at"]).timestamp()
        if age < -_MAX_FUTURE_SKEW_SEC:
            return
        r = sd.get("m6s_meta_work_ship_ratio")
        if age < max_age_sec and r is not None and _config_matches_ship(sd, setpoints, window):
            metrics["m6s_meta_work_ship_ratio"] = r
            raw["ship_signal"] = sd.get("raw")
        # BRO-3955: m7 travels in the same file (one gh pass, one throttle). Unlike
        # m6s it HAS a live setpoint, so it is graded. See effective_m7 for when a
        # reading may stand; when none may (or config changed), it reports `unmeasured`.
        if _config_matches_outward(sd, setpoints, window, workspace=workspace):
            m7 = effective_m7(sd, age)
            if m7 is not None:
                metrics["m7_outward_artifact_floor"] = m7
                raw["outward"] = sd.get("outward")
                raw["outward_measured_at"] = sd.get("measured_at")
    except Exception:
        pass


# A state FILE that is fresh is not a fresh MEASUREMENT of an alarm. The ship sensor
# runs in the background after the SessionStart brief is rendered, so the brief
# always reads the previous run. An outward-empty reading (0.0) is therefore only
# acted on while it is younger than this; the hook refreshes the ship state on the
# same 6 h cadence, so a merge that landed after the reading misleads for at most
# one cadence, and the brief prints the reading's age beside the actuator.
M7_ALARM_MAX_AGE_SEC = 6 * 3600


def effective_m7(sd, age, now=None):
    """m7 as of NOW from a ship-state record `age` seconds old, or None.

    1.0  the newest counted artifact (raw.latest_artifact_at) is still inside the
         window as of now -- positive evidence ages by its own timestamp, so it
         needs no refresh until it falls out of the window. A record from before
         latest_artifact_at existed keeps its 1.0 while the file is fresh (<48 h).
         Future-dated timestamps beyond clock skew fail closed.
    0.0  the record found nothing (or its evidence has since aged out), its scan
         read every source (raw.complete_negative_coverage -- a scan that found a
         hit despite an outage proved something shipped, not that nothing did),
         AND the record is younger than M7_ALARM_MAX_AGE_SEC.
    None anything else: no reading, a stale/future record, a partial scan, an
         unparseable artifact time, or an alarm too old to act on."""
    if not isinstance(sd, dict) or age is None or age < -_MAX_FUTURE_SKEW_SEC or age >= 172800:
        return None
    m7 = sd.get("m7_outward_artifact_floor")
    if not is_gradeable(m7):
        return None
    o = sd.get("outward") if isinstance(sd.get("outward"), dict) else {}
    window_s = float(_safe_window_days(o.get("window_days"))) * 86400
    now = now or time.time()
    if "latest_artifact_at" not in o:
        # A record from before latest_artifact_at existed: it cannot be aged, so its
        # 1.0 stands while the file is fresh. It also predates
        # complete_negative_coverage, so its 0.0 cannot show it read every source.
        return 1.0 if float(m7) >= 1.0 else None
    latest = None
    if o.get("latest_artifact_at") is not None:
        try:
            latest = datetime.fromisoformat(str(o["latest_artifact_at"]).replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError):
            return None  # an artifact time that cannot be placed proves nothing either way
        if latest > now + _MAX_FUTURE_SKEW_SEC:
            return None  # a future-dated artifact timestamp cannot certify the window
    if latest is not None and now - latest <= window_s:
        return 1.0
    if o.get("complete_negative_coverage") is not True:
        return None
    return 0.0 if age <= M7_ALARM_MAX_AGE_SEC else None


FLEET_METRICS = ("w1_agent_idle_share", "w2_reply_latency_p50_min", "w3_waiting_sessions_mean")


def clear_external(metrics, raw):
    """Drop every reading a cached record took from the ship and fleet state files,
    so the cached SessionStart path re-merges from the CURRENT files only. Without
    this, a cached m7 = 1.0 survives its source going stale, null or missing and
    keeps certifying the window for up to 24 h. m6 goes back to its checkout value."""
    metrics.pop("m7_outward_artifact_floor", None)
    metrics.pop("m6s_meta_work_ship_ratio", None)
    for k in FLEET_METRICS:
        metrics.pop(k, None)
    if raw.get("m6_scope") in ("fleet", "fleet_unmeasured"):
        metrics["m6_meta_work_session_ratio"] = raw.get("m6_checkout")
    for k in ("m6_scope", "m6_checkout", "fleet", "fleet_measured_at", "outward", "outward_measured_at", "ship_signal"):
        raw.pop(k, None)


def _fleet_state_path(workspace):
    return _repo_state_path("leverage_fleet_state", workspace, "leverage-fleet-state.json")


def merge_fleet(metrics, raw, workspace, max_age_sec=172800, setpoints=None, window=None):
    """BRO-3955: merge the host-wide fleet scan (leverage-fleet-sensor.py ->
    leverage-fleet-state.json) if fresh (<48h) and matching current config.

    m6 asks what share of editing sessions touched only meta repos. Measured from
    one checkout's transcripts it saturates at 1.0 by construction, because product
    work happens in other repos and checkouts. When fleet scope is configured in
    setpoints (product_repos + meta_repos), checkout m6 must NEVER grade as a
    fallback if fleet state is absent, stale, unsigned, config-mismatched, or null:
    checkout m6 is preserved in raw.m6_checkout and metrics.m6 is nulled until a
    valid fleet reading supplies it. When fleet scope is not configured, checkout
    m6 stands as before."""
    fleet_configured = _fleet_m6_configured(setpoints)
    if fleet_configured:
        raw["m6_checkout"] = metrics.get("m6_meta_work_session_ratio")
        metrics["m6_meta_work_session_ratio"] = None
        raw["m6_scope"] = "fleet_unmeasured"
    fleet_state = _fleet_state_path(workspace)
    try:
        with open(fleet_state) as f:
            fd = json.load(f)
        age = time.time() - datetime.fromisoformat(fd["measured_at"]).timestamp()
        if age < -_MAX_FUTURE_SKEW_SEC or age >= max_age_sec:
            return
        if not _config_matches_fleet(fd, setpoints, window):
            return
        fm = fd.get("metrics") or {}
        m6 = fm.get("m6_meta_work_session_ratio")
        if is_gradeable(m6):
            if "m6_checkout" not in raw:
                raw["m6_checkout"] = metrics.get("m6_meta_work_session_ratio")
            metrics["m6_meta_work_session_ratio"] = m6
            raw["m6_scope"] = "fleet"
        for k in FLEET_METRICS:
            if is_gradeable(fm.get(k)):
                metrics[k] = fm[k]
        raw["fleet"] = fd.get("raw")
        raw["fleet_measured_at"] = fd.get("measured_at")
    except Exception:
        pass


def is_gradeable(val):
    """Whether a metric value may be compared to a target at all.

    A bool is an int in Python, so `False` sails through a numeric check and then
    grades `ok` against every lower-is-better target (False >= alert is False,
    False > target is False). NaN does the same, because EVERY comparison with NaN
    is False -- it looks like the healthiest possible reading. Both then certify a
    window nobody measured. Rejecting them here keeps the falsehood out of the
    grading path rather than hunting it in the renderers. (BRO-2168)"""
    if isinstance(val, (bool, str, bytes)):
        # bool first: it is an int subclass. str/bytes would otherwise be CONVERTED by
        # float() below, which would silently grade the string "0.4".
        return False
    try:
        f = float(val)
    except (TypeError, ValueError, OverflowError):
        # OverflowError is real: float(10**10000) raises rather than returning inf.
        return False
    return math.isfinite(f)


DIRECTIONS = ("lower_is_better", "higher_is_better")


def normalize_direction(raw):
    """Resolve a setpoint's `direction`, or refuse it.

    The old code was `if direction == "lower_is_better": ... else: <higher branch>`,
    so ANY unrecognized value -- `lower-is-better` with hyphens, a typo, a None from a
    partially-written setpoint -- silently selected the OPPOSITE polarity and inverted
    every comparison for that metric. A breach then reads as healthy. That is the same
    defect as the `status:` field this change exists to fix: an unrecognized enum value
    quietly taking a branch instead of being refused.

    Absent means `lower_is_better` (the historical default). `-`/space normalize to `_`,
    matching the setpoint-status rule, so a separator choice cannot flip a polarity.
    Anything still unrecognized returns None and the caller falls closed.

    Returns (direction|None, note|None)."""
    if raw is None:
        return DIRECTIONS[0], None
    d = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
    if d in DIRECTIONS:
        return d, None
    return None, _clip(f"setpoint direction {raw!r} is not one of {DIRECTIONS} "
                       "— not graded (an unrecognized direction would invert the comparison)",
                       MAX_WARNING_CHARS)


def metric_id(key):
    return key.split("_", 1)[0]


# Setpoint lifecycle. A setpoint may be stood down to "shadow" while its
# replacement calibrates: MEASURED, NOT GRADED. Its value is still computed,
# still written to leverage-state.json and still rendered, but it can never be
# ranked, become `worst`, or emit its actuator.
#
# Grading a stood-down setpoint anyway is a FALSE SHIELD -- it steers the agent
# on the authority of a reference the policy file has already retired. m6
# carried `status: shadow-pending-m7` from 2026-08-16 and kept emitting
# "freeze NEW governance/primitive edits" as an L3 ALERT, because evaluate()
# read every setpoint field except this one. (BRO-2168)
#
# Absence of `status` means live -- the common case, and the fail-safe
# direction: an UNRECOGNIZED value keeps grading and reports itself, because a
# noisy alarm is recoverable while a silently dropped shield is not.
GRADED_SETPOINT_STATUSES = frozenset({"live", "active", "graded"})
SHADOW_SETPOINT_STATUSES = frozenset({"shadow", "retired", "disabled", "deprecated"})
# The ONLY qualifier a lifecycle word may carry. A stand-down is always "pending"
# something, so `shadow-pending-m7` is well-formed while `shadow-live`,
# `shadow-typo` and `retired-nope` are not. Accepting an arbitrary suffix would
# let `shadow-live` -- which READS like "shadow is live" -- silently drop a
# shield, the exact fail-safe inversion this design exists to prevent.
SETPOINT_STATUS_QUALIFIER = "pending"


def setpoint_grading(sp):
    """Decide whether one setpoint's value may be graded, ranked and actuated.

    Returns (graded: bool, note: str|None). A non-None `note` marks a status this
    function does not recognize: it is graded ANYWAY and reported, because a noisy
    alarm is recoverable while a silently dropped shield is not.

    Only an ABSENT `status` key is implicitly live. An explicitly empty or null
    one is malformed, not a shorthand for live, and says so."""
    if "status" not in sp:
        return True, None
    raw = sp.get("status")
    # `-` and `_` are both plausible from a hand-edited YAML file; normalize so the
    # separator choice cannot decide whether a shield stands.
    s = str(raw).strip().lower().replace("_", "-") if raw is not None else ""
    if not s:
        return True, f"empty setpoint status {raw!r} — graded as live"
    if s in GRADED_SETPOINT_STATUSES:
        return True, None
    word, _, qualifier = s.partition("-")
    if word in SHADOW_SETPOINT_STATUSES:
        # A bare lifecycle word is a complete statement and stands the setpoint down.
        if not qualifier:
            return False, None
        # `-pending` PROMISES a successor, so it must name one. `shadow-pending` and
        # `shadow-pending-` do not, and standing down on them would drop a shield on
        # a half-written value -- the same silent-drop this rule exists to prevent.
        head, _, successor = qualifier.partition("-")
        # The successor must NAME something: at least one alphanumeric character.
        # `shadow-pending-.` or `shadow-pending--` name nothing, and standing a
        # shield down on a placeholder is the failure this rule exists to stop.
        if head == SETPOINT_STATUS_QUALIFIER and any(c.isalnum() for c in successor):
            return False, None
        return True, _clip(f"setpoint status {raw!r} is malformed "
                      f"(expected {word!r} or '{word}-{SETPOINT_STATUS_QUALIFIER}-<successor>') "
                      f"— graded as live", MAX_WARNING_CHARS)
    return True, _clip(f"unrecognized setpoint status {raw!r} — graded as live", MAX_WARNING_CHARS)


def evaluate(metrics, setpoints):
    # Tolerant of a raw, un-coerced policy: evaluate() is called directly as well as
    # through load_setpoints(), and a caller that skips the coercion must not crash.
    sp_list = setpoints.get("metrics") if isinstance(setpoints, dict) else None
    by_id = {m["id"]: m for m in sp_list
             if isinstance(m, dict) and isinstance(m.get("id"), str)} if isinstance(sp_list, list) else {}
    metrics = metrics if isinstance(metrics, dict) else {}
    results = []
    for key, val in metrics.items():
        mid = metric_id(key)
        sp = by_id.get(mid, {})
        level = sp.get("level", DEFAULT_LEVELS.get(mid, "L?"))
        if not sp:
            results.append({"key": key, "value": val, "level": level, "status": "no_setpoint",
                            "name": sp.get("name", mid)})
            continue
        # Resolved BEFORE the null-value check: a stood-down setpoint must stay
        # disclosed as stood down even on a blind read, or the one window where the
        # sensor measured nothing is also the window where the stand-down silently
        # disappears from the brief.
        graded, status_note = setpoint_grading(sp)
        if not graded:
            # Stood down. Keep target/alert on the row so the reader can see what
            # it WOULD have been graded against, but carry no gap and no actuator:
            # a row with an actuator is a row that steers.
            results.append({
                "key": key, "value": val, "level": _clip(level, MAX_ACTUATOR_CHARS),
                "status": "shadow",
                "target": sp.get("target"), "alert": sp.get("alert"),
                "direction": sp.get("direction", "lower_is_better"),
                "setpoint_status": _clip(sp.get("status"), MAX_ACTUATOR_CHARS),
                "name": _clip(sp.get("name", mid), MAX_ACTUATOR_CHARS),
            })
            continue
        if not is_gradeable(val):
            # BRO-3955: a LIVE graded setpoint whose value could not be measured is a
            # shield that went unread, the same as one with no key at all. Filing it as
            # `no_setpoint` let the brief certify the window over it.
            row = {"key": key, "value": val, "level": _clip(level, MAX_ACTUATOR_CHARS),
                   "status": "unmeasured", "target": sp.get("target"), "alert": sp.get("alert"),
                   "name": _clip(sp.get("name", mid), MAX_ACTUATOR_CHARS)}
            if status_note:
                row["status_note"] = status_note
            results.append(row)
            continue
        direction, direction_note = normalize_direction(sp.get("direction"))
        if direction_note and not status_note:
            status_note = direction_note
        target, alert = sp.get("target"), sp.get("alert")
        # A threshold that is not a real finite number cannot decide anything. PyYAML
        # accepts `target: .nan`, and because EVERY comparison with NaN is False the
        # metric would grade `ok` and certify the window -- the same falsehood as a
        # NaN metric, entering from the policy side instead of the measurement side.
        # Fail closed to the existing "measured, not graded" state.
        if target is not None and not is_gradeable(target):
            target = None
        if alert is not None and not is_gradeable(alert):
            alert = None
        if direction is None or target is None or alert is None:
            # reference slot present but not yet authored (r0 unsigned) — measured, not graded
            row = {"key": key, "value": val, "level": _clip(level, MAX_ACTUATOR_CHARS),
                   "status": "unset_target",
                   "name": _clip(sp.get("name", mid), MAX_ACTUATOR_CHARS),
                   "actuator": _clip(sp.get("actuator", ""), MAX_ACTUATOR_CHARS)}
            # A malformed status must be reported on EVERY exit, not only the graded
            # one, or "every unrecognized status is reported" is false for any metric
            # whose reference is still unauthored.
            if status_note:
                row["status_note"] = status_note
            elif sp.get("target") is not None and target is None:
                row["status_note"] = _clip(f"setpoint target {sp.get('target')!r} is not a "
                                           "finite number — not graded", MAX_WARNING_CHARS)
            elif sp.get("alert") is not None and alert is None:
                row["status_note"] = _clip(f"setpoint alert {sp.get('alert')!r} is not a "
                                           "finite number — not graded", MAX_WARNING_CHARS)
            results.append(row)
            continue
        # Every accepted operand is normalized to float before comparison. is_gradeable()
        # admits anything float() accepts (Decimal, NumPy scalars), and mixing those with
        # a float threshold raises in `round(val - target, 4)` -- declaring a type
        # gradeable without making it comparable is a claim the code does not honour.
        val_n, target_n, alert_n = float(val), float(target), float(alert)
        if direction == "lower_is_better":
            status = "alert" if val_n >= alert_n else "warn" if val_n > target_n else "ok"
            gap = round(val_n - target_n, 4)
        else:
            status = "alert" if val_n <= alert_n else "warn" if val_n < target_n else "ok"
            gap = round(target_n - val_n, 4)
        row = {
            "key": key, "value": val, "target": target, "alert": alert, "level": level,
            "direction": direction, "status": status, "gap": gap,
            # `actuator` and `name` come from the policy file and are BOTH rendered into
            # the SessionStart brief and serialized into leverage-state.json. A 100KB
            # actuator on an otherwise valid setpoint produced a 100KB brief and a 200KB
            # record. Bound them here, at the one place the row is built, so every
            # consumer inherits the bound.
            "actuator": _clip(sp.get("actuator", ""), MAX_ACTUATOR_CHARS),
            "name": _clip(sp.get("name", mid), MAX_ACTUATOR_CHARS),
        }
        row["level"] = _clip(level, MAX_ACTUATOR_CHARS)
        if status_note:
            row["status_note"] = status_note
        results.append(row)
    # BRO-3955: a GRADED setpoint with no measurement at all. Iterating only the
    # measured metrics made such a setpoint vanish -- m7 was declared on 2026-08-16,
    # never measured, and the brief said "All graded setpoints within target" for
    # thirteen weeks. A shield that is declared but not read is reported, never
    # dropped. Shadow setpoints are not shields and are not reported here.
    measured_ids = {metric_id(k) for k in metrics}
    for mid, sp in by_id.items():
        if mid in measured_ids:
            continue
        graded, status_note = setpoint_grading(sp)
        if not graded:
            continue
        row = {"key": f"{mid}_{sp.get('name', '')}".rstrip("_"), "value": None,
               "level": _clip(sp.get("level", DEFAULT_LEVELS.get(mid, "L?")), MAX_ACTUATOR_CHARS),
               "status": "unmeasured",
               "target": sp.get("target"), "alert": sp.get("alert"),
               "name": _clip(sp.get("name", mid), MAX_ACTUATOR_CHARS)}
        if status_note:
            row["status_note"] = status_note
        results.append(row)
    order = {"alert": 0, "warn": 1, "ok": 2, "unset_target": 3, "unmeasured": 4,
             "no_setpoint": 5, "shadow": 6}
    ranked = sorted([r for r in results if r["status"] in ("alert", "warn")],
                    key=lambda r: (order[r["status"]], -(r.get("gap") or 0)))
    return results, (ranked[0] if ranked else None)


def sensor_is_live(raw):
    """A sensor that opened session files but extracted zero structural events is
    blind, not live. Single definition, used both to blind the metrics before
    grading and to report closure -- so the two can never disagree.

    Deliberately stays False when no session file matched at all: metrics computed
    from an empty numerator are 0.0, which beats every target, so grading them would
    certify a workspace that was never measured. Callers that need to REPORT the
    reason must ask sensor_blindness() -- not-live has two causes and only one is a
    defect."""
    return raw.get("sessions_analyzed", 0) > 0 and (
        raw.get("tool_results", 0) > 0 or raw.get("edits", 0) > 0
    )


def sensor_blindness(raw):
    """Why sensor_is_live() is False -- or None when it is True.

    "blind"   -- session files WERE read and yielded zero structural events. The
                 wholesale-misread failure §23 exists to catch: schema drift, a
                 renamed field, a parser that silently stopped matching.
    "no_data" -- zero session files matched the window. Nothing was read, so nothing
                 can be concluded. This is the RESTING state, not a defect: a git
                 worktree (Claude Code keys transcripts on the project directory, so
                 a fresh worktree has its own near-empty history), a fresh bootstrap,
                 or a genuinely quiet window all produce it.

    Collapsing the two reports "sensor dead" at every worktree SessionStart and sends
    the reader to debug a parser that is fine. Absence is the resting state, so it
    cannot also be the error signal -- the defect has to be asserted positively."""
    if sensor_is_live(raw):
        return None
    return "no_data" if raw.get("sessions_analyzed", 0) <= 0 else "blind"


def closure_verdict(record, setpoints):
    """Per-RCS-level closure keyed on POSITIVE RAW EVENT COUNTS, not non-null metric
    values. A rate metric returns 0.0 (never None) even when the parser extracted zero
    events — so "value is not None" is vacuously true and would certify a wholesale-
    misread sensor as live (exactly the original bug's shape: structural events present,
    read as zero). Each level is LIVE only if the raw evidence its metrics are computed
    FROM was actually extracted:
      L0 (tool-error / read-before-edit / permission-bypass) ← tool_results>0 or edits>0
      L1 (continue-nudges, a per-session rate where 0 is a valid healthy reading) ← sessions>0
      L2 (kg-load, per-session rate; 0 is meaningful) ← sessions>0
      L3 (meta-work ratio) ← working editing sessions > 0
    sensor_live additionally requires the parser to have extracted STRUCTURE (tool_results
    or edits > 0), so a session file that parses to zero structural events (schema drift,
    the l0/l1 failure mode) is NOT live."""
    raw = record.get("raw", {})
    sessions = record["sessions_analyzed"]
    tool_results = raw.get("tool_results", 0)
    edits = raw.get("edits", 0)
    working = raw.get("meta_sessions", 0) + raw.get("product_sessions", 0)
    # BRO-3955: L3 is also live when its evidence came from outside this checkout:
    # a fleet-scope m6 (raw.m6_scope) or a measured m7. Both are positive readings,
    # so the "positive raw evidence, never a non-null value" rule still holds.
    metrics = record.get("metrics") if isinstance(record.get("metrics"), dict) else {}
    m6_scope = raw.get("m6_scope")
    fleet_m6_cfg = _fleet_m6_configured(setpoints) or m6_scope in ("fleet", "fleet_unmeasured")
    l3_checkout_ok = (not fleet_m6_cfg) and working > 0
    l3_external = (m6_scope == "fleet"
                   or is_gradeable(metrics.get("m7_outward_artifact_floor")))
    level_evidence = {
        "L0": (tool_results > 0 or edits > 0),
        "L1": sessions > 0,
        "L2": sessions > 0,
        "L3": l3_checkout_ok or l3_external,
    }
    levels = {}
    for r in record["results"]:
        lv = r.get("level", "L?")
        e = levels.setdefault(lv, {"live": False, "metrics": []})
        e["metrics"].append({"name": r.get("name"), "value": r.get("value")})
        if level_evidence.get(lv, False):
            e["live"] = True
    # a sensor that opened files but extracted zero structural events is blind, not live
    sensor_live = sensor_is_live(raw)  # one definition, shared with main()
    expected = ["L0", "L1", "L2", "L3"]
    levels_closed = all(levels.get(lv, {}).get("live") for lv in expected)
    authored_by = _clip(setpoints.get("authored_by", "unknown"), MAX_ACTUATOR_CHARS)
    reference_authored = authored_by not in ("bstack-default", "unknown", "", None)
    closed = bool(sensor_live and levels_closed)
    return {
        "closed": closed,
        "sensor_live": sensor_live,
        # Why not live, for consumers that REPORT rather than gate (doctor §23, the
        # SessionStart brief). None when live. Gating stays keyed on sensor_live.
        "blindness": sensor_blindness(raw),
        "levels_closed": levels_closed,
        "reference_authored": reference_authored,
        "authored_by": authored_by,
        "sessions": sessions,
        "levels": {lv: levels.get(lv, {"live": False, "metrics": []}) for lv in expected},
        "extra_levels": {lv: v for lv, v in levels.items() if lv not in expected},
    }


def store(record, state_file, store_file):
    os.makedirs(os.path.dirname(store_file), exist_ok=True)
    with open(store_file, "a") as f:
        f.write(json.dumps(record) + "\n")
    os.makedirs(os.path.dirname(state_file), exist_ok=True)
    with open(state_file, "w") as f:
        json.dump(record, f, indent=2)
        # POSIX trailing newline. Governed repos may TRACK this file, so without it
        # every session leaves the workspace git-dirty and formatter gates (biome /
        # ultracite / prettier) fail on a repo that is otherwise green.
        f.write("\n")


GRADED_ROW_STATUSES = frozenset({"ok", "warn", "alert"})


def no_worst_line(record):
    """The line to print when nothing ranked as `worst`.

    "All within target" is a COMPLIANCE CLAIM, and it is only true when something was
    actually graded. Three distinct situations previously collapsed into it: a healthy
    window, a blind sensor, and a metric set that no longer matches any live setpoint
    (every row lands on no_setpoint/shadow/unset_target, so nothing ranks). Deciding on
    the graded rows themselves rather than on `closure` also stops a STALE closure
    block -- carried over by the cached path -- from certifying a fresh regrade, and
    stops an ABSENT closure from being read as a dead sensor."""
    rows = record.get("results")
    if not isinstance(rows, list):
        # A record whose result set is missing or the wrong type cannot support ANY
        # claim, least of all a compliance one.
        return "No setpoint graded — the result set is missing or unreadable."
    # A row only counts as graded if it carries a value: `{"status": "ok", "value": None}`
    # is an ungraded row wearing a graded label, and must not certify the window.
    # A BREACH CLAIM COUNTS EVEN WITHOUT A VALUE. Requiring `value is not None` on
    # this filter is how `[{"status":"ok","value":0},{"status":"alert","value":None}]`
    # certified: the alert row was filtered out for lacking a value and the ok row
    # carried the claim. A row saying "alert" is asserting a breach; whether it also
    # carries a number is irrelevant to whether we may say "within target".
    breached = [r for r in rows if isinstance(r, dict)
                and r.get("status") in ("alert", "warn")]
    # Certifying, by contrast, DOES require a value: `{"status":"ok","value":None}`
    # is an ungraded row wearing a graded label.
    graded = [r for r in rows if isinstance(r, dict)
              and r.get("status") in GRADED_ROW_STATUSES and is_gradeable(r.get("value"))]
    if breached:
        return ("Inconsistent record — " + ", ".join(
            f"{r.get('name', r.get('key'))}={r.get('value')} [{r.get('status')}]" for r in breached)
            + " but nothing ranked; not certified.")
    unmeasured = [r for r in rows if isinstance(r, dict) and r.get("status") == "unmeasured"]
    if graded and unmeasured:
        # BRO-3955: never a compliance claim while a declared shield went unread.
        return (f"Measured setpoints within target, but {len(unmeasured)} graded "
                "setpoint(s) unmeasured — window not certified.")
    if graded:
        return "All graded setpoints within target."
    closure = record.get("closure")
    if isinstance(closure, dict) and closure.get("sensor_live") is False:
        if closure.get("blindness") == "no_data":
            # Names what was observed (the glob matched nothing), never that the
            # glob was right. "nothing to read" would be the second claim.
            return "No setpoint graded — no session file matched this window (verify the transcript glob)."
        return "No setpoint graded — the sensor read no structural events this window."
    if unmeasured:
        # After the blindness checks: a blind read nulls every value, so every graded
        # row is unmeasured, and the cause (blind / no data) is the better reason.
        return ("No setpoint graded — no metric matched a live setpoint this window "
                "(every graded setpoint is unmeasured).")
    return "No setpoint graded — no metric matched a live setpoint this window."


def is_calibrating(row):
    """A shadow row with no target and no alert: a measurement still being calibrated,
    not a stood-down shield. It never had a threshold, so nothing can go missing when
    it is ungraded (the context ledger's cl1-cl3 are the first)."""
    return (row.get("status") == "shadow" and row.get("target") is None
            and row.get("alert") is None)


def shadow_notes(record, brief=False):
    """Lines naming every stood-down setpoint and every unrecognized status.

    A shadow setpoint is deliberately ungraded, so it vanishes from the graded
    output entirely. Vanishing silently is the opposite failure to the one
    BRO-2168 fixed -- a shield can then be gone for windows without anyone
    noticing -- so its absence is stated rather than implied.

    `brief=True` (the SessionStart wire) leaves out calibrating rows. They were
    never shields, and printing a shadow metric into the context of the agent it
    measures lets it read its own score -- the context ledger's follow-through rate
    would then shape the follow-through it is calibrating on."""
    rows = record.get("results")
    if not isinstance(rows, list):
        return []
    out = []
    shadowed = [r for r in rows if isinstance(r, dict) and r.get("status") == "shadow"
                and not (brief and is_calibrating(r))]
    if shadowed:
        out.append("shadow (measured, NOT graded): " + ", ".join(
            f"{r.get('name', r['key'])} = {r.get('value')} [{r.get('setpoint_status')}]"
            for r in shadowed))
    for r in rows:
        if isinstance(r, dict) and r.get("status_note"):
            out.append(f"⚠ {r.get('name', r['key'])}: {r['status_note']}")
    return out


def unmeasured_notes(record):
    """One line naming every graded setpoint that has no measurement (BRO-3955).
    Rendered into the brief as well: an agent told "all within target" while a
    declared L3 floor is unread is steering on a claim nobody checked."""
    rows = record.get("results")
    if not isinstance(rows, list):
        return []
    um = [r for r in rows if isinstance(r, dict) and r.get("status") == "unmeasured"]
    if not um:
        return []
    return ["⚠ declared but UNMEASURED (no sensor reading this window): " + ", ".join(
        f"{r.get('name', r.get('key'))} ({r.get('level', 'L?')})" for r in um)]


def render_brief(record):
    # This renders into the agent's SessionStart context, so a malformed record must
    # degrade to a truthful line rather than raise. `closure` has been observed as a
    # string, `worst` without its `actuator`/`gap`, and `sessions_analyzed` absent --
    # each of which raised here before. A crashed brief is silently swallowed by the
    # hook (`|| true`), which is the worst outcome: no signal AND no error. (BRO-2168)
    worst = record.get("worst")
    if not isinstance(worst, dict):
        worst = None
    lines = [f"[self-improvement loop] {record.get('sessions_analyzed', '?')} sessions / "
             f"{record.get('window_days', '?')}d"]
    cl = record.get("closure")
    if not isinstance(cl, dict):
        cl = {}
    if cl and not cl.get("closed"):
        # A state file written before "blindness" existed carries sensor_live=False and
        # no reason; --cached reads exactly such files, so fall back rather than print
        # "(None)". Unknown reason degrades to the old wording, never to a blank.
        why = {"blind": "sensor dead",
               "no_data": "no sessions read this window"}.get(
                   cl.get("blindness"), "sensor dead") if not cl.get("sensor_live") else \
              "levels not all live: " + ",".join(
                  str(k) for k, v in (cl.get("levels") if isinstance(cl.get("levels"), dict) else {}).items()
                  if not (isinstance(v, dict) and v.get("live")))
        lines.append(f"⚠ loop NOT closed ({why}) — run `bstack doctor` §23")
    if cl and not cl.get("reference_authored"):
        lines.append("⚠ reference r0 is bstack-default (endogenous) — author + sign .control/leverage-setpoints.yaml")
    # Policy degradations belong in the SAME channel as the grading they affect. The
    # SessionStart hook runs with 2>/dev/null, so a stderr-only warning let an altered
    # policy present ordinary-looking grading. Capped so a badly broken file cannot
    # crowd out the brief itself.
    pw = record.get("policy_warnings")
    if isinstance(pw, list) and pw:
        for w in pw[:3]:
            lines.append(f"⚠ policy degraded: {w}")
        if len(pw) > 3:
            # Do NOT say "see stderr": stderr is capped too, so past MAX_WARNINGS the
            # rest exist nowhere. Disclose that they were dropped, not where to find them.
            lines.append(f"⚠ policy degraded: … and {len(pw) - 3} more not shown")
    if not worst:
        # BRO-2168: with no worst gap, "within target" is only true if
        # something was actually graded. no_worst_line() decides on the graded rows.
        lines.append(no_worst_line(record))
        lines.extend(unmeasured_notes(record))
        lines.extend(shadow_notes(record, brief=True))
        return "\n".join(x for x in lines if x)
    sign = "↑" if worst.get("direction") == "lower_is_better" else "↓"
    gap = worst.get("gap")
    gap_txt = f", {sign} off by {abs(gap)}" if isinstance(gap, (int, float)) and not isinstance(gap, bool) else ""
    measured = ""
    if str(worst.get("key", "")).startswith("m7_"):
        # The reading comes from a background run: say how old it is (BRO-3955).
        raw = record.get("raw") if isinstance(record.get("raw"), dict) else {}
        try:
            age_h = (time.time() - datetime.fromisoformat(raw["outward_measured_at"]).timestamp()) / 3600
            measured = f", measured {age_h:.1f} h ago"
        except (KeyError, TypeError, ValueError):
            measured = ""
    lines.append(f"Worst gap [{str(worst.get('status', '?')).upper()}] "
                 f"{worst.get('name', worst.get('key', '?'))} ({worst.get('level', 'L?')}) = "
                 f"{worst.get('value')} (target {worst.get('target')}{gap_txt}{measured}).")
    actuator = worst.get("actuator")
    if actuator:
        lines.append(f"→ Corrective actuator: {actuator}")
    else:
        # No actuator means nothing to DO about the worst gap. Say so; an omitted line
        # reads as "nothing was wrong".
        lines.append("→ No corrective actuator declared for this setpoint.")
    others = [r for r in (record.get("results") or [])
              if isinstance(r, dict) and r.get("status") == "alert"
              and r.get("key") != worst.get("key")]
    if others:
        lines.append("Other alerts: " + ", ".join(f"{o['name']}={o['value']}" for o in others))
    lines.extend(unmeasured_notes(record))
    lines.extend(shadow_notes(record, brief=True))
    return "\n".join(lines)


def render_ledger(cl):
    """The context ledger in the human view: a few lines, never raising. Not rendered
    into the SessionStart brief -- a ledger of injected bytes should not add to them."""
    if not isinstance(cl, dict):
        return []
    status = cl.get("status")
    if status not in ("live", "partial"):
        return [f"  [shadow] context ledger: {str(status).upper()} — {cl.get('status_reason')}"]
    try:
        tot = cl["totals"]
        ps, pt = tot["per_session"], tot["per_turn"]
        sub = (cl.get("subagents") or {}).get("totals") or {}
        lines = []
        if status == "partial":
            lines.append(f"  [shadow] context ledger: PARTIAL — {cl.get('status_reason')}")
        lines.append(f"  [shadow] context ledger — {cl['sessions']} sessions, {cl['turns']} turns; "
                     f"injected {ps['median']} B/session median (p90 {ps['p90']}), "
                     f"{pt['median']} B/turn median (p90 {pt['p90']}); "
                     f"+{sub.get('bytes', 0)} B in {cl['subagents'].get('files', 0)} subagent "
                     f"transcripts; ≈ tokens = bytes/4 (estimate)")
        top = list(cl.get("sources", {}).items())[:4]
        if top:
            lines.append("           top sources: " + ", ".join(
                f"{k} {v['bytes'] // 1024}KB/{v['events']}x" for k, v in top))
        ft = cl["follow_through"]["by_kind"]
        lines.append("           pointer follow-through: " + ", ".join(
            f"{k} {v['followed']}/{v['injected']} ({v.get('followed_tools_only')} without shell reads)"
            for k, v in ft.items() if v["injected"]))
        rf = cl["reflexes"]
        lines.append("           retrieval reflexes (pointed | not; observational): " + ", ".join(
            f"{k} {rf[k]['pointed']['rate']}|{rf[k]['unpointed']['rate']}"
            for k in ("kg", "specs", "memory", "research") if k in rf))
        return lines
    except (KeyError, TypeError, ValueError, AttributeError):
        return ["  [shadow] context ledger: present but unreadable"]


def render_human(record):
    # Same tolerance contract as render_brief: degrade to a truthful line, never raise.
    out = [f"Self-improvement loop — {record.get('sessions_analyzed', '?')} sessions over "
           f"{record.get('window_days', '?')}d  (measured {record.get('measured_at', '?')})", ""]
    mark = {"ok": "ok  ", "warn": "WARN", "alert": "ALRT", "no_setpoint": "----",
            "unset_target": "r0? ", "shadow": "shdw", "unmeasured": "UNMS"}
    # Group by RCS level, then sweep everything left over. Iterating a fixed
    # ["L0".."L3"] list DROPPED any row whose level was anything else -- `L4`, a
    # lowercase `l3`, or the `L?` that `DEFAULT_LEVELS.get(mid, "L?")` assigns to a
    # metric id it does not know. Those rows rendered NOWHERE, alerts included. Same
    # shape as the `status` and `direction` defects: an unrecognized enum value
    # silently choosing an outcome. Here the outcome was disappearance.
    all_rows = [r for r in (record.get("results") or []) if isinstance(r, dict)]
    known = ["L0", "L1", "L2", "L3"]
    seen = set()
    for lv in known + ["other"]:
        if lv == "other":
            rows = [r for r in all_rows if id(r) not in seen]
            label = "L? / unrecognized level"
        else:
            rows = [r for r in all_rows if r.get("level") == lv]
            label = lv
        seen.update(id(r) for r in rows)
        if not rows:
            continue
        lv = label
        out.append(f"  ── {lv} ──")
        for r in rows:
            if r["status"] == "shadow":
                tgt = f"(would-be target {r.get('target')} — NOT graded: {r.get('setpoint_status')})"
            elif r["status"] in ("no_setpoint", "unset_target"):
                tgt = ""
            elif r["status"] == "unmeasured":
                tgt = f"(declared, target {r.get('target')} — NO measurement this window)"
            else:
                tgt = f"(target {r.get('target')}, alert {r.get('alert')})"
            out.append(f"  {mark.get(r['status'],'?')} {r.get('name', r['key']):<30} {str(r.get('value')):>8}   {tgt}")
    cl = record.get("closure")
    if not isinstance(cl, dict):
        cl = {}
    out.append("")
    out.append(f"  closure: {'CLOSED' if cl.get('closed') else 'OPEN'}  "
               f"(sensor_live={cl.get('sensor_live')}, levels_closed={cl.get('levels_closed')}, "
               f"reference_authored={cl.get('reference_authored')})")
    metrics = record.get("metrics")
    m6s = metrics.get("m6s_meta_work_ship_ratio") if isinstance(metrics, dict) else None
    if m6s is not None:
        out.append(f"  [shadow] m6s_meta_work_ship_ratio = {m6s}  "
                   f"(exogenous ship-signal — NON-actuating, calibrating for BRO-1709)")
    raw = record.get("raw") if isinstance(record.get("raw"), dict) else {}
    if raw.get("m6_scope") == "fleet":
        fr = raw.get("fleet") if isinstance(raw.get("fleet"), dict) else {}
        out.append(f"  m6 scope: fleet (host-wide, {fr.get('transcripts_read')}); this checkout alone "
                   f"reads {raw.get('m6_checkout')}; tool-edits-only {fr.get('m6_tool_edits_only')}; "
                   f"unclassified {fr.get('unclassified_sessions')} {fr.get('unclassified_repos')}")
    if isinstance(raw.get("fleet"), dict):
        fr = raw["fleet"]
        out.append(f"  wait: {fr.get('interactive_sessions')} interactive sessions, {fr.get('human_replies')} replies, "
                   f"{fr.get('active_hours')} agent-hours; idle uncapped {fr.get('idle_share_uncapped')}, "
                   f"reply p90 {fr.get('reply_latency_p90_min')} min, "
                   f"{fr.get('replies_after_cap')} replies after {fr.get('wait_cap_minutes')} min")
    if isinstance(raw.get("outward"), dict):
        o = raw["outward"]
        out.append(f"  outward: {o.get('merged_product_prs')} merged product PRs {o.get('per_repo')}, "
                   f"{o.get('door_receipts')} door receipts [{o.get('door_receipts_status')}]")
    out.extend(render_ledger(record.get("context_ledger")))
    worst = record.get("worst")
    worst = worst if isinstance(worst, dict) else None
    out.append(f"  Focus: {worst.get('name', worst.get('key', '?'))} → "
               f"{worst.get('actuator') or '(no actuator declared)'}" if worst
               else "  " + no_worst_line(record))
    out.extend(f"  {n}" for n in unmeasured_notes(record))
    out.extend(f"  {n}" for n in shadow_notes(record))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", default=None)
    ap.add_argument("--transcripts", default=None, help="glob for CC transcript *.jsonl")
    ap.add_argument("--window", type=int, default=None, help="lookback window in days")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--brief", action="store_true", help="<=8-line summary for the SessionStart wire")
    ap.add_argument("--closure", action="store_true", help="emit machine-readable closure verdict (for doctor/CI)")
    ap.add_argument("--cached", action="store_true",
                    help="render brief from leverage-state.json if fresh (<24h); compute on miss")
    ap.add_argument("--no-store", action="store_true")
    ap.add_argument("--throttle", type=int, default=0,
                    help="skip recompute if state.json younger than N sec (Stop-hook throttle)")
    args = ap.parse_args()

    hook = (args.brief or args.throttle) and not (args.json or args.closure)
    # Load the sibling by path so the Stop hook can keep Python isolated (-I).
    try:
        paths = runpy.run_path(str(Path(__file__).resolve().with_name("broomva_paths.py")))
    except FileNotFoundError as error:
        if hook:
            print(error, file=sys.stderr)
            return
        raise
    root, reason = paths["workspace_for"](args.workspace)
    if root is None:
        if args.closure:
            print(json.dumps({"closed": False, "sensor_live": False, "blindness": reason, "reason": reason}))
        elif args.json:
            print(json.dumps({"workspace": None, "reason": reason}))
        elif hook:
            return
        else:
            print(f"leverage sensor: workspace refused ({reason})", file=sys.stderr)
        sys.exit(1)

    workspace = str(root)
    control_dir = root / paths["REPO_LEGACY_DIR"]
    glob_pat = transcript_glob(workspace, args.transcripts)
    setpoints_path = _repo_state_path("leverage_setpoints", workspace, "leverage-setpoints.yaml")
    state_file = _repo_state_path("leverage_state", workspace, "leverage-state.json")
    store_file = _repo_state_path("leverage_metrics", workspace, "leverage-metrics.jsonl")

    if args.throttle:
        try:
            st = json.load(open(state_file))
            age = time.time() - datetime.fromisoformat(st["measured_at"]).timestamp()
            if -_MAX_FUTURE_SKEW_SEC <= age < args.throttle:
                return
        except Exception:
            pass

    if args.cached and not args.closure:
        try:
            st = json.load(open(state_file))
            age = time.time() - datetime.fromisoformat(st["measured_at"]).timestamp()
            if -_MAX_FUTURE_SKEW_SEC <= age < 86400:
                # BRO-2168: RE-GRADE the cached metrics against the CURRENT setpoints
                # before rendering. The cache exists to skip analyze() -- the transcript
                # scan -- but evaluate() is pure and cheap, and the stored `results` /
                # `worst` were graded under whatever setpoints were live at write time.
                # Rendering them verbatim means a setpoint edit does not reach the
                # SessionStart brief until the cache expires, so standing a setpoint
                # down leaves its retired actuator steering for up to 24h. This is the
                # path SessionStart actually uses (knowledge-wakeup-hook.sh:
                # `--brief --cached --no-store`).
                try:
                    sp_now = load_setpoints(setpoints_path)
                except Exception:
                    sp_now = {}
                # load_setpoints DEGRADES rather than raising: an unreadable file
                # returns `metrics: []`. But a STRUCTURALLY wrong yet valid YAML policy
                # (`- id: m6` parses to a LIST) returns a non-mapping, on which .get()
                # raises -- so the type is checked, not assumed.
                if not isinstance(sp_now, dict) or not sp_now.get("metrics"):
                    # Policy is unreadable or empty, so NOTHING in the cache can be
                    # certified -- neither its ranked actuator nor its compliance.
                    #
                    # Emit one unambiguous state instead of a partially-suppressed
                    # record. Every earlier attempt to keep part of the cache (values
                    # but not the actuator; rows but not `worst`) produced a fresh way
                    # for the brief to contradict itself -- most recently a dropped
                    # `worst` beside retained `alert` rows, which read as
                    # "all within target" while the cache held an alert.
                    sessions = st.get("sessions_analyzed", "?") if isinstance(st, dict) else "?"
                    window = st.get("window_days", "?") if isinstance(st, dict) else "?"
                    print(f"[self-improvement loop] {sessions} sessions / {window}d")
                    print("⚠ .control/leverage-setpoints.yaml unreadable, empty or malformed — "
                          "nothing graded, no actuator emitted")
                    for w in (sp_now.get("_warnings") if isinstance(sp_now, dict) else None) or []:
                        print(f"⚠ policy degraded: {w}")
                    return
                # Re-grade UNCONDITIONALLY once policy is readable. Guarding on
                # `st.get("metrics")` let a cache with an empty metric set ({} is falsy)
                # keep its stored results and stale `worst`, which is the very leak this
                # path exists to close. evaluate({}, sp) yields ([], None), which
                # no_worst_line() reports honestly.
                # Refresh the degradations alongside the grading. Re-grading against
                # CURRENT policy while rendering the CACHED warnings showed stale ones and
                # hid new ones: a duplicate or mistyped metric added since the cache was
                # written stayed invisible behind ordinary-looking grading.
                st["policy_warnings"] = sp_now.get("_warnings") or []
                # BRO-3955: the ship and fleet sensors run in the BACKGROUND at
                # SessionStart and usually finish after the Stop hook wrote this
                # cache, so their latest state files are merged here too -- otherwise
                # a fresh m7 waits for the next Stop to reach any brief.
                if isinstance(st.get("metrics"), dict):
                    if not isinstance(st.get("raw"), dict):
                        st["raw"] = {}
                    eff_window = _safe_window_days(args.window if args.window is not None else sp_now.get("window_days"))
                    clear_external(st["metrics"], st["raw"])
                    merge_ship_shadow(st["metrics"], st["raw"], workspace, setpoints=sp_now, window=eff_window)
                    merge_fleet(st["metrics"], st["raw"], workspace, setpoints=sp_now, window=eff_window)
                try:
                    st["results"], st["worst"] = evaluate(st.get("metrics") or {}, sp_now)
                except Exception:
                    # A corrupt cached metric set must not take the brief down, but it
                    # must not be certified either: drop the whole grading rather than
                    # render half of it.
                    st["results"], st["worst"] = [], None
                # The merge above can make L3 live, or take its evidence away, after
                # the Stop hook wrote this closure: recompute it from the refreshed
                # record (BRO-3955). A record that cannot support it keeps none.
                try:
                    st["closure"] = closure_verdict(st, sp_now)
                except Exception:
                    st.pop("closure", None)
                print(render_brief(st))
                return
        except Exception:
            pass

    setpoints = load_setpoints(setpoints_path)
    window = _safe_window_days(args.window if args.window is not None else setpoints.get("window_days"))
    kg_pat = setpoints.get("knowledge_paths", DEFAULT_KG_READ)
    try:
        kg_read_re = re.compile(kg_pat, re.IGNORECASE)
    except re.error as e:
        # `knowledge_paths: "["` is a perfectly good string and a broken regex. Type
        # validation cannot see this; only compiling it can.
        _warn(setpoints.setdefault("_warnings", []),
              f"setpoints.knowledge_paths {kg_pat!r} is not a valid regex ({e}) "
              "— using the default")
        kg_read_re = re.compile(DEFAULT_KG_READ, re.IGNORECASE)
    files = window_files(glob_pat, window)
    metrics, raw = analyze(glob_pat, window, kg_read_re, files=files)
    # A run that stores nothing and prints only the brief or the closure verdict has no
    # use for the ledger, and the SessionStart path runs this way under a 10s timeout.
    ledger = {}
    if not (args.no_store and (args.brief or args.closure)):
        ledger = context_ledger_block(files, kg_read_re, [
            f for pat in subagent_globs(glob_pat) for f in window_files(pat, window)],
            start=_START)
    # The ledger's headline values join `metrics` so evaluate() files them like any
    # other row -- as `shadow` under a stood-down setpoint, `no_setpoint` without one --
    # and so the blind-read nulling below covers them too.
    metrics.update(ledger.get("headline") or {})
    # A blind read must not emit a row that reads as a measurement.
    # With no structural events every metric computes to 0.0 from an empty
    # numerator -- at or better than every target -- and only closure.sensor_live
    # says otherwise. Null the graded values instead: a null cannot be compared to
    # a target, so evaluate() files it as "no_setpoint" and it can never become
    # `worst`. raw/ keeps the counts, so nothing is lost. This runs BEFORE
    # merge_ship_shadow because the ship signal is exogenous (BRO-1707) and a
    # blind transcript read says nothing about it.
    if not sensor_is_live(raw):
        metrics = dict.fromkeys(metrics)
    merge_ship_shadow(metrics, raw, workspace, setpoints=setpoints, window=window)
    merge_fleet(metrics, raw, workspace, setpoints=setpoints, window=window)
    results, worst = evaluate(metrics, setpoints)
    policy_warnings = setpoints.get("_warnings") or []

    record = {
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "workspace": workspace, "window_days": window,
        # The pattern sessions were counted from. sessions_analyzed == 0 means "this
        # glob matched nothing", which is benign ONLY if the glob is right -- a
        # mis-derived transcript path produces the identical count (bstack 0.30.0
        # shipped exactly that: a path mangle kept `_`, so `data_vault` globbed 0
        # files forever). Emitting it is what lets a reader falsify "no data"
        # instead of taking it on faith.
        "transcript_glob": glob_pat,
        "sessions_analyzed": raw["sessions_analyzed"],
        "metrics": metrics, "raw": raw, "policy_warnings": policy_warnings, "results": results, "worst": worst,
    }
    if ledger:
        record["context_ledger"] = ledger
    record["closure"] = closure_verdict(record, setpoints)

    if not args.no_store:
        store(record, state_file, store_file)

    if args.closure:
        print(json.dumps(record["closure"], indent=2))
        # exit non-zero if the loop is not closed, so CI/doctor can gate on it
        sys.exit(0 if record["closure"]["closed"] else 1)
    elif args.json:
        print(json.dumps(record, indent=2))
    elif args.brief:
        print(render_brief(record))
    else:
        print(render_human(record))



if __name__ == "__main__":
    main()
