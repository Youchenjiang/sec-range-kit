#!/usr/bin/env python3
"""Unit tests for tools/build_runner.py."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TOOLS_DIR = os.path.join(REPO_ROOT, "tools")
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import build_runner


class TestBuildRunner(unittest.TestCase):
    @staticmethod
    def _stage_sees_fast_gate(value, preset=None):
        """Run a stage whose command exits 0 only when RANGEKIT_FAST_GATE equals value."""
        with tempfile.TemporaryDirectory() as tmpdir:
            script = Path(tmpdir) / "check_env.py"
            script.write_text(
                "import os, sys\n"
                f"sys.exit(0 if os.environ.get('RANGEKIT_FAST_GATE') == {value!r} else 1)\n",
                encoding="utf-8",
            )
            saved = os.environ.pop("RANGEKIT_FAST_GATE", None)
            if preset is not None:
                os.environ["RANGEKIT_FAST_GATE"] = preset
            try:
                return build_runner.run_stage("test", f'"{sys.executable}" "{script}"', tmpdir)
            finally:
                os.environ.pop("RANGEKIT_FAST_GATE", None)
                if saved is not None:
                    os.environ["RANGEKIT_FAST_GATE"] = saved

    def test_stage_enables_the_fast_gate_by_default(self):
        self.assertTrue(self._stage_sees_fast_gate("1"))

    def test_caller_can_force_the_full_gate(self):
        self.assertTrue(self._stage_sees_fast_gate("0", preset="0"))

    def test_missing_project_json_returns_zero(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self.assertEqual(0, build_runner.run_all(Path(tmpdir) / "does_not_exist.json"))

    def test_empty_build_config_passes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "project.json"
            p.write_text(json.dumps({"name": "test", "build": {}}), encoding="utf-8")
            self.assertEqual(0, build_runner.run_all(p))

    def test_absent_source_files_skip_gracefully(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "tools" / "project.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps({
                    "name": "test",
                    "build": {
                        "lint": "npm run lint",
                        "test": "npm test",
                        "build": "dotnet build",
                    }
                }),
                encoding="utf-8"
            )
            # Since no package.json and no .sln exists in tmpdir, all should skip cleanly
            self.assertEqual(0, build_runner.run_all(p))

    def test_lint_looks_for_python_outside_excluded_dirs(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for rel in ("tools/helper.py", "tests/test_x.py", "setup.py", ".claude/worktrees/w/a.py"):
                f = root / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("x = 1\n", encoding="utf-8")
            skip, _ = build_runner.should_skip_command("python -m flake8", root)
            self.assertTrue(skip)
            pkg = root / "package_dir" / "mod.py"
            pkg.parent.mkdir()
            pkg.write_text("x = 1\n", encoding="utf-8")
            skip, _ = build_runner.should_skip_command("python -m flake8", root)
            self.assertFalse(skip)

    def test_lint_fails_with_a_hint_when_flake8_is_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            (Path(tmpdir) / "pkg").mkdir()
            (Path(tmpdir) / "pkg" / "mod.py").write_text("x = 1\n", encoding="utf-8")
            with mock.patch("importlib.util.find_spec", return_value=None):
                self.assertFalse(build_runner.run_stage("lint", "python -m flake8", tmpdir))

    def test_failing_command_blocks(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "tools" / "project.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps({
                    "name": "test",
                    "build": {
                        "test": f'"{sys.executable}" -c "exit(1)"'
                    }
                }),
                encoding="utf-8"
            )
            self.assertEqual(1, build_runner.run_all(p))

    def test_successful_command_passes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "tools" / "project.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps({
                    "name": "test",
                    "build": {
                        "test": f'"{sys.executable}" -c "exit(0)"'
                    }
                }),
                encoding="utf-8"
            )
            self.assertEqual(0, build_runner.run_all(p))


if __name__ == "__main__":
    unittest.main()
