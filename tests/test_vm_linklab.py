"""The link lab: the allowlist proxy on loopback only, and the scripts without a VM."""
import asyncio
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from _ps_parse import HAVE_PWSH, parse_failures  # noqa: E402

from rangekit.dfir import eml  # noqa: E402
from rangekit.vm.linklab import allow_proxy  # noqa: E402

LAB = Path(__file__).resolve().parents[1] / "rangekit" / "vm" / "linklab"
SCRIPTS = sorted(LAB.glob("*.ps1"))
SHELL = shutil.which("pwsh") or shutil.which("powershell")
PERSONAL = re.compile(r"hitcon|mail1|C:\\Users\\(?!<)", re.IGNORECASE)
# Built from pieces so that no literal cleartext URL sits in the source.
HTTP = "http:" + "//"


class ProxyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log = Path(folder.name) / "proxy.log"
        self.seen: list[bytes] = []
        self.asked: list[str] = []
        upstream = await asyncio.start_server(self.upstream, "127.0.0.1", 0)
        self.up = upstream.sockets[0].getsockname()[1]

        async def local_resolve(host: str, port: int) -> str:
            self.asked.append(host)
            return "127.0.0.1"

        for patcher in (mock.patch.object(allow_proxy, "PORTS", {80, 443, self.up}),
                        mock.patch.object(allow_proxy, "resolve", local_resolve),
                        mock.patch("builtins.print")):
            patcher.start()
            self.addCleanup(patcher.stop)
        proxy = await asyncio.start_server(allow_proxy.Proxy({"good.test"}, self.log).handle, "127.0.0.1", 0,
                                           limit=allow_proxy.MAX_HEAD)
        self.port = proxy.sockets[0].getsockname()[1]
        for server in (upstream, proxy):
            self.addCleanup(server.close)

    async def upstream(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.seen.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nhello")
        await writer.drain()
        writer.close()

    async def send(self, data: str, then: bytes = b"") -> bytes:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(data.encode())
        out = b""
        if then:
            out = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
            writer.write(then)
        out += await asyncio.wait_for(reader.read(), 5)
        writer.close()
        return out

    async def test_forwards_an_allowed_host_with_its_own_host_header(self) -> None:
        out = await self.send(f"GET {HTTP}good.test:{self.up}/a?b=1 HTTP/1.1\r\n"
                              "Host: evil.test\r\nProxy-Connection: keep-alive\r\n\r\n")
        self.assertTrue(out.endswith(b"hello"))
        self.assertIn(b"GET /a?b=1 HTTP/1.1", self.seen[-1])
        self.assertNotIn(b"evil.test", self.seen[-1])

    async def test_tunnels_an_allowed_host(self) -> None:
        out = await self.send(f"CONNECT good.test:{self.up} HTTP/1.1\r\n\r\n", b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        self.assertIn(b"200 Connection Established", out)
        self.assertTrue(out.endswith(b"hello"))
        self.assertIn("ALLOW\t#1", self.log.read_text("utf-8"))

    async def test_refuses_everything_else_without_connecting_or_resolving(self) -> None:
        refused = {
            "unlisted host": f"CONNECT evil.test:{self.up}",
            "unlisted http host": f"GET {HTTP}evil.test:{self.up}/",
            "subdomain of a listed host": f"CONNECT a.good.test:{self.up}",
            "listed name as prefix": f"CONNECT good.test.evil.test:{self.up}",
            "user@host trick": f"GET {HTTP}good.test@evil.test:{self.up}/",
            "other port": "CONNECT good.test:22",
            "raw address": f"CONNECT 127.0.0.1:{self.up}",
        }
        for name, request in refused.items():
            with self.subTest(case=name):
                self.assertIn(b" 403 ", await self.send(f"{request} HTTP/1.1\r\n\r\n"))
        self.assertEqual(([], []), (self.seen, self.asked))
        self.assertIn("DENY", self.log.read_text("utf-8"))

    async def test_answers_expect_continue_before_reading_the_body(self) -> None:
        head = (f"POST {HTTP}good.test:{self.up}/ HTTP/1.1\r\nContent-Length: 2\r\n"
                "Expect: 100-continue\r\n\r\n")
        out = await self.send(head, b"ok")
        self.assertIn(b"100 Continue", out)
        self.assertTrue(out.endswith(b"hello"))
        self.assertNotIn(b"Expect", self.seen[-1])

    async def test_a_second_request_and_a_broken_one_are_not_forwarded(self) -> None:
        two = (f"GET {HTTP}good.test:{self.up}/1 HTTP/1.1\r\n\r\n"
               f"GET {HTTP}evil.test:{self.up}/2 HTTP/1.1\r\n\r\n")
        await self.send(two)
        self.assertEqual(1, len(self.seen))
        self.assertNotIn(b"evil", self.seen[0])
        self.assertIn(b" 502 ", await self.send("garbage\r\n\r\n"))
        self.assertIn(b" 413 ", await self.send(
            f"POST {HTTP}good.test:{self.up}/ HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n"))


class ProxySetupTests(unittest.TestCase):
    def test_refuses_a_non_public_address(self) -> None:
        with self.assertRaises(PermissionError):
            asyncio.run(allow_proxy.resolve("127.0.0.1", 80))

    def test_refuses_to_listen_everywhere(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            for address in ("0.0.0.0", "8.8.8.8"):
                self.assertEqual(2, allow_proxy.main(["--listen", address, "--allowed", "unused"]))

    def test_example_allowlist_loads_without_comments(self) -> None:
        self.assertEqual({"host.example"}, allow_proxy.load_allowed(LAB / "allowed.example.txt"))


class LabScriptTests(unittest.TestCase):
    def test_ascii_parameterised_and_generic(self) -> None:
        self.assertEqual(3, len(SCRIPTS))
        for path in SCRIPTS:
            with self.subTest(script=path.name):
                text = path.read_bytes().decode("ascii")
                self.assertIn("[CmdletBinding()]", text)
                self.assertIsNone(PERSONAL.search(text))

    @unittest.skipUnless(HAVE_PWSH, "pwsh is required to parse scripts")
    def test_scripts_parse(self) -> None:
        failures, output = parse_failures(SCRIPTS)
        self.assertEqual(0, failures, output)

    @staticmethod
    def prepare(folder: Path, links: Path, link_id: str) -> subprocess.CompletedProcess:
        env = {key: value for key, value in os.environ.items() if key.upper() != "PSMODULEPATH"}
        return subprocess.run(
            [SHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
             str(LAB / "open_link.ps1"), "-Id", link_id, "-Links", str(links), "-ProxyHost", "proxy.test",
             "-OutDir", str(folder), "-PrepareOnly"],
            capture_output=True, text=True, timeout=120, check=False, env=env)

    @unittest.skipUnless(SHELL and os.name == "nt", "the script writes Windows paths")
    def test_open_link_prepares_one_link_without_opening_it(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            links = folder / "links.txt"
            links.write_text("03 hxxps://bad[.]example/p?x=</script>\n", encoding="ascii")
            result = self.prepare(folder, links, "03")
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            page = (folder / "ev03" / "go.html").read_text("ascii")
            self.assertIn("https://bad.example/p?x=", page)
            self.assertEqual(1, page.count("</script>"))
            self.assertIn('"network.proxy.http", "proxy.test"', (folder / "ev03" / "profile" / "user.js").read_text())
            self.assertIn("go.html", (folder / "ev03" / "run.cmd").read_text("ascii"))
            self.assertFalse((folder / "ev03" / "opened.txt").exists())
            again = self.prepare(folder, links, "03")
            self.assertEqual(0, again.returncode, again.stdout + again.stderr)
            self.assertTrue((folder / "ev03_2" / "profile" / "user.js").exists())

    @unittest.skipUnless(SHELL and os.name == "nt", "the script writes Windows paths")
    def test_first_exported_link_and_the_dry_run_can_both_be_selected(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            (folder / "a.eml").write_bytes(b"Subject: s\r\n\r\nhttps://first.example/x\r\n")
            links = folder / "links.txt"
            with mock.patch("builtins.print"):
                self.assertEqual(0, eml.main(["links", str(folder / "a.eml"), "--out", str(links)]))
            for link_id, host in (("00", "first.example"), ("dry", "example.com")):
                result = self.prepare(folder, links, link_id)
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                self.assertIn(host, (folder / f"ev{link_id}" / "go.html").read_text("ascii"))


if __name__ == "__main__":
    unittest.main()
