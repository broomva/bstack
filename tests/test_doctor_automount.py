"""The annotation walker must not enumerate a system automount while reading text."""
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

doctor = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/doctor-worktree-entries.py"))
read = doctor["read_entry"]
namespace = read.__globals__


class Automount(unittest.TestCase):
    def test_inner_slash_can_never_request_a_directory_listing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            mount = root / "auto"
            mount.mkdir()
            link = root / "alias"
            link.symlink_to(mount)
            local = root / "automatic"
            local.mkdir()
            hook = local / "hook"
            hook.touch()
            identity = doctor["identity"](mount.stat())
            listing = doctor["os"].listdir

            def guarded(folder):
                if Path(folder).samefile(mount):
                    self.fail("attempted to list the automount")
                return listing(folder)

            with patch.dict(namespace, automount_roots=lambda: {identity}), patch("os.listdir", guarded):
                # An internal suffix is only speculative. An explicit path deserves a diagnostic.
                self.assertEqual(read([str(root) + str(mount / "file")], root), ([], []))
                for folder in (mount, link):
                    self.assertTrue(read([str(folder / "file")], root)[1])
                self.assertEqual(read([str(hook)], root), ([str(hook)], []))

    def test_darwin_mount_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()
            output = f"map auto_home on {path} (autofs, automounted, nobrowse)\n"
            with patch("sys.platform", "darwin"), patch("subprocess.check_output", return_value=output):
                self.assertIn(doctor["identity"](path.stat()), doctor["automount_roots"].__wrapped__())


if __name__ == "__main__":
    unittest.main()
