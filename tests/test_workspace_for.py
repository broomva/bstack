"""Workspace discovery and writer regressions, with two disposable home directories."""

import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(os.environ.get("BSTACK_WORKSPACE_TEST_REPO", Path(__file__).resolve().parents[1]))
SCRIPTS = REPO / "scripts"
PATHS = runpy.run_path(str(SCRIPTS / "broomva_paths.py"))
CONTROL = PATHS["REPO_LEGACY_DIR"]
MACHINE = PATHS["REPO_DIR"]
SENSOR = SCRIPTS / "leverage-sensor.py"
SHIP = SCRIPTS / "leverage-ship-sensor.py"
WAKEUP = SCRIPTS / "knowledge-wakeup-hook.sh"
L3 = SCRIPTS / "l3-stability-pretool-hook.sh"
GUARD = REPO / "hooks" / "bstack-hook-guard.sh"
L3_EDIT = '{"tool_name":"Edit","tool_input":{"file_path":"AGENTS.md"}}'


class WorkspaceFor(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="bstack-workspace-for-")
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name).resolve()
        self.home = self.make_dir("ActualHome")
        self.account = self.make_dir("AccountHome")
        self.cwd = self.make_dir("cwd")
        self.env = dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(self.tmp),
                        CLAUDE_TRANSCRIPTS=str(self.tmp / "*.jsonl"))
        for key in (*PATHS["WORKSPACE_ENV"], "GIT_DIR", "GIT_WORK_TREE", "CDPATH"):
            self.env.pop(key, None)

        # Change the password lookup inside each isolated interpreter, including
        # the interpreters called by hooks. The override lives in this harness.
        launcher = self.tmp / "with-test-account.py"
        launcher.write_text(
            "import os, pwd, runpy, sys\n"
            "from types import SimpleNamespace\n"
            "pwd.getpwuid = lambda uid: SimpleNamespace(pw_dir=os.environ['WORKSPACE_TEST_ACCOUNT'])\n"
            "sys.argv = [arg for arg in sys.argv[1:] if arg not in ('-I', '-B')]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n"
        )
        bin_dir = self.make_dir("bin")
        self.python = bin_dir / "python3"
        self.python.write_text(
            '#!/bin/bash\nexec "$WORKSPACE_TEST_PYTHON" -I -B "$WORKSPACE_TEST_LAUNCHER" "$@"\n'
        )
        self.python.chmod(0o755)
        self.env.update(PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                        WORKSPACE_TEST_PYTHON=sys.executable, WORKSPACE_TEST_LAUNCHER=str(launcher),
                        WORKSPACE_TEST_ACCOUNT=str(self.account))
        self.fixture = self.tmp / "prs.json"
        self.fixture.write_text("[]")

    def make_dir(self, name, governed=False):
        path = self.tmp / name
        path.mkdir(parents=True)
        if governed:
            (path / CONTROL).mkdir()
        return path

    def invoke(self, *command, cwd=None, input=None, **env):
        child_env = self.env.copy()
        for key, value in env.items():
            if value is None:
                child_env.pop(key, None)
            else:
                child_env[key] = str(value)
        return subprocess.run(command, cwd=cwd or self.cwd, env=child_env, input=input,
                              capture_output=True, text=True, timeout=15)

    def init_git(self, root):
        result = self.invoke("git", "init", "-q", cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)

    def sensor(self, script, *args, **kwargs):
        config = ("--config-json", '{"repos": []}') if script == SHIP else ()
        return self.invoke(self.python, "-I", script, *config, *args, **kwargs)

    def refused(self, result, reason, *, closure=False):
        self.assertEqual(result.returncode, 1, result)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["reason"], reason)
        if closure:
            self.assertIs(payload["closed"], False)
            self.assertIs(payload["sensor_live"], False)
        else:
            self.assertIsNone(payload["workspace"])

    def silent(self, result):
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""), result)

    def assert_no_state(self, root):
        self.assertFalse((root / CONTROL / "leverage-state.json").exists())
        self.assertFalse((root / CONTROL / "leverage-metrics.jsonl").exists())
        self.assertFalse((root / CONTROL / "leverage-ship-state.json").exists())
        self.assertFalse((root / CONTROL / "audit").exists())

    def test_home_cwd(self):
        (self.home / CONTROL).mkdir()  # still refuse a home with an old state directory
        self.refused(self.sensor(SENSOR, "--json", cwd=self.home), "home-implicit")
        self.refused(self.sensor(SHIP, "--json", cwd=self.home), "home-implicit")
        self.refused(self.sensor(SENSOR, "--closure", cwd=self.home), "home-implicit", closure=True)
        self.silent(self.sensor(SENSOR, "--throttle", "10", cwd=self.home))
        self.silent(self.sensor(SHIP, "--throttle", "10", cwd=self.home))
        self.silent(self.invoke("bash", GUARD, "printf", "ran", cwd=self.home))
        self.silent(self.invoke("bash", WAKEUP, cwd=self.home))
        self.assert_no_state(self.home)

    def test_machine_root_is_not_a_marker(self):
        self.make_dir(f"ActualHome/{MACHINE}")
        self.refused(self.sensor(SENSOR, "--json", cwd=self.home), "home-implicit")
        self.assertFalse((self.home / CONTROL).exists())
        # Also exercise marker detection independently of the home identity gate.
        machine = self.make_dir(f"cwd/{MACHINE}")
        self.refused(self.sensor(SENSOR, "--json", BROOMVA_HOME=machine), "none")
        self.silent(self.invoke("bash", GUARD, "printf", "ran", BROOMVA_HOME=machine))
        self.assertFalse((self.cwd / CONTROL).exists())

    def test_case_insensitive_home_alias(self):
        alias = self.tmp / "actualhome"
        if alias.exists():  # APFS default case-insensitive volume
            self.refused(self.sensor(SENSOR, "--workspace", alias, "--json"), "home-explicit")
            return

        # Replay the alias's filesystem operations on a case-sensitive CI volume.
        realpath, samefile = os.path.realpath, os.path.samefile
        alias.mkdir()

        def filesystem_samefile(left, right):
            return samefile(self.home if left == alias else left, right)

        with mock.patch.dict(os.environ, self.env, clear=True), \
             mock.patch("pwd.getpwuid", return_value=SimpleNamespace(pw_dir=self.account)), \
             mock.patch("os.path.samefile", side_effect=filesystem_samefile):
            self.assertEqual(realpath(alias), str(alias))
            self.assertEqual(PATHS["workspace_for"](alias), (None, "home-explicit"))

    def test_dotfiles_git_top_level(self):
        (self.home / CONTROL).mkdir()
        child = self.make_dir("ActualHome/nested", governed=True)
        self.init_git(self.home)
        self.refused(self.sensor(SENSOR, "--json", cwd=child), "home-implicit")
        self.refused(self.sensor(SHIP, "--json", cwd=child), "home-implicit")
        self.assert_no_state(self.home)
        self.assert_no_state(child)

    def test_explicit_symlink_home(self):
        alias = self.tmp / "home-link"
        alias.symlink_to(self.home, target_is_directory=True)
        for script in (SENSOR, SHIP):
            with self.subTest(script=script.name):
                self.refused(self.sensor(script, "--json", "--workspace", alias), "home-explicit")
                self.refused(self.sensor(script, "--json", BROOMVA_WORKSPACE=alias), "home-explicit")
        self.refused(self.sensor(SHIP, "--json", "--fixture", self.fixture, BROOMVA_WORKSPACE=alias),
                     "home-explicit")
        self.refused(self.sensor(SHIP, "--json", "--no-store", "--workspace", alias), "home-explicit")
        self.assertFalse((self.home / CONTROL).exists())

    def test_relative_workspace_ignores_cdpath(self):
        local = self.make_dir("cwd/relative", governed=True)
        decoy = self.make_dir("decoy/relative", governed=True)
        env = {"CDPATH": decoy.parent, "BROOMVA_WORKSPACE": "relative"}
        proof = self.invoke("bash", "-c", 'cd "$BROOMVA_WORKSPACE" && pwd -P', **env)
        self.assertEqual(proof.stdout.splitlines()[-1], str(decoy))
        result = self.invoke("bash", L3, input=L3_EDIT, **env)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(json.loads(result.stdout)["decision"], "approve")
        self.assertTrue((local / CONTROL / "audit" / "l3-edits.jsonl").is_file())
        self.assert_no_state(decoy)

    def test_password_home_with_unset_or_redirected_home(self):
        (self.account / CONTROL).mkdir()
        for home in (None, self.home):
            with self.subTest(home=home):
                self.refused(self.sensor(SENSOR, "--json", cwd=self.account, HOME=home), "home-implicit")
                self.refused(self.sensor(SHIP, "--json", "--workspace", self.account, HOME=home),
                             "home-explicit")
        self.assert_no_state(self.account)

    def test_git_top_level_preserves_final_space(self):
        repo = self.make_dir("repo with trailing space ")
        nested = self.make_dir(f"{repo.name}/nested")
        self.init_git(repo)
        result = self.sensor(SENSOR, "--json", cwd=nested)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(json.loads(result.stdout)["workspace"], str(repo))
        self.assertTrue((repo / CONTROL / "leverage-state.json").is_file())

    def test_l3_preserves_final_newline_in_workspace(self):
        (self.home / CONTROL).mkdir()
        workspace = self.make_dir(f"{self.home.name}\n", governed=True)
        result = self.invoke("bash", L3, input=L3_EDIT, BROOMVA_WORKSPACE=workspace)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(json.loads(result.stdout)["decision"], "approve")
        self.assertTrue((workspace / CONTROL / "audit" / "l3-edits.jsonl").is_file())
        self.assert_no_state(self.home)

    def test_symlink_parent_is_physical(self):
        target = self.make_dir("ActualHome/deep")
        (self.cwd / "link").symlink_to(target, target_is_directory=True)
        self.refused(self.sensor(SENSOR, "--json", "--workspace", "link/.."), "home-explicit")
        self.assertFalse((self.home / CONTROL).exists())
        self.assertFalse((self.cwd / CONTROL).exists())

    def test_l3_chooses_workspace_before_auditing(self):
        (self.home / CONTROL).mkdir()
        self.silent(self.invoke("bash", L3, input=L3_EDIT, cwd=self.home))
        self.silent(self.invoke("bash", L3, input=L3_EDIT, BROOMVA_WORKSPACE=self.home))
        self.assert_no_state(self.home)
        governed = self.make_dir("governed", governed=True)
        result = self.invoke("bash", L3, input=L3_EDIT, cwd=governed)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(json.loads(result.stdout)["decision"], "approve")
        log = governed / CONTROL / "audit" / "l3-edits.jsonl"
        self.assertEqual(json.loads(log.read_text())["file"], "AGENTS.md")

    def test_read_only_ship_runs_without_workspace(self):
        for cwd in (self.cwd, self.home):
            for args in (("--fixture", self.fixture), ("--no-store",)):
                with self.subTest(cwd=cwd, args=args):
                    result = self.invoke(self.python, "-I", SHIP, "--json", *args, cwd=cwd)
                    self.assertEqual(result.returncode, 0, result)
                    self.assertIn("m6s_meta_work_ship_ratio", json.loads(result.stdout))
        self.assertFalse((self.cwd / CONTROL).exists())
        self.assertFalse((self.home / CONTROL).exists())

    def test_missing_registry_reports_error_even_in_hooks(self):
        install = self.make_dir("install")
        (install / "lib").mkdir()
        shutil.copy(SCRIPTS / "lib" / "broomva-paths.sh", install / "lib")
        for script in (SENSOR, SHIP, WAKEUP, L3):
            shutil.copy(script, install)
        for script in (SENSOR, SHIP):
            result = self.invoke(self.python, install / script.name, "--throttle", "10")
            self.assertEqual(result.returncode, 0, result)
            self.assertIn("broomva_paths.py", result.stderr)
        for script in (WAKEUP, L3):
            result = self.invoke("bash", install / script.name, input=L3_EDIT)
            self.assertEqual(result.returncode, 0, result)
            self.assertIn("broomva_paths.py", result.stderr)


if __name__ == "__main__":
    unittest.main()
