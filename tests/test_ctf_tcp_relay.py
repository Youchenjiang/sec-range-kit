"""The TCP relay passes bytes both ways unchanged, logs them and stops after one connection."""
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELAY = ROOT / "rangekit" / "ctf" / "helpers" / "tcp_relay.ps1"
SHELL = shutil.which("pwsh") or shutil.which("powershell")
HOST = "127.0.0.1"
QUESTION = bytes(range(256)) * 1200
ANSWER = b"answer " * 700 + b"\n"


def read_all(sock: socket.socket) -> bytes:
    data = b""
    while part := sock.recv(65536):
        data += part
    return data


def only_file(directory: str, pattern: str) -> Path:
    """Return the single file matching pattern, or fail the test with a clear message."""
    found = sorted(Path(directory).glob(pattern))
    if len(found) != 1:
        raise AssertionError(f"expected one file matching {pattern}, found {len(found)}")
    return found[0]


class TcpRelayTests(unittest.TestCase):
    def test_default_address_is_the_wsl_network_only(self) -> None:
        text = RELAY.read_text(encoding="utf-8")
        self.assertIn("vEthernet (WSL*", text)
        self.assertNotIn("0.0.0.0", text)

    def relay_once(self, *extra: str) -> None:
        received = []

        def serve(listener: socket.socket) -> None:
            conn, _ = listener.accept()
            with conn:
                conn.sendall(QUESTION)
                received.append(read_all(conn))
                conn.sendall(b"ok\n")

        with tempfile.TemporaryDirectory() as tmp, socket.create_server((HOST, 0)) as listener:
            listener.settimeout(60)
            server = threading.Thread(target=serve, args=(listener,), daemon=True)
            server.start()
            cmd = [SHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(RELAY),
                   "-UpHost", HOST, "-UpPort", str(listener.getsockname()[1]),
                   "-ListenAddr", HOST, "-ListenPort", "0", "-LogDir", tmp, *extra]
            with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as proc:
                watchdog = threading.Timer(60, proc.kill)
                watchdog.start()
                try:
                    first = proc.stdout.readline()
                    found = re.search(r"listening on 127\.0\.0\.1:(\d+)", first)
                    self.assertIsNotNone(found, first + ("" if found else proc.stdout.read()))
                    with socket.create_connection((HOST, int(found[1])), timeout=30) as client:
                        client.sendall(ANSWER)
                        client.shutdown(socket.SHUT_WR)
                        reply = read_all(client)
                    output = proc.stdout.read()
                    self.assertEqual(0, proc.wait(30), output)
                finally:
                    watchdog.cancel()
            server.join(10)
            self.assertEqual(QUESTION + b"ok\n", reply)
            self.assertEqual([ANSWER], received)
            self.assertEqual(ANSWER, only_file(tmp, "*.up.bin").read_bytes())
            self.assertEqual(reply, only_file(tmp, "*.down.bin").read_bytes())
            log = only_file(tmp, "*.log").read_text(encoding="utf-8")
            self.assertIn(f"UP EOF after {len(ANSWER)} bytes", log)
            self.assertIn(f"DOWN EOF after {len(reply)} bytes", log)

    @unittest.skipUnless(SHELL, "PowerShell is required")
    def test_bytes_pass_both_ways(self) -> None:
        self.relay_once()

    @unittest.skipUnless(SHELL, "PowerShell is required")
    def test_small_pieces_change_nothing(self) -> None:
        self.relay_once("-Chunk", "400")


if __name__ == "__main__":
    unittest.main()
