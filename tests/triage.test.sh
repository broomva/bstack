#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -I -B - <<'PY'
import json
import subprocess
import sys
from pathlib import Path
import yaml

for form in ("bug_report", "appeal"):
    template = yaml.safe_load(Path(f".github/ISSUE_TEMPLATE/{form}.yml").read_text())
    assert template["name"] and template["description"]
    assert sum(field.get("validations", {}).get("required", False)
               for field in template["body"]) == 2

def run(**data):
    return subprocess.run([sys.executable, "-I", "-B", "scripts/triage.py"],
                          input=json.dumps(data), text=True, capture_output=True)

report = dict(id=2, verified=True, surface="install", cause="bad-path",
              version="1.0", environment="linux", reproducer="empty-home")
canonical = dict(report, id=1)

def check(expected, candidate=canonical, **flags):
    command = run(report=report, canonical=candidate, **flags)
    command.check_returncode()
    result = json.loads(command.stdout)
    assert result["action"] == expected, result
    assert result["duplicate_of"] == (1 if expected == "suggest_link" else None), result

check("suggest_link")
for key in ("cause", "surface", "version", "environment", "reproducer"):
    check("keep_distinct", dict(canonical, **{key: "different"}))
    check("request_evidence", dict(canonical, **{key: " "}))
for candidate in (report, None, dict(canonical, verified=False)):
    check("request_evidence", candidate)
check("review_for_reopening", None, appeal=True)
check("review_for_reopening", appeal=True)
check("keep_open", reopened=True)
check("keep_open", reopened=True, appeal=True)
for invalid in (dict(id=True), dict(id=-1), dict(id=3, verified="true"), dict(report, cause=5),
                dict(report, appeal=True), dict(report, reopened=True), dict(report, extra="new")):
    assert run(report=invalid, canonical=canonical).returncode
for flags in (dict(appeal=1), dict(reopened="yes"), dict(extra=False)):
    assert run(report=report, canonical=canonical, **flags).returncode
for raw in ("{", "[]", '{"report":{"id":1},"appeal":true,"appeal":false}'):
    assert subprocess.run([sys.executable, "-I", "-B", "scripts/triage.py"],
                          input=raw, text=True, capture_output=True).returncode
PY
