"""Exercise the isolated CLI against real temporary trees and Git histories."""
import os
import runpy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/feature_map_check.py"
MAP = """source_roots:
  - src
features:
  api:
    paths:
      - src/**/*.py
    verify_cmd: make test
    surface: API
    evidence_kind: tests
"""


class FeatureMapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        reader = runpy.run_path(str(SCRIPT.with_name("broomva_paths.py")))
        self.config = self.root / reader["repo_rels"]("repo.feature_map")[-1]
        self.config.parent.mkdir()
        self.config.write_text(MAP)
        (self.root / "src").mkdir()
        (self.root / "src/main.py").write_text("x = 1\n")

    def check(self, *args, code=0, script=SCRIPT):
        result = subprocess.run([sys.executable, "-I", str(script), *args], cwd=self.root,
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return result.stderr + result.stdout

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                        *args], cwd=self.root, env=self.env, capture_output=True, check=True)

    def test_unsupported_yaml_commands(self):
        for marker in ("|-", ">+", "|2-", ">-2", "|+ # blank", "*missing", "123", "1.2", "-3e2", "0xFF"):
            self.config.write_text(MAP.replace("make test", marker))
            self.check(code=1)

    def test_block_fields_require_space_before_value(self):
        for field in ("verify_cmd", "surface", "evidence_kind"):
            self.config.write_text(MAP.replace(field + ": ", field + ":"))
            self.check(code=1)

    def test_required_fields_and_each_glob(self):
        for field, value in (("verify_cmd", "make test"), ("surface", "API"), ("evidence_kind", "tests")):
            for replacement in ("", f"    {field}: '  '", f"    {field}: # missing"):
                self.config.write_text(MAP.replace(f"    {field}: {value}", replacement))
                self.assertIn(field, self.check(code=1))
        self.config.write_text(MAP.replace("    verify", "      - src/none.*\n    verify"))
        self.assertIn("matches no files", self.check(code=1))

    def test_glob_boundaries(self):
        self.check("--diff-files", "src/main.py", "src/deep/name.py", "src2/name.js")
        self.config.write_text(MAP.replace("**/", ""))
        self.assertIn("no feature", self.check("--diff-files", "src/deep/name.py", code=1))
        self.assertIn("no feature", self.check("--diff-files", "src/new.ts", code=1))

    def test_invalid_paths_and_duplicate_keys(self):
        for bad in ("../src", "/src", "src/../lib", "*", "src: true"):
            self.config.write_text(MAP.replace("- src\n", f"- {bad}\n"))
            self.check(code=1)
        self.config.write_text(MAP + "    verify_cmd: true\n")
        self.assertIn("duplicate", self.check(code=1))
        self.config.write_text(MAP)
        self.check("--diff-files", "../src/main.py", code=1)
        self.check("--base", "HEAD", "--diff-files", "src/main.py", code=2)

    def test_git_names_and_first_push(self):
        self.git("init", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-m", "seed")
        self.check("--base", "0" * 40)
        self.check("--base", "missing", code=2)
        self.git("switch", "-c", "change")
        (self.root / "src/café\nname.ts").write_text("// @ts-ignore\n")
        self.git("add", ".")
        self.git("commit", "-m", "unmapped")
        config = self.root / "invalid-global.config"
        config.write_text("[invalid\n")
        self.env["GIT_CONFIG_GLOBAL"] = str(config)
        for base in ("main", "0" * 40):
            self.assertIn("no feature", self.check("--base", base, code=1))
            self.assertIn("ts-ignore", self.check("--base", base, code=1,
                          script=SCRIPT.with_name("lint_suppression_comments.py")))

    def test_older_reader_resolves_map_independently_of_policy(self):
        script = self.root / SCRIPT.name
        script.write_bytes(SCRIPT.read_bytes())
        paths = SCRIPT.with_name("broomva_paths.py")
        (self.root / paths.name).write_text(paths.read_text() + "\nREPO.pop('feature_map')\n")
        reader = runpy.run_path(str(paths))
        policy = self.root / reader["repo_rels"]("repo.policy")[0]
        policy.parent.mkdir()
        policy.touch()
        self.check(script=script)
        policy.with_name("feature-map.yaml").write_text("invalid")
        self.check(script=script, code=1)

    def test_target_repository_overrides_hook_environment(self):
        self.git("init", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-m", "seed")
        self.git("switch", "-c", "change")
        (self.root / "src/app.ts").write_text("// @ts-ignore\n")
        self.git("add", ".")
        self.git("commit", "-m", "change")
        with tempfile.TemporaryDirectory() as caller:
            self.git("clone", "-q", "--branch", "main", str(self.root), caller)
            self.env.update(GIT_DIR=str(Path(caller) / ".git"), GIT_WORK_TREE=caller,
                            GIT_INDEX_FILE=str(Path(caller) / ".git/index"))
            target = str(self.root)
            self.assertIn("no feature", self.check("--root", target, "--base", "main", code=1))
            lint = SCRIPT.with_name("lint_suppression_comments.py")
            self.assertIn("ts-ignore", self.check("--repo", target, "--base", "main", script=lint, code=1))
            (self.root / "src/main.py").write_text("x = 1  # noqa\n")
            self.assertIn("bare-noqa", self.check("--repo", target, "--worktree", script=lint, code=1))

    def test_move_checks_destination_and_allows_retiring_old_glob(self):
        self.git("init", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-m", "seed")
        self.git("switch", "-c", "move")
        self.git("mv", "src/main.py", "src/app.ts")
        self.config.write_text(MAP.replace("src/**/*.py", "src/app.ts"))
        self.git("commit", "-am", "move")
        self.check("--base", "main")

    def test_starter_map_and_no_command_execution(self):
        (self.root / "scripts").mkdir()
        (self.root / "scripts/setup-project.sh").touch()
        starter = (REPO / "assets/templates/feature-map.yaml").read_text()
        self.config.write_text(starter.replace("python3 -I scripts/feature_map_check.py", "touch sentinel"))
        self.check("--diff-files", "scripts/setup-project.sh")
        self.assertFalse((self.root / "sentinel").exists())
        self.check("--diff-files", "src/main.py", code=1)


if __name__ == "__main__":
    unittest.main()
