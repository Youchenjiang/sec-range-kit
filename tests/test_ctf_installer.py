"""The teammate installer carries no event data, parses, never submits a flag and builds reproducibly."""
import hashlib
import io
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from _ps_parse import HAVE_PWSH, parse_failures  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "rangekit" / "ctf" / "installer"
BUILD = INSTALLER / "build-teammate-kit.ps1"
BASH = shutil.which("bash")
WINDOWS_PS = shutil.which("powershell") if sys.platform == "win32" else None

# the pinned package versions in venv-requirements.txt legitimately contain years
TEXT_SUFFIXES = {".ps1", ".bat", ".sh", ".md", ".json", ".txt", ".py", ".yml"}
EVENT_PATTERNS = [
    re.compile(r"eof\.ais3|ais3|eofq|\beof-kit\b|EOFKit", re.I),
    re.compile(r"C:\\Users\\(?!<|Public\b|Default\b|%|\$)[A-Za-z0-9_.-]+", re.I),
    re.compile(r"[A-Za-z0-9._%+-]+@(gmail|outlook|hotmail|yahoo)\.com", re.I),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|sk-ant-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9]{20,}"),
]


def installer_text_files() -> list[Path]:
    """Text files of the installer that the content checks read."""
    return sorted(p for p in INSTALLER.rglob("*") if p.is_file() and p.suffix in TEXT_SUFFIXES)


