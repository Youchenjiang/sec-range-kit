"""The CTF kit's scripts parse, its helpers work and its README links resolve."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from _ps_parse import HAVE_PWSH, parse_failures  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CTF = ROOT / "rangekit" / "ctf"
SETUP_SH = CTF / "setup" / "ctf_setup.sh"
TEMPLATES = sorted((CTF / "templates").glob("*.py"))
BASH = shutil.which("bash")


class CtfKitTests(unittest.TestCase):
    def test_templates_compile(self) -> None:
        self.assertGreaterEqual(len(TEMPLATES), 3)
        for path in TEMPLATES:
            with self.subTest(template=path.name):
                compile(path.read_text(encoding="utf-8"), str(path), "exec")

    def test_crypto_helpers_self_test(self) -> None:
        res = subprocess.run([sys.executable, str(CTF / "templates" / "crypto_helpers.py")],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(0, res.returncode, res.stdout + res.stderr)
        self.assertIn("self-test OK", res.stdout)

    def test_sweep_self_test(self) -> None:
        res = subprocess.run([sys.executable, str(CTF / "templates" / "sweep.py"), "--self-test"],
                             capture_output=True, text=True, timeout=120, check=False)
        self.assertEqual(0, res.returncode, res.stdout + res.stderr)
        self.assertIn("self-test OK", res.stdout)

    def test_sweep_timeout_stops_what_the_command_started(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            mark = Path(folder) / "still-running"
            child = Path(folder) / "child.py"
            child.write_text(f"import time\ntime.sleep(4)\nopen({str(mark)!r}, 'w').close()\n", encoding="utf-8")
            config = Path(folder) / "c.json"
            config.write_text(json.dumps({"command": f'"{sys.executable}" "{child}"', "grid": {"a": [1]},
                                          "timeout": 1, "out_dir": str(Path(folder) / "out")}), encoding="utf-8")
            subprocess.run([sys.executable, str(CTF / "templates" / "sweep.py"), str(config)],
                           capture_output=True, text=True, timeout=60, check=False)
            time.sleep(5)
            self.assertFalse(mark.exists())

    def test_sweep_help_is_not_read_as_a_file(self) -> None:
        res = subprocess.run([sys.executable, str(CTF / "templates" / "sweep.py"), "--help"],
                             capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(0, res.returncode, res.stdout + res.stderr)
        self.assertIn("--self-test", res.stdout)

    @unittest.skipUnless(BASH, "bash is required")
    def test_setup_script_is_valid_bash(self) -> None:
        # A relative path from the repo root works for Git Bash and for the WSL relay that Windows puts on PATH;
        # a Windows absolute path does not survive the relay.
        res = subprocess.run([BASH, "-n", SETUP_SH.relative_to(ROOT).as_posix()], cwd=ROOT,
                             capture_output=True, text=True, check=False)
        self.assertEqual(0, res.returncode, res.stderr)

    def test_setup_script_keeps_env_assignments_working_as_root(self) -> None:
        # "$SUDO VAR=x cmd" runs a command named "VAR=x" when $SUDO is empty (root)
        text = SETUP_SH.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\$SUDO\s+[A-Z_]+=", text))

    def test_pip_install_gets_package_names_only(self) -> None:
        # pip_install installs each argument on its own, so an option would become a "package"
        for line in SETUP_SH.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("pip_install "):
                with self.subTest(line=line.strip()):
                    self.assertNotIn(" -", " " + line.strip()[len("pip_install "):])

    @unittest.skipUnless(HAVE_PWSH, "pwsh is required to parse scripts")
    def test_windows_script_parses(self) -> None:
        failures, output = parse_failures(sorted((CTF / "setup").glob("*.ps1")))
        self.assertEqual(0, failures, output)

    def test_readme_links_resolve(self) -> None:
        readme = CTF / "README.md"
        for target in re.findall(r"\]\(([^)#]+)\)", readme.read_text(encoding="utf-8")):
            if "://" in target:
                continue
            with self.subTest(link=target):
                self.assertTrue((readme.parent / target).exists(), target)


    def test_multi_agent_files_ship_and_stay_free_of_event_data(self) -> None:
        workspace = CTF / "workspace"
        names = ["AGENTS.md", "BOARD.md", "HANDOVER.md", "dispatch/README.md",
                 "dispatch/_TEMPLATE_agent.md", "dispatch/_TEMPLATE_gpt.md"]
        for name in names:
            with self.subTest(file=name):
                text = (workspace / name).read_text(encoding="utf-8")
                self.assertNotRegex(text, r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
                self.assertNotIn("C:\\Users", text)
        self.assertIn("MultiAgent", (CTF / "setup" / "ctf_workspace.ps1").read_text(encoding="utf-8"))


    def test_solve_agent_files_ship_generic_and_never_submit_flags(self) -> None:
        workspace = CTF / "workspace"
        files = [".claude/skills/solve/SKILL.md", ".claude/skills/autopilot/SKILL.md",
                 ".claude/skills/ctf-scenario/SKILL.md", ".claude/skills/ctf-scenario/NOTICE.md",
                 ".claude/agents/ctf-solver.md", "tools/ctfd.py", "ctfd.env.example", "sage.ps1"]
        for name in files:
            with self.subTest(file=name):
                text = (workspace / name).read_text(encoding="utf-8")
                self.assertNotRegex(text, r"(?i)ais3|eof\.|\b2026-12-\d\d\b|C:\\Users|wireguard")
                self.assertNotRegex(text, r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
        for name in files[:2] + files[4:5]:
            self.assertRegex((workspace / name).read_text(encoding="utf-8"), r"(?i)never submit|do not submit|only the user submits")
        compile((workspace / "tools" / "ctfd.py").read_text(encoding="utf-8"), "ctfd.py", "exec")

    def test_ctfd_helper_has_no_write_path(self) -> None:
        text = (CTF / "workspace" / "tools" / "ctfd.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"\.(post|put|patch|delete)\(|\"(POST|PUT|PATCH|DELETE)\"")
        self.assertNotIn("attempt", text)
        self.assertIn("only GET is allowed", text)
        self.assertEqual(2, len(re.findall(r"CTFD_(?:URL|TOKEN)=", (CTF / "workspace" / "ctfd.env.example").read_text(encoding="utf-8"))))

if __name__ == "__main__":
    unittest.main()
