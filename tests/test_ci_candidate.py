"""A green status alone cannot supply the revision a job exercised."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ci_candidate as ci


class Candidate(unittest.TestCase):
    def setUp(self):
        self.env = dict(GITHUB_EVENT_NAME="pull_request", GITHUB_SHA="a"*40, GITHUB_RUN_ID="51",
                        GITHUB_REPOSITORY="demo/project", GITHUB_JOB="tests", GITHUB_RUN_ATTEMPT="2")
        self.parents = ["b"*40, "c"*40]
        self.event = {"pull_request": {"base": {"sha": self.parents[0]}, "head": {"sha": self.parents[1]}}}
        self.objects = ("a"*40, "d"*40, self.parents)
        self.identity = ci.candidate(self.env, self.event, self.objects)

    def test_wrong_parent_order_stale_head_and_wrong_push(self):
        for parents in (self.parents[::-1], self.parents[:1], [self.parents[0], "f"*40]):
            with self.assertRaises(ValueError):
                ci.candidate(self.env, self.event, (*self.objects[:2], parents))
        with self.assertRaises(ValueError):
            ci.candidate(dict(self.env, GITHUB_SHA="f"*40), self.event, self.objects)
        env = dict(self.env, GITHUB_EVENT_NAME="push")
        self.assertEqual(ci.candidate(env, {"after": "a"*40}, self.objects)["event"], "push")
        with self.assertRaises(ValueError):
            ci.candidate(env, {"after": "f"*40}, self.objects)

    def test_roster_partial_reruns_and_conflicts(self):
        batch = {job: dict(result="success", outputs=dict(receipt=ci.encode(ci.receipt(self.identity, job, 1))))
                 for job in ci.JOBS}
        self.assertEqual(len(ci.collect(self.identity, 2, batch)), 5)
        for change in (dict(attempt=3), dict(attempt=True), dict(candidate="e"*40), dict(run="52"),
                       dict(tree="e"*40), dict(job="doctor"), dict(repository="other/project")):
            bad = deepcopy(batch)
            bad["tests"]["outputs"]["receipt"] = ci.encode(dict(ci.receipt(self.identity, "tests", 2), **change))
            with self.assertRaises(ValueError):
                ci.collect(self.identity, 2, bad)
        batch["lint"]["result"] = "cancelled"
        with self.assertRaises(ValueError):
            ci.collect(self.identity, 2, batch)
        del batch["lint"]
        with self.assertRaises(ValueError):
            ci.collect(self.identity, 2, batch)

    def test_changed_job_cannot_publish_a_receipt(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ci, "checkout", return_value=self.objects):
            event, output = Path(tmp)/"event", Path(tmp)/"output"
            event.write_text(json.dumps(self.event))
            env = dict(self.env, GITHUB_EVENT_PATH=str(event), GITHUB_OUTPUT=str(output))
            ci.main(env, "start")
            line = output.read_text()
            with self.assertRaises(ValueError):
                ci.main(dict(env, INITIAL_RECEIPT="different"), "finish")
            self.assertEqual(output.read_text(), line)
            with redirect_stdout(io.StringIO()) as log:
                ci.main(dict(env, INITIAL_RECEIPT=line.strip().split("=", 1)[1]), "finish")
            self.assertIn("BSTACK_CI_RECEIPT ", log.getvalue())
            self.assertEqual(output.read_text(), line * 2)

    def test_failed_suite_survives_a_long_log_and_empty_is_not_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            def run():
                return subprocess.run(["bash", str(ROOT/"scripts/run-ci-suites.sh"), tmp],
                                      text=True, capture_output=True)
            self.assertNotEqual(run().returncode, 0)
            first = Path(tmp) / "a failing.test.sh"
            first.write_text("exit 2\n")
            (Path(tmp) / "later.test.sh").write_text("printf '%40000s' later\n")
            result = run()
            self.assertNotEqual(result.returncode, 0)
            self.assertGreater(len(result.stdout), 32000)
            self.assertIn("Suites executed: 2, failed: 1", result.stdout[-500:])
            self.assertIn(f"Failed suite: {first}", result.stdout[-500:])
            first.write_text("exit 0\n")
            self.assertEqual(run().returncode, 0)

    def test_merge_parents_survive_depth_one_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "origin"
            shallow = Path(tmp) / "shallow"

            def git(*args, data=b""):
                return subprocess.check_output(["git", "-c", "user.name=Fixture", "-c",
                    "user.email=test@example.org", *args], cwd=repo, input=data).decode().strip()

            repo.mkdir()
            git("init", "-q")
            tree = git("mktree")
            a, b = (git("commit-tree", tree, "-m", subject) for subject in ("base", "head"))
            merge = git("commit-tree", tree, "-p", a, "-p", b, "-m", "merge")
            git("update-ref", "HEAD", merge)
            git("clone", "--quiet", "--depth=1", repo.as_uri(), str(shallow))
            with patch.dict(os.environ, GIT_DIR=str(shallow/".git")):
                self.assertEqual(ci.checkout(), (merge, tree, [a, b]))


if __name__ == "__main__":
    unittest.main()
