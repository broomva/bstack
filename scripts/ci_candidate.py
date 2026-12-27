"""Bind a successful job to the Git object checked out for its workflow event."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys


JOBS = ("lint", "doctor", "control-readers", "tests", "canary")


def commit(value):
    if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{40}", value):
        raise ValueError("expected a full Git object id")
    return value


def checkout():
    # Read the real commit headers even in the default depth-one checkout.
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", *args])

    sha = commit(git("rev-parse", "HEAD").decode().strip())
    headers = git("cat-file", "commit", sha).split(b"\n\n", 1)[0].splitlines()
    tree = commit(headers[0].removeprefix(b"tree ").decode())
    parents = [commit(line[7:].decode()) for line in headers if line.startswith(b"parent ")]
    return sha, tree, parents


def candidate(env, event, objects):
    sha, tree, parents = objects
    if sha != commit(env["GITHUB_SHA"]):
        raise ValueError("checkout differs from the event candidate")
    name = env["GITHUB_EVENT_NAME"]
    if name == "pull_request":
        pr = event["pull_request"]
        expected = [commit(pr[side]["sha"]) for side in ("base", "head")]
        if parents != expected:
            raise ValueError("merge parents differ from event base and head")
    elif name != "push" or sha != commit(event["after"]):
        raise ValueError("unexpected push or workflow event")
    return dict(repository=env["GITHUB_REPOSITORY"], event=name, run=env["GITHUB_RUN_ID"],
                candidate=sha, tree=tree, parents=parents)


def receipt(identity, job, attempt):
    if job not in JOBS or type(attempt) is not int or attempt < 1:
        raise ValueError("invalid job or attempt")
    return dict(identity, job=job, attempt=attempt)


def collect(identity, attempt, needs):
    if set(needs) != set(JOBS):
        raise ValueError("incomplete job roster")
    batch = []
    for job in JOBS:
        result = needs[job]
        if result["result"] != "success":
            raise ValueError("unsuccessful job")
        entry = json.loads(result["outputs"]["receipt"])
        # A partial rerun can reuse earlier successful jobs of this run.
        issued = entry["attempt"]
        if entry != receipt(identity, job, issued) or issued > attempt:
            raise ValueError("job and integration receipts disagree")
        batch.append(entry)
    return batch


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def main(env, phase):
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    identity = candidate(env, event, checkout())
    attempt = int(env["GITHUB_RUN_ATTEMPT"])
    if phase == "collect":
        batch = collect(identity, attempt, json.loads(env["JOB_RESULTS"]))
        for item in batch:
            print("BSTACK_CI_RECEIPT " + encode(item))
        return
    row = encode(receipt(identity, env["GITHUB_JOB"], attempt))
    if phase == "finish":
        if row != env["INITIAL_RECEIPT"]:
            raise ValueError("candidate changed while the job was running")
        print("BSTACK_CI_RECEIPT " + row)
    elif phase != "start":
        raise ValueError("unknown phase")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print("receipt=" + row, file=output)


if __name__ == "__main__":
    main(os.environ, sys.argv[1])
