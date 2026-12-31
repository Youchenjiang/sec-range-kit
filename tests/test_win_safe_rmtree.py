"""scripts/win-safe-rmtree.ps1 deletes for good: check what it removes and, above all, what it leaves alone."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "win-safe-rmtree.ps1"


@unittest.skipUnless(os.name == "nt" and shutil.which("powershell"), "a Windows PowerShell script")
class SafeRmtreeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.target, self.outside = self.root / "target", self.root / "outside"
        self.target.mkdir()
        self.outside.mkdir()
        (self.outside / "keep.txt").write_text("keep", encoding="utf-8")
        (self.target / "a.txt").write_text("a", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def junction(link, to):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(to)], capture_output=True, check=True)

    @staticmethod
    def run_script(path, *args):
        argv = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "-Path", str(path)]
        return subprocess.run(argv + list(args), capture_output=True, text=True, timeout=120, check=False)

    def test_dry_run_deletes_nothing(self):
        r = self.run_script(self.target)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.target / "a.txt").exists())

    def test_a_junction_is_removed_but_not_followed(self):
        self.junction(self.target / "link", self.outside)
        r = self.run_script(self.target, "-Execute")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(self.target.exists())
        self.assertTrue((self.outside / "keep.txt").exists())

    def test_a_target_that_is_a_junction_leaves_what_it_points_to(self):
        link = self.root / "alias"
        self.junction(link, self.outside)
        r = self.run_script(link, "-Execute")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.lexists(link))
        self.assertTrue((self.outside / "keep.txt").exists())

    def test_long_paths_and_read_only_files_go(self):
        deep = "\\\\?\\" + str(self.target) + ("\\" + "d" * 60) * 5
        os.makedirs(deep)
        with open(deep + "\\f.txt", "w", encoding="utf-8") as handle:
            handle.write("x")
        os.chmod(deep + "\\f.txt", 0o400)
        r = self.run_script(self.target, "-Execute")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(self.target.exists())

    def test_nothing_is_deleted_when_the_tree_cannot_be_listed(self):
        locked = self.target / "z-locked"
        locked.mkdir()
        user = os.environ["USERNAME"]
        subprocess.run(["icacls", str(locked), "/deny", f"{user}:(RD)"], capture_output=True, check=True)
        try:
            r = self.run_script(self.target, "-Execute")
        finally:
            subprocess.run(["icacls", str(locked), "/remove:d", user], capture_output=True, check=True)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertTrue((self.target / "a.txt").exists())


if __name__ == "__main__":
    unittest.main()
