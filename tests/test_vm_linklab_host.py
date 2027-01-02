"""The host side of the link lab with vmrun and vmcli faked: no VM is touched."""
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rangekit.vm import vmrun_guest
from rangekit.vm.linklab import console, open_mail
from rangekit.vm.vmrun_guest import Guest

# Built from pieces so that no literal cleartext URL sits in the source.
HTTP = "http:" + "//"


class ConsoleTests(unittest.TestCase):
    def run_with(self, returncode: int = 0) -> mock.MagicMock:
        done = subprocess.CompletedProcess([], returncode, "", "boom")
        patcher = mock.patch.object(console.subprocess, "run", return_value=done)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_types_us_keys(self) -> None:
        run = self.run_with()
        console.Console("lab.vmx", "vmcli").send_text('aA1!"\n')
        sent = [call.args[0][-2:] for call in run.call_args_list]
        self.assertEqual([["0x40007", "0"], ["0x40007", "2"], ["0x1E0007", "0"], ["0x1E0007", "2"],
                          ["0x340007", "2"], ["0x280007", "0"]], sent)
        self.assertEqual(["vmcli", "lab.vmx", "MKS", "sendKeyEvent"], run.call_args.args[0][:4])

    def test_an_unknown_character_sends_nothing(self) -> None:
        run = self.run_with()
        guest = console.Console("lab.vmx", "vmcli")
        with self.assertRaises(ValueError):
            guest.send_text("ok\u00e9")
        run.assert_not_called()

    def test_a_failed_call_is_an_error(self) -> None:
        self.run_with(1)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, console.main(["--vmx", "lab.vmx", "type", "a"]))


class FakeGuest:
    def __init__(self) -> None:
        self.runs: list[tuple[str, list[str]]] = []
        self.gets: list[str] = []

    def run(self, program: str, arguments: list[str], **_kwargs: object) -> None:
        self.runs.append((program, arguments))

    def get(self, guest_path: str, host_path: str) -> None:
        self.gets.append(guest_path)
        entry = {"request": {"method": "GET", "url": f"{HTTP}evil.test/a\x1b"},
                 "response": {"status": 200, "redirectURL": "", "content": {"size": 1}}}
        Path(host_path).write_text(json.dumps({"log": {"entries": [entry]}}), encoding="utf-8")

    @staticmethod
    def ls(guest_dir: str) -> str:
        return "Directory list: 1\nx_Archive [1].har" if guest_dir.endswith("har") else "Directory list: 0"


class FakeConsole:
    @staticmethod
    def screenshot(target: Path) -> None:
        target.write_bytes(b"png")


class OpenMailTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.log = self.folder / "proxy.log"
        self.log.write_text("2000-01-01T00:00:00+00:00\tALLOW\told.test\n"
                            "2999-01-01T00:00:00+00:00\tALLOW\tevil.test\n"
                            "2999-01-01T00:00:01+00:00\tDENY\tcontent.mozilla.org\n", encoding="utf-8")

    def arguments(self, *extra: str):
        args = open_mail.build_parser().parse_args(
            ["--vmx", "lab.vmx", "--id", "03", "--proxy-host", "proxy.test", "--out", str(self.folder),
             "--proxy-log", str(self.log), *extra])
        args.user = "someone"
        return args

    def test_collects_the_evidence_of_one_run(self) -> None:
        guest, out = FakeGuest(), io.StringIO()
        with mock.patch.object(open_mail.time, "sleep"), contextlib.redirect_stdout(out):
            folder = open_mail.open_mail(self.arguments(), guest, FakeConsole())
        self.assertEqual({"m03a.png", "m03b.png", "m03_1.har", "http.moz_log"}, {p.name for p in folder.iterdir()})
        # one item per argument: vmrun quotes each, so one joined string reaches the program as one argument
        self.assertEqual(["/F", "/IM", "firefox.exe"], guest.runs[0][1])
        opened = guest.runs[1][1]
        self.assertEqual(["-File", "C:\\linklab\\open_link.ps1", "-Id", "03", "-Links", "C:\\linklab\\links.txt",
                          "-ProxyHost", "proxy.test"], opened[3:11])
        self.assertRegex(opened[-1], r"^C:\\linklab\\\d{8}-\d{6}-\d{6}$")
        self.assertRegex(guest.gets[-1], r"\\ev03\\har\\x_Archive \[1\]\.har$")
        text = out.getvalue()
        self.assertIn("GET 200 hxxp://evil[.]test/a?", text)
        self.assertIn("1 background lines hidden", text)
        self.assertIn("evil[.]test", text)
        self.assertNotIn("old", text.split("-- proxy")[1])
        self.assertNotIn(HTTP, text)

    def test_a_failed_launch_ends_what_it_left_in_the_guest(self) -> None:
        guest = mock.Mock()
        guest.run.side_effect = vmrun_guest.VMError("timeout")
        guest.kill_matching.return_value = ([7], [])
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(vmrun_guest.VMError):
            open_mail.launch(guest, [], "C:\\linklab\\run")
        guest.kill_matching.assert_called_once_with("C:\\linklab\\run")

    def test_guest_run_keeps_each_argument_apart(self) -> None:
        guest = Guest("lab.vmx", "someone", "x", "vmrun", 5)
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(vmrun_guest.subprocess, "run", return_value=done) as run:
            guest.run("tool.exe", ["/F", "/IM", "a b.exe"])
            guest.run("cmd.exe", "/c payload.cmd")
        sent = [call.args[0] for call in run.call_args_list]
        self.assertEqual(["tool.exe", "/F", "/IM", "a b.exe"], sent[0][-4:])
        self.assertEqual(["cmd.exe", "/c payload.cmd"], sent[1][-2:])

    def test_a_quote_cannot_reach_the_guest_command_line(self) -> None:
        args = self.arguments("--guest-links", 'x" -Id 99 "')
        with self.assertRaises(ValueError):
            open_mail.open_arguments(args, "C:\\linklab\\run")

    def test_guest_credentials_are_required(self) -> None:
        with mock.patch.dict(open_mail.os.environ, {}, clear=True), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, open_mail.main(["--vmx", "lab.vmx", "--id", "03", "--proxy-host", "p",
                                                "--out", str(self.folder)]))


if __name__ == "__main__":
    unittest.main()
