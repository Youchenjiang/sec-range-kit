"""The headless IDA check, driven against a small fake MCP server instead of IDA."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rangekit.ctf.helpers import idalib_check  # noqa: E402

FAKE_SERVER = '''
import json, pathlib, sys, time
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
        if mode == "die":
            sys.exit("licence problem")
        if mode == "hang":
            time.sleep(60)
        failed = mode == "error" and tool == "idb_open"
        text = "cannot open" if failed else json.dumps(ANSWERS[tool])
        result = {"content": [{"type": "text", "text": text}], "isError": failed}
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
'''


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

    def run_check(self, mode: str, timeout: float = 30) -> tuple[bool, str]:
        lines: list[str] = []
        command = [sys.executable, str(self.fake), mode, str(self.seen)]
        passed = idalib_check.check(command, self.binary, timeout, lines.append)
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

    def test_missing_executable_is_reported(self) -> None:
        lines: list[str] = []
        self.assertFalse(idalib_check.check([str(self.dir / "nope.exe")], self.binary, 5, lines.append))
        self.assertIn("cannot start", lines[0])

    def test_config_lookup(self) -> None:
        config = self.dir / ".mcp.json"
        entry = {"command": "idalib-mcp", "args": ["--stdio"]}
        config.write_text(json.dumps({"mcpServers": {"burp": {"type": "http"}, "ida": entry}}), encoding="utf-8")
        self.assertEqual(["idalib-mcp", "--stdio"], idalib_check.server_command(config))
        for text in ('{"mcpServers": {"burp": {"type": "http"}}}', "not json", "[]"):
            with self.subTest(text=text), self.assertRaises(LookupError):
                config.write_text(text, encoding="utf-8")
                idalib_check.server_command(config)

    def test_no_config_exits_2(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(2, idalib_check.main(["--config", str(self.dir / "absent.json")]))
        self.assertIn("does not exist", err.getvalue())


if __name__ == "__main__":
    unittest.main()
