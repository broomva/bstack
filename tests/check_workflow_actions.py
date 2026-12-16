"""Check actual bootstrap output, copyable workflows and bstack CI offline."""
import sys
from pathlib import Path

import yaml

# Verified against runs.using in each action's action.yml. Review new refs
# explicitly so a newly added step cannot silently reintroduce Node 20.
NODE24 = {
    "actions/checkout": "v7",
    "actions/setup-python": "v7",
    "actions/github-script": "v9",
    "actions/upload-artifact": "v7",
}


def check(directory, required):
    files = {p.name: p for p in directory.iterdir() if p.suffix in (".yml", ".yaml")}
    errors = [f"missing workflow: {directory / name}" for name in required.keys() - files.keys()]
    for name, path in sorted(files.items()):
        jobs = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]
        seen = set()
        for job in jobs.values():
            for step in job.get("steps", []):
                if "uses" not in step:
                    continue
                ref = step["uses"]
                action, _, version = ref.strip().partition("@")
                if not action.lower().startswith("actions/"):
                    continue
                seen.add(action)
                expected = NODE24.get(action)
                if expected != version:
                    errors.append(f"{path}: unverified action {ref}, expected {expected or 'a reviewed Node 24 ref'}")
        for action in required.get(name, set()) - seen:
            errors.append(f"{path}: missing {action}")
    return errors


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    python_job = {"actions/checkout", "actions/setup-python"}
    errors = check(Path(sys.argv[1]) / ".github/workflows", {
        "project-check.yml": python_job,
        "sdlc-hygiene.yml": python_job,
        "l3-stability.yml": python_job | {"actions/github-script"},
    })
    errors += check(root / "references/templates/workflows", {
        "agent-evals.yml": {"actions/checkout", "actions/upload-artifact"},
        "bands.yml": {"actions/checkout"},
        "intent-to-spec.yml": {"actions/checkout"},
        "sdlc-gates.yml": {"actions/checkout"},
    })
    errors += check(root / ".github/workflows", {
        "ci.yml": {"actions/checkout"},
        "release.yml": {"actions/checkout"},
        "validate-release.yml": {"actions/checkout"},
        "verify-template.yml": python_job,
    })
    if errors:
        sys.exit("\n".join(errors))
    print("Node 24 action refs verified in generated, reference and CI workflows")
