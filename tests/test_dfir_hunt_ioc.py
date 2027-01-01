"""The read-only IOC search on synthetic files; the -System part needs a live Windows host and is not run."""
import csv
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from _ps_parse import HAVE_PWSH, parse_failures  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "rangekit" / "dfir" / "response" / "hunt_ioc.ps1"
SHELL = shutil.which("pwsh") or shutil.which("powershell")


class HuntIocTests(unittest.TestCase):
    def test_ascii_and_no_built_in_indicators(self) -> None:
        text = SCRIPT.read_bytes().decode("ascii")
        self.assertIn("[CmdletBinding()]", text)
        self.assertIn("[Parameter(Mandatory = $true)][string]$Ioc", text)

    @unittest.skipUnless(HAVE_PWSH, "pwsh is required to parse scripts")
    def test_parses(self) -> None:
        failures, output = parse_failures([SCRIPT])
        self.assertEqual(0, failures, output)

    @staticmethod
    def hunt(folder: Path, rows: list[tuple[str, str, str]],
             roots: list[Path] | None = None) -> tuple[int, list[dict[str, str]]]:
        iocs, out = folder / "iocs.csv", folder / "hits.csv"
        with iocs.open("w", newline="", encoding="ascii") as handle:
            csv.writer(handle).writerows([("type", "value", "note"), *rows])
        # -Command, because -File cannot pass an array of roots
        paths = ",".join(f"'{root}'" for root in roots or [folder])
        command = [SHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                   f"$ErrorActionPreference='Stop'; & '{SCRIPT}' -Ioc '{iocs}' -Path {paths} -Out '{out}'"]
        # a PowerShell 7 module path breaks Windows PowerShell started as a grandchild
        env = {key: value for key, value in os.environ.items() if key.upper() != "PSMODULEPATH"}
        result = subprocess.run(command, capture_output=True, timeout=120, check=False, env=env)
        if not out.exists() or not out.stat().st_size:
            return result.returncode, []
        with out.open(newline="", encoding="utf-8-sig") as handle:
            return result.returncode, list(csv.DictReader(handle))

    @unittest.skipUnless(SHELL, "PowerShell is required")
    def test_finds_text_hash_and_utf16_and_leaves_clean_files(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            (folder / "mail.txt").write_text("see " + "http:" + "//bad.example/x and 203.0.113.7", encoding="ascii")
            (folder / "wide.bin").write_text("user@bad.example", encoding="utf-16-le")
            (folder / "dropper.bin").write_bytes(b"synthetic sample")
            (folder / "clean.txt").write_text("203.0.113.70 good.example", encoding="ascii")
            digest = hashlib.sha256(b"synthetic sample").hexdigest()
            rows = [("url", "hxxp://bad[.]example/x", "landing"), ("ip", "203.0.113.7", "server"),
                    ("email", "user@bad.example", "sender"), ("sha256", digest, "dropper"), ("domain", "", "blank")]
            code, hits = self.hunt(folder, rows)
            self.assertEqual(0, code)
            found = {(Path(hit["where"]).name, hit["note"]) for hit in hits}
            self.assertEqual({("mail.txt", "landing"), ("mail.txt", "server"), ("wide.bin", "sender"),
                              ("dropper.bin", "dropper")}, found)

    @unittest.skipUnless(SHELL, "PowerShell is required")
    def test_defanged_case_overlapping_roots_and_formulas(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            (folder / "a.txt").write_text("http:" + "//bad.example/x", encoding="ascii")
            code, hits = self.hunt(folder, [("url", "HXXP://bad[.]example/x", "=1+1")], [folder, folder])
            self.assertEqual(0, code)
            self.assertEqual(["'=1+1"], [hit["note"] for hit in hits])

    @unittest.skipUnless(SHELL and os.name == "nt", "download marks are an NTFS stream")
    def test_finds_a_download_mark_on_a_renamed_file(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            target = folder / "renamed.dat"
            target.write_bytes(b"nothing here")
            with open(f"{target}:Zone.Identifier", "w", encoding="ascii") as stream:
                stream.write("[ZoneTransfer]\nZoneId=3\nHostUrl=https://bad.example/get\n")
            code, hits = self.hunt(folder, [("domain", "bad.example", "download")])
            self.assertEqual(0, code)
            self.assertEqual(["download-mark"], [hit["source"] for hit in hits])

    @unittest.skipUnless(SHELL, "PowerShell is required")
    def test_an_empty_indicator_list_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            code, hits = self.hunt(Path(name).resolve(), [("domain", "", "blank")])
            self.assertNotEqual(0, code)
            self.assertEqual([], hits)


if __name__ == "__main__":
    unittest.main()