def run_build(*args: str) -> subprocess.CompletedProcess:
    """Run build-teammate-kit.ps1 with Windows PowerShell and return the finished process."""
    assert WINDOWS_PS is not None
    return subprocess.run(
        [WINDOWS_PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(BUILD), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False)


class InstallerSourceTests(unittest.TestCase):
    """Static checks on the installer sources."""

    def test_no_event_or_personal_data(self) -> None:
        """no event or personal data."""
        files = installer_text_files()
        self.assertGreater(len(files), 20)
        for path in files:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            for pattern in EVENT_PATTERNS:
                with self.subTest(file=path.relative_to(INSTALLER).as_posix(), pattern=pattern.pattern[:30]):
                    self.assertIsNone(pattern.search(text))

    def test_event_templates_have_fill_fields(self) -> None:
        """event templates have fill fields."""
        for rel in ("workspace/docs/EVENT-INFO.md", "workspace/docs/TEAM-RULES.md", "docs/manual.zh-TW.md"):
            with self.subTest(file=rel):
                self.assertIn("<<FILL:", (INSTALLER / rel).read_text(encoding="utf-8"))

    def test_no_portfwd_and_no_second_skill_set(self) -> None:
        """no portfwd and no second skill set."""
        self.assertFalse(list(INSTALLER.rglob("*portfwd*")))
        for path in installer_text_files():
            if path.suffix in {".sh", ".ps1", ".bat"}:
                self.assertNotIn("portfwd", path.read_text(encoding="utf-8-sig", errors="replace").lower(), path.name)
        skills = INSTALLER / "workspace" / ".claude" / "skills"
        # only the Kali-native workflow skills live here; ctf-* skills are copied from skills/ at build time
        self.assertEqual({"autopilot", "solve"}, {p.name for p in skills.iterdir() if p.is_dir()})

    def test_flags_are_recorded_never_submitted(self) -> None:
        """flags are recorded never submitted."""
        flag_sh = (INSTALLER / "workspace" / "flag.sh").read_text(encoding="utf-8")
        self.assertIn("loot/flags.md", flag_sh)
        for banned in ("curl", "wget", "http://", "https://", "requests", "attempt"):
            self.assertNotIn(banned, flag_sh)
        for path in installer_text_files():
            if path.suffix in {".sh", ".ps1", ".py"}:
                text = path.read_text(encoding="utf-8-sig", errors="replace")
                self.assertNotRegex(text, r"challenges/attempt", path.name)
        self.assertIn("不提交", (INSTALLER / "workspace" / "AGENTS.md").read_text(encoding="utf-8"))

    def test_launcher_survives_the_kali_login_banner(self) -> None:
        """the launcher parses marker lines from a non-login shell, never the first output line."""
        launch = (INSTALLER / "windows" / "launch.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("--exec bash -c $probe", launch)
        self.assertIn("^CTFKIT_WS=", launch)
        self.assertNotIn("Select-Object -First 1)", launch.split("# 3.")[0])
        self.assertIn(".hushlogin", (INSTALLER / "kali" / "setup-core.sh").read_text(encoding="utf-8"))

    def test_notes_format_matches_windows_workspace(self) -> None:
        """notes format matches windows workspace."""
        status = "- status: open        (open / working / stuck / parked / found / accepted / rejected)"
        windows = (ROOT / "rangekit" / "ctf" / "workspace" / "new-challenge.ps1").read_text(encoding="utf-8")
        kali = (INSTALLER / "workspace" / "templates" / "notes.md").read_text(encoding="utf-8")
        self.assertIn(status, windows)
        self.assertIn(status, kali)
        for heading in ("## Given", "## Tried", "## Found", "## Next", "## Ideas"):
            self.assertIn(heading, windows)
            self.assertIn(heading, kali)

    @unittest.skipUnless(BASH, "bash is required")
    def test_shell_scripts_are_valid_bash(self) -> None:
        """shell scripts are valid bash."""
        for path in sorted(INSTALLER.rglob("*.sh")) + [INSTALLER / "workspace" / "tools" / "sage"]:
            with self.subTest(script=path.name):
                res = subprocess.run([BASH, "-n", path.relative_to(ROOT).as_posix()], cwd=ROOT,
                                     capture_output=True, text=True, check=False)
                self.assertEqual(0, res.returncode, res.stderr)

    @unittest.skipUnless(HAVE_PWSH, "pwsh is required to parse scripts")
    def test_powershell_scripts_parse(self) -> None:
        """powershell scripts parse."""
        failures, output = parse_failures(sorted(INSTALLER.rglob("*.ps1")))
        self.assertEqual(0, failures, output)

    def test_build_script_is_ascii(self) -> None:
        """build script is ascii."""
        self.assertTrue(BUILD.read_bytes().isascii())


@unittest.skipUnless(WINDOWS_PS, "the build script runs on Windows PowerShell")
class InstallerBuildTests(unittest.TestCase):
    """Runs the real build script (Windows only)."""

    @classmethod
    def setUpClass(cls) -> None:
        """Build twice into temporary folders."""
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out1 = Path(cls.tmp.name) / "o1"
        cls.out2 = Path(cls.tmp.name) / "o2"
        cls.res1 = run_build("-OutDir", str(cls.out1))
        cls.res2 = run_build("-OutDir", str(cls.out2))

    @classmethod
    def tearDownClass(cls) -> None:
        """Remove the temporary folders."""
        cls.tmp.cleanup()

    def test_build_succeeds_and_is_reproducible(self) -> None:
        """build succeeds and is reproducible."""
        self.assertEqual(0, self.res1.returncode, self.res1.stdout + self.res1.stderr)
        self.assertEqual(0, self.res2.returncode, self.res2.stdout + self.res2.stderr)
        a = (self.out1 / "ctf-teammate-kit.zip").read_bytes()
        b = (self.out2 / "ctf-teammate-kit.zip").read_bytes()
        self.assertEqual(hashlib.sha256(a).hexdigest(), hashlib.sha256(b).hexdigest())

    def test_zip_content(self) -> None:
        """zip content."""
        with zipfile.ZipFile(self.out1 / "ctf-teammate-kit.zip") as z:
            names = z.namelist()
            self.assertTrue(all(n.startswith("ctf-teammate-kit/") for n in names))
            for need in ("install.bat", "install.ps1", "kali/setup-core.sh", "workspace.tar.gz", "NOTICE.md",
                         "manual.zh-TW.md", "SHA256.txt"):
                self.assertIn("ctf-teammate-kit/" + need, names)
            self.assertFalse([n for n in names if "portfwd" in n])
            tar_bytes = z.read("ctf-teammate-kit/workspace.tar.gz")
            sums = z.read("ctf-teammate-kit/SHA256.txt").decode("utf-8")
            self.assertIn(hashlib.sha256(tar_bytes).hexdigest(), sums)
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as t:
            members = t.getnames()
            self.assertFalse([m for m in members if m.endswith("ctfd-navigation.md")])
            for cat in ("crypto", "forensics", "malware", "misc", "osint", "pwn", "reverse", "web", "writeup", "ai-ml"):
                self.assertIn(f".claude/skills/ctf-{cat}/LICENSE", members)
            self.assertIn(".claude/skills/ctf-scenario/NOTICE.md", members)
            self.assertIn("templates/writeup-template.md", members)
            self.assertIn("tools/ctfd.py", members)
            misc = t.extractfile(".claude/skills/ctf-misc/SKILL.md").read().decode("utf-8")  # type: ignore[union-attr]
            self.assertNotIn("ctfd-navigation", misc)
            self.assertNotIn(b"\r\n", t.extractfile("new.sh").read())  # type: ignore[union-attr]

    def test_scan_blocks_a_forbidden_string_and_writes_nothing(self) -> None:
        """scan blocks a forbidden string and writes nothing."""
        out = Path(self.tmp.name) / "blocked"
        res = run_build("-OutDir", str(out), "-ForbiddenText", "CTFKitInstaller")
        self.assertNotEqual(0, res.returncode)
        self.assertIn("SCAN HIT", res.stdout)
        self.assertFalse((out / "ctf-teammate-kit.zip").exists())

    def test_event_dir_inside_repo_is_refused(self) -> None:
        """event dir inside repo is refused."""
        res = run_build("-OutDir", str(Path(self.tmp.name) / "x"), "-EventDir", str(INSTALLER / "docs"))
        self.assertNotEqual(0, res.returncode)
        self.assertIn("inside the repository", res.stdout)

    def test_event_dir_outside_repo_is_injected(self) -> None:
        """event dir outside repo is injected."""
        with tempfile.TemporaryDirectory() as ev:
            Path(ev, "EVENT-INFO.md").write_text("# Example Cup 1999\n", encoding="utf-8")
            out = Path(self.tmp.name) / "withevent"
            res = run_build("-OutDir", str(out), "-EventDir", ev)
            self.assertEqual(0, res.returncode, res.stdout + res.stderr)
            with zipfile.ZipFile(out / "ctf-teammate-kit.zip") as z:
                data = z.read("ctf-teammate-kit/workspace.tar.gz")
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
                info = t.extractfile("docs/EVENT-INFO.md").read().decode("utf-8")  # type: ignore[union-attr]
            self.assertIn("Example Cup 1999", info)


if __name__ == "__main__":
    unittest.main()
