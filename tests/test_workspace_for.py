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
L2 = SCRIPTS / "l2-promotion-audit-hook.sh"
BUDGET = SCRIPTS / "compute-budget-status.sh"
BRIDGE = SCRIPTS / "conversation-bridge-hook.sh"
STAMP = SCRIPTS / "ask-origin-stamp-hook.sh"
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
                        BSTACK_BRIDGE_COOLDOWN="0", CLAUDE_TRANSCRIPTS=str(self.tmp / "*.jsonl"))
        for key in (*PATHS["WORKSPACE_ENV"], "GIT_DIR", "GIT_WORK_TREE", "CDPATH", "CLAUDE_PROJECT_DIR",
                    "CLAUDE_PLUGIN_ROOT", "BROOMVA_HOME"):
            self.env.pop(key, None)

        # Change the password lookup inside each isolated interpreter, including
        # the interpreters called by hooks. The override lives in this harness.
        launcher = self.tmp / "with-test-account.py"
        launcher.write_text(
            "import os, pwd, runpy, sys\n"
            "from types import SimpleNamespace\n"
            "pwd.getpwuid = lambda uid: SimpleNamespace(pw_dir=os.environ['WORKSPACE_TEST_ACCOUNT'], pw_name='fixture')\n"
            "sys.argv = sys.argv[1:]\n"
            "while sys.argv[0] in ('-I', '-B'): sys.argv.pop(0)\n"
            "if sys.argv[0] == '-':\n"
            "    exec(compile(sys.stdin.read(), '<stdin>', 'exec'), {'__name__': '__main__'})\n"
            "elif sys.argv[0] == '-c':\n"
            "    code = sys.argv.pop(1)\n"
            "    exec(compile(code, '<string>', 'exec'), {'__name__': '__main__'})\n"
            "else:\n"
            "    runpy.run_path(sys.argv[0], run_name='__main__')\n"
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

    def test_l2_audit_refuses_home_and_records_in_governed_workspace(self):
        args = ("bash", L2, "--slug=example", "--type=concept", "--score=7")
        self.silent(self.invoke(*args, cwd=self.home))
        self.assertFalse((self.home / CONTROL).exists())
        workspace = self.make_dir("promotion-audit", governed=True)
        result = self.invoke(*args, cwd=workspace)
        self.assertEqual(result.returncode, 0, result)
        log = workspace / CONTROL / "audit" / "l2-promotions.jsonl"
        self.assertEqual(json.loads(log.read_text())["slug"], "example")

    def test_budget_trend_refuses_home_but_read_only_status_works(self):
        refusal = self.invoke("bash", BUDGET, "--trend", cwd=self.home)
        self.assertEqual(refusal.returncode, 2, refusal)
        self.assertIn("home-implicit", refusal.stderr)
        self.assertFalse((self.home / CONTROL).exists())
        readonly = self.invoke("bash", BUDGET, "--json", cwd=self.home)
        self.assertIn(readonly.returncode, (0, 1), readonly)
        self.assertNotIn("trend", json.loads(readonly.stdout))
        workspace = self.make_dir("budget-trend", governed=True)
        result = self.invoke("bash", BUDGET, "--trend", "--workspace=" + str(workspace), cwd=self.home)
        self.assertIn(result.returncode, (0, 1), result)
        self.assertIn("trend", json.loads(result.stdout))
        self.assertTrue((workspace / CONTROL / "audit" / "composite-omega-history.jsonl").is_file())

    def test_bridge_refuses_both_homes_and_prefers_project_directory(self):
        args = ("bash", BRIDGE)
        payload = '{"session_id":"bridge-round-two"}'
        self.silent(self.invoke(*args, cwd=self.home, input=payload))
        configured = self.make_dir("configured")
        alias = self.tmp / "project-link"
        alias.symlink_to(self.account, target_is_directory=True)
        self.silent(self.invoke(*args, input=payload, CLAUDE_PROJECT_DIR=alias, BROOMVA_WORKSPACE=configured))
        for root in (self.home, self.account, configured):
            self.assertFalse((root / "docs").exists())
        project = self.make_dir("project")
        self.silent(self.invoke(*args, cwd=self.home, input=payload, CLAUDE_PROJECT_DIR=project,
                                BROOMVA_WORKSPACE=configured))
        log = project / "docs" / "conversations" / "Conversations.md"
        self.assertIn("session bridge-round-two", log.read_text())
        self.assertFalse((configured / "docs").exists())

    def test_bridge_deployed_by_bootstrap_can_write(self):
        workspace = self.make_dir("bootstrapped")
        result = self.invoke("bash", SCRIPTS / "bootstrap.sh", workspace,
                             BSTACK_SKIP_SKILLS=1, BSTACK_SKIP_RCS=1)
        self.assertEqual(result.returncode, 0, result)
        bridge = workspace / "scripts" / BRIDGE.name
        self.silent(self.invoke("bash", bridge, cwd=workspace, input='{"session_id":"deployed-bridge"}'))
        log = workspace / "docs" / "conversations" / "Conversations.md"
        self.assertIn("session deployed-bridge", log.read_text())

    def test_onboard_refuses_a_home_before_editing_its_existing_primer(self):
        primer = self.home / "AGENTS.md"
        original = "## Dogfood Plan (Stack: TBD)\n"
        primer.write_text(original)
        result = self.invoke("bash", SCRIPTS / "onboard.sh", "--workspace=" + str(self.home),
                             "--skip-prompts", cwd=self.home, BSTACK_SKIP_SKILLS=1, BSTACK_SKIP_RCS=1,
                             BSTACK_STATE_DIR=self.home / ".bstack",
                             BROOMVA_STATE_DIR=self.home / ".config" / "bstack")
        self.assertEqual(result.returncode, 2, result)
        self.assertIn("bstack onboard: workspace refused (home-explicit)", result.stderr)
        self.assertEqual(primer.read_text(), original)
        self.assertEqual(set(self.home.iterdir()), {primer})

    def test_postinstall_precommit_reindexes_only_a_valid_workspace(self):
        workspace = self.make_dir("postinstalled")
        self.make_dir(f"{self.home.name}/.claude")
        self.init_git(workspace)
        result = self.invoke("bash", SCRIPTS / "postinstall.sh", workspace, cwd=workspace)
        self.assertEqual(result.returncode, 0, result)
        self.init_git(self.home)
        (self.home / CONTROL).mkdir()
        (self.home / "scripts").mkdir()
        shutil.copy(workspace / "scripts" / "broomva_paths.py", self.home / "scripts")
        hook = workspace / ".githooks" / "pre-commit"
        for root in (workspace, self.home):
            with self.subTest(root=root):
                for name in ("AGENTS.md", "CLAUDE.md", "METALAYER.md"):
                    (root / name).touch()
                (root / CONTROL / "policy.yaml").touch()
                (root / "scripts" / "conversation-history.py").write_text(
                    "from pathlib import Path\nPath('docs/conversations/Conversations.md').touch()\n"
                )
                docs = root / "docs" / "conversations"
                docs.mkdir(parents=True)
                (docs / "receipt.md").touch()
                result = self.invoke("git", "add", "docs/conversations/receipt.md", cwd=root)
                self.assertEqual(result.returncode, 0, result)
                result = self.invoke("bash", hook, cwd=root)
                self.assertEqual(result.returncode, 0, result)
                self.assertEqual((docs / "Conversations.md").exists(), root == workspace)

    def test_workspace_setup_commands_refuse_home(self):
        commands = (
            ("bstack bootstrap", ("bash", SCRIPTS / "bootstrap.sh")),
            ("bstack repair", ("bash", SCRIPTS / "repair.sh", "--apply-all")),
            ("bstack migrate", ("bash", SCRIPTS / "migrate.sh", "--apply-all")),
            ("install-l3-stability", ("bash", SCRIPTS / "install-l3-stability.sh")),
            ("install-rcs-stability", ("bash", SCRIPTS / "install-rcs-stability.sh")),
            ("bstack postinstall", ("bash", SCRIPTS / "postinstall.sh")),
            ("bstack revamp", ("bash", SCRIPTS / "revamp.sh")),
            ("arcan-skills-sync", ("bash", SCRIPTS / "arcan-skills-sync.sh")),
            ("verification_contracts.py: error",
             (self.python, "-I", SCRIPTS / "verification_contracts.py", "install")),
            ("bstack cross-review: error",
             (self.python, "-I", SCRIPTS / "cross-review.py", "1", "--repo", "fixture/repo", "--no-codex")),
        )
        self.init_git(self.home)
        before = set(self.home.iterdir())
        for label, command in commands:
            with self.subTest(command=command):
                result = self.invoke(*command, cwd=self.home, BSTACK_SKIP_SKILLS=1, BSTACK_SKIP_RCS=1)
                self.assertNotEqual(result.returncode, 0, result)
                self.assertIn(f"{label}: workspace refused (home-", result.stderr)
                self.assertEqual(set(self.home.iterdir()), before)

    def test_ask_stamp_refuses_home(self):
        scripts = self.make_dir("stamp-plugin/scripts")
        (scripts / "ask_ledger.py").write_text(
            "import sys\nfrom pathlib import Path\n"
            "with Path(sys.argv[2]).open('a') as out: out.write('# stamped\\n')\n"
        )
        workspace = self.make_dir("stamp-workspace", governed=True)

        def stamp(root):
            asks = root / CONTROL / "asks"
            asks.mkdir(parents=True, exist_ok=True)
            ask = asks / "example.yaml"
            ask.write_text("arc: example\n")
            result = self.invoke("bash", STAMP, cwd=root, PASEO_AGENT_ID="fixture",
                                 CLAUDE_PLUGIN_ROOT=scripts.parent,
                                 input=json.dumps({"tool_name": "Write", "tool_input": {"file_path": str(ask)}}))
            self.silent(result)
            return ask.read_text()

        self.assertEqual(stamp(self.home), "arc: example\n")
        self.assertEqual(stamp(workspace), "arc: example\n# stamped\n")

    def test_symlinked_control_directories_cannot_route_writers_into_home(self):
        control_home = self.make_dir(f"{self.home.name}/{CONTROL}")
        for marker, target in ((CONTROL, self.home), (CONTROL, control_home), (MACHINE, control_home)):
            with self.subTest(marker=marker, target=target):
                workspace = self.make_dir(f"linked-{marker}-{target.name}")
                (workspace / marker).symlink_to(target, target_is_directory=True)
                if marker == MACHINE:
                    (workspace / CONTROL).mkdir()
                self.refused(self.sensor(SENSOR, "--json", cwd=workspace), "none")
                self.init_git(workspace)
                self.refused(self.sensor(SENSOR, "--json", cwd=workspace), "none")
                self.refused(self.sensor(SHIP, "--json", "--workspace", workspace), "none")
                self.assert_no_state(workspace)
        self.assert_no_state(self.home)
        self.assertEqual(set(control_home.iterdir()), set())
        self.assertEqual(set(self.home.iterdir()), {control_home})

    def test_guard_rejects_an_ungoverned_git_repo(self):
        root = self.make_dir("guard-git")
        self.init_git(root)
        command = ("bash", GUARD, "touch", "guard-ran")
        self.silent(self.invoke(*command, cwd=root))
        self.assertEqual({p.name for p in root.iterdir()}, {".git"})
        (root / CONTROL).mkdir()
        self.silent(self.invoke(*command, cwd=root))
        self.assertTrue((root / "guard-ran").is_file())

    def test_guard_resolves_relative_script_with_cdpath_set(self):
        install = self.make_dir("relative-install", governed=True)
        (install / "hooks").mkdir()
        shutil.copy(GUARD, install / "hooks")
        self.copy_registry(install / "scripts")
        decoy = self.make_dir("decoy/hooks")
        result = self.invoke("bash", "hooks/" + GUARD.name, "printf", "ran", cwd=install, CDPATH=decoy.parent)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "ran", ""), result)

    def test_l3_rejects_an_ungoverned_git_repo(self):
        root = self.make_dir("l3-git")
        self.init_git(root)
        self.silent(self.invoke("bash", L3, cwd=root, input=L3_EDIT))
        self.assertEqual({p.name for p in root.iterdir()}, {".git"})

    def copy_registry(self, scripts):
        shutil.copytree(SCRIPTS / "lib", scripts / "lib")
        shutil.copy(SCRIPTS / "broomva_paths.py", scripts)

    def wakeup_with_probe(self):
        scripts = self.make_dir("wakeup-install/scripts")
        self.copy_registry(scripts)
        shutil.copy(WAKEUP, scripts)
        (scripts / SENSOR.name).write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "Path('wakeup-ran').touch()\nprint(json.dumps(sys.argv[2]))\n"
        )
        return scripts / WAKEUP.name

    def test_wakeup_rejects_an_ungoverned_git_repo(self):
        hook = self.wakeup_with_probe()
        root = self.make_dir("wakeup-git")
        self.init_git(root)
        self.silent(self.invoke("bash", hook, cwd=root))
        self.assertEqual({p.name for p in root.iterdir()}, {".git"})
        (root / CONTROL).mkdir()
        result = self.invoke("bash", hook, cwd=root)
        self.assertEqual(json.loads(result.stdout), str(root))
        self.assertTrue((root / "wakeup-ran").is_file())

    def test_wakeup_preserves_final_newline_in_workspace(self):
        hook = self.wakeup_with_probe()
        workspace = self.make_dir("wakeup-newline\n", governed=True)
        result = self.invoke("bash", hook, BROOMVA_WORKSPACE=workspace)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual(json.loads(result.stdout), str(workspace))

    def test_shell_wrapper_handles_basename_and_hyphen_path(self):
        lib = SCRIPTS / "lib"
        fixture = self.make_dir("cwd/-workspace", governed=True)

        def resolve(script, *argv):
            return self.invoke("bash", "-c", script, "bash", *argv, cwd=lib, CDPATH=self.home)

        from_basename = resolve(
            'source broomva-paths.sh; cd -- "$1"; broomva_workspace_for "$2"', self.cwd, fixture.name)
        from_absolute = resolve(
            'source "$1"; cd -- "$2"; broomva_workspace_for --governed "$3"',
            lib / "broomva-paths.sh", self.cwd, fixture.name)
        for result in (from_basename, from_absolute):
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, f"{fixture}\n", ""), result)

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
        # Runtime state follows the path registry. A repo with no legacy control
        # directory is stored under the machine root, keyed by this exact path,
        # trailing space included.
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            os.environ.pop("BROOMVA_HOME", None)
            state = Path(PATHS["repo_path"]("leverage_state", repo))
        self.assertTrue(state.is_file(), state)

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
