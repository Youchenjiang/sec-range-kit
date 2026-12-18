"""The read-only CTFd helper against a local fake platform: only GET, one host, no submit path."""
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

try:
    import requests  # noqa: F401
except ImportError:  # the helper runs inside Kali where requests is installed
    requests = None

SCRIPT = Path(__file__).resolve().parents[1] / "rangekit" / "ctf" / "workspace" / "tools" / "ctfd.py"
CHALLENGES = [
    {"id": 1, "name": "Baby ROP", "category": "Pwn", "value": 100, "solves": 5, "solved_by_me": False},
    {"id": 2, "name": "Login Page", "category": "Web", "value": 200, "solves": 2, "solved_by_me": True},
]


class Fake(BaseHTTPRequestHandler):
    """A tiny CTFd that records every request it receives."""

    seen: list = []
    file_body = b"v1"

    def log_message(self, *args) -> None:
        """Keep the test output quiet."""
        pass

    def reply(self, data, code=200) -> None:
        """Send a JSON or raw body."""
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        """Serve the fake API and one attachment."""
        Fake.seen.append(("GET", self.path, self.headers.get("Authorization")))
        if self.path == "/api/v1/challenges":
            self.reply({"success": True, "data": Fake.rows})
        elif self.path == "/api/v1/challenges/1":
            self.reply({"success": True, "data": dict(CHALLENGES[0], description="d", connection_info="nc h 1",
                                                      files=["/files/a.bin"])})
        elif self.path == "/api/v1/challenges/1/solves":
            self.reply({"success": True, "data": [{"date": "t", "name": "team"}]})
        elif self.path == "/files/a.bin":
            self.reply(Fake.file_body)
        else:
            self.reply({"success": False}, 404)

    def do_POST(self) -> None:  # noqa: N802
        """Record a POST (the helper must never send one)."""
        Fake.seen.append(("POST", self.path, None))
        self.reply({"success": True, "data": {}})


@unittest.skipUnless(requests, "requests is required")
class CtfdHelperTests(unittest.TestCase):
    """ctfd.py talks to a local fake platform."""

    @classmethod
    def setUpClass(cls) -> None:
        """Start the fake platform on a free local port."""
        cls.server = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d/" % cls.server.server_port

    @classmethod
    def tearDownClass(cls) -> None:
        """Stop the fake platform."""
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        """Load a fresh copy of the helper into a temporary workspace."""
        spec = importlib.util.spec_from_file_location("ctfd_under_test", SCRIPT)
        self.ctfd = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.ctfd)
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.ctfd.ROOT = root
        self.ctfd.STATE = root / "loot" / "ctfd-last.json"
        self.ctfd.PAUSE = 0
        patcher = mock.patch.dict(os.environ)  # config() also reads the environment
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CTFD_URL", None)
        os.environ.pop("CTFD_TOKEN", None)
        Fake.seen = []
        Fake.rows = [dict(r) for r in CHALLENGES]
        Fake.file_body = b"v1"
        self.session = self.ctfd.ReadOnly({"CTFD_URL": self.url, "CTFD_TOKEN": "tok"})

    def tearDown(self) -> None:
        """Remove the temporary workspace."""
        self.tmp.cleanup()

    def run_cmd(self, func, *args) -> str:
        """Run one command and return what it printed."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            func(self.session, *args)
        return out.getvalue()

    def test_list_marks_new_and_changed_since_the_last_run(self) -> None:
        """List marks new and changed since the last run."""
        first = self.run_cmd(self.ctfd.cmd_list, True)
        self.assertIn("Baby ROP", first)
        self.assertNotIn("NEW", first)  # nothing to compare with yet
        Fake.rows[0]["solves"] = 6
        Fake.rows.append({"id": 3, "name": "Late", "category": "Crypto", "value": 50, "solves": 0})
        second = self.run_cmd(self.ctfd.cmd_list, True)
        self.assertIn("CHANGED(pts 100->100, solves 5->6)", second)
        self.assertRegex(second, r"Late.*NEW")
        Fake.rows.pop()
        self.assertIn("no longer listed: 3", self.run_cmd(self.ctfd.cmd_list, True))

    def test_list_without_diff_writes_no_state(self) -> None:
        """List without diff writes no state."""
        self.run_cmd(self.ctfd.cmd_list, False)
        self.assertFalse(self.ctfd.STATE.exists())

    def test_show_and_solves(self) -> None:
        """Show and solves."""
        self.assertIn("UNTRUSTED", self.run_cmd(self.ctfd.cmd_show, 1))
        self.assertIn("team", self.run_cmd(self.ctfd.cmd_solves, 1))

    def test_fetch_keeps_the_old_file_when_the_attachment_changes(self) -> None:
        """Fetch keeps the old file when the attachment changes."""
        self.run_cmd(self.ctfd.cmd_fetch, 1, None)
        original = self.ctfd.ROOT / "pwn" / "Baby_ROP" / "original"
        self.assertEqual(b"v1", (original / "a.bin").read_bytes())
        Fake.file_body = b"v2"
        self.assertIn("CHANGED upstream", self.run_cmd(self.ctfd.cmd_fetch, 1, None))
        self.assertEqual(b"v1", (original / "a.bin").read_bytes())
        self.assertEqual(1, len(list(original.glob("a.bin.updated-*"))))

    def test_fetch_dir_must_stay_inside_the_workspace(self) -> None:
        """A --dir outside the workspace is refused before anything is requested or written."""
        outside = Path(self.tmp.name).parent / "outside-ctfd-test"
        for bad in (str(outside), "../outside-ctfd-test", "a/../../outside-ctfd-test"):
            with self.subTest(dir=bad), self.assertRaises(SystemExit):
                self.ctfd.cmd_fetch(self.session, 1, bad)
        self.assertFalse(outside.exists())
        self.run_cmd(self.ctfd.cmd_fetch, 1, "mine/orig")
        self.assertEqual(b"v1", (self.ctfd.ROOT / "mine" / "orig" / "a.bin").read_bytes())

    def test_only_get_to_the_configured_host_is_ever_sent(self) -> None:
        """Only get to the configured host is ever sent."""
        self.run_cmd(self.ctfd.cmd_list, True)
        self.run_cmd(self.ctfd.cmd_fetch, 1, None)
        self.assertTrue(Fake.seen)
        self.assertEqual({"GET"}, {m for m, _, _ in Fake.seen})
        self.assertEqual({"Token tok"}, {a for m, p, a in Fake.seen if p.startswith("/api/")})
        with self.assertRaises(SystemExit):
            self.session.post("api/v1/challenges/attempt", data="{}")
        with self.assertRaises(SystemExit):
            self.session.get("http://127.0.0.1:1/other")
        self.assertNotIn("POST", {m for m, _, _ in Fake.seen})

    def test_config_needs_url_and_token_and_never_prints_the_token(self) -> None:
        """Config needs url and token and never prints the token."""
        root = Path(self.tmp.name)
        (root / "ctfd.env").write_text("CTFD_URL=%s\nCTFD_TOKEN=secret-token\n" % self.url, encoding="utf-8")
        cfg = self.ctfd.config()
        self.assertEqual("secret-token", cfg["CTFD_TOKEN"])
        (root / "ctfd.env").write_text("CTFD_URL=%s\n" % self.url, encoding="utf-8")
        with self.assertRaises(SystemExit) as ctx:
            self.ctfd.config()
        self.assertNotIn("secret-token", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
