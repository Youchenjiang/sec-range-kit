"""The headless IDA check, driven against a small fake MCP server instead of IDA."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rangekit.ctf.helpers import idalib_check  # noqa: E402

FAKE_SERVER = '''
import json, os, pathlib, subprocess, sys, time
mode, seen = sys.argv[1], pathlib.Path(sys.argv[2])
TOOLS = ["idb_open", "list_funcs", "decompile", "idb_close"]
ANSWERS = {
    "idb_open": {"success": True},
    "list_funcs": [{"data": [{"addr": "0x10", "name": "start"}, {"addr": "0x20", "name": "main"}]}],
    "decompile": {"code": "" if mode == "empty" else "int main()\\n{\\n}"},
    "idb_close": {"success": True},
}
print("a log line on stdout", flush=True)
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    result = {}
    if msg["method"] == "tools/list":
        result = {"tools": [{"name": n} for n in (TOOLS[:1] if mode == "missing" else TOOLS)]}
    elif msg["method"] == "tools/call":
        tool, args = msg["params"]["name"], msg["params"]["arguments"]
        with seen.open("a", encoding="utf-8") as out:
            out.write(json.dumps([tool, args]) + "\\n")
        if mode == "worker":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            seen.write_text(str(child.pid), encoding="utf-8")
            time.sleep(60)
        if mode == "env":
            sys.exit(os.environ["IDA_HINT"] + " in " + os.getcwd())
        if mode == "die":
            sys.exit("licence problem")
        if mode == "hang":
            time.sleep(60)
        failed = mode == "error" and tool == "idb_open"
        text = "cannot open" if failed else json.dumps(ANSWERS[tool])
        result = {"content": [{"type": "text", "text": text}], "isError": failed}
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
'''


def process_runs(pid: int) -> bool:
    """Say whether a process is still running; a zombie counts as ended."""
    if os.name == "nt":
        listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                                 capture_output=True, text=True, check=False)
        return str(pid) in listing.stdout
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False).stdout
    return bool(state.strip()) and not state.strip().startswith("Z")


class IdalibCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.fake = self.dir / "fake_server.py"
        self.fake.write_text(FAKE_SERVER, encoding="utf-8")
        self.seen = self.dir / "seen.jsonl"
        self.binary = self.dir / "challenge.exe"
        self.binary.write_bytes(b"MZ original")

    def run_check(self, mode: str, timeout: float = 30, **entry) -> tuple[bool, str]:
        lines: list[str] = []
        command = [sys.executable, str(self.fake), mode, str(self.seen)]
        passed = idalib_check.check(idalib_check.ServerEntry(command, **entry), self.binary, timeout, lines.append)
        return passed, "\n".join(lines)

    def test_all_steps_pass_on_a_copy(self) -> None:
        passed, output = self.run_check("good")
        self.assertTrue(passed, output)
        self.assertIn("testing main at 0x20", output)
        calls = dict(json.loads(line) for line in self.seen.read_text(encoding="utf-8").splitlines())
        self.assertEqual(["idb_open", "list_funcs", "decompile", "idb_close"], list(calls))
        opened = Path(calls["idb_open"]["input_path"])
        self.assertNotEqual(self.binary, opened)
        self.assertFalse(opened.exists(), "the temporary copy is removed")
        self.assertEqual(b"MZ original", self.binary.read_bytes())

    def test_each_failure_names_its_step(self) -> None:
        expected = {"missing": "missing decompile", "error": "idb_open: cannot open",
                    "empty": "decompile: empty result", "die": "licence problem"}
        for mode, message in expected.items():
            with self.subTest(mode=mode):
                passed, output = self.run_check(mode)
                self.assertFalse(passed)
                self.assertIn(message, output)

    def test_silent_server_times_out(self) -> None:
        passed, output = self.run_check("hang", timeout=3)
        self.assertFalse(passed)
        self.assertIn("within 3 s", output)

    def test_workers_end_with_the_server(self) -> None:
        passed, _ = self.run_check("worker", timeout=5)
        self.assertFalse(passed)
        self.assertFalse(process_runs(int(self.seen.read_text(encoding="utf-8"))))

    def test_env_and_cwd_of_the_entry_are_used(self) -> None:
        work = self.dir / "work folder"
        work.mkdir()
        _, output = self.run_check("env", env={"IDA_HINT": "hint-7"}, cwd=str(work))
        self.assertIn("hint-7 in ", output)
        self.assertIn("work folder", output)

    def test_copy_and_start_errors_are_reported(self) -> None:
        for binary, command, message in ((self.dir / "absent.bin", sys.executable, "cannot copy"),
                                         (self.binary, str(self.dir / "nope.exe"), "cannot start")):
            with self.subTest(message=message):
                lines: list[str] = []
                entry = idalib_check.ServerEntry([command])
                self.assertFalse(idalib_check.check(entry, binary, 5, lines.append))
                self.assertIn(message, lines[0])

    def write_config(self, text: str) -> Path:
        config = self.dir / ".mcp.json"
        config.write_text(text, encoding="utf-8")
        return config

    def test_config_lookup(self) -> None:
        wrapped = {"command": "uv", "args": ["run", "${IDA_TOOL:-idalib-mcp}", "--stdio"],
                   "env": {"IDADIR": "${IDA_HOME}"}, "cwd": "sub"}
        config = self.write_config(json.dumps({"mcpServers": {"burp": {"type": "http"}, "odd": None, "ida": wrapped}}))
        with mock.patch.dict(os.environ, {"IDA_HOME": "/opt/ida"}):
            entry = idalib_check.find_server(config)
        self.assertEqual(["uv", "run", "idalib-mcp", "--stdio"], entry.command)
        self.assertEqual(({"IDADIR": "/opt/ida"}, "sub"), (entry.env, entry.cwd))

    def test_bad_configs_are_refused(self) -> None:
        cases = {"no server": '{"mcpServers": {"burp": {"type": "http"}}}', "not json": "not json", "a list": "[]",
                 "servers is a list": '{"mcpServers": []}',
                 "bad args": '{"mcpServers": {"idalib": {"command": "x", "args": 5}}}',
                 "unset variable": '{"mcpServers": {"idalib": {"command": "${NOT_SET_ANYWHERE_7}"}}}'}
        for name, text in cases.items():
            config = self.write_config(text)
            with self.subTest(case=name), self.assertRaises(LookupError):
                idalib_check.find_server(config)

    def test_no_config_exits_2(self) -> None:
        with mock.patch.object(idalib_check, "CONFIG", self.dir / "absent.json"), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(2, idalib_check.main([]))
        self.assertIn("cannot read", err.getvalue())


if __name__ == "__main__":
    unittest.main()
