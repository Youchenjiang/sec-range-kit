#!/usr/bin/env python3
"""Offline mock of a launch-gated pwn gateway, to test remote_pwn_gateway.ps1 without spending a
real launch. Replays: PoW -> optional credential -> y/n -> one of several exploit-delivery modes.

    python3 -I remote_pwn_mock.py <port> <variant> [bind address, default 127.0.0.1]
        variants: url | size | base64 | gzip | shell | slow | unknown
    python3 -I remote_pwn_mock.py --self-test        # in-process round-trip of the 'size' path

'slow' injects a 4s stall right before the credential prompt -- it reproduces the read-timing race
that a "quiet gap means done, send now" client mis-handles (the whole reason the real client waits
for the actual next keyword instead). 'url' fetches the HTTP(S) URL you give it, then drops into a
shell with the file at /tmp/exploit, mirroring the real "give me your exploit url" infra.

It listens on this machine only. Give a bind address only on a network you trust: a client can make
the 'url' variant fetch any HTTP address this machine can reach. Standard library only.
"""

from __future__ import annotations

import hashlib
import os
import socket
import sys
import time
import urllib.parse
import urllib.request

PREFIX = "MOCKPREFIX0001"
ZEROS = int(os.environ.get("POW_ZEROS", "6"))  # SHA256(prefix + answer) starts with this many hex 0s
# where the pretend VM keeps the exploit; nothing is written on this machine
BOX_PATH = "/tmp/exploit"  # NOSONAR  # skipcq: BAN-B108


def _recvline(conn: socket.socket) -> str:
    buf = b""
    while not buf.endswith(b"\n"):
        c = conn.recv(1)
        if not c:
            break
        buf += c
    return buf.decode(errors="replace").strip()


def _send(conn: socket.socket, text: str) -> None:
    conn.sendall(text.encode())


def _solved(answer: str, zeros: int) -> bool:
    return hashlib.sha256((PREFIX + answer).encode()).hexdigest().startswith("0" * zeros)


def _handshake(conn: socket.socket, variant: str, zeros: int) -> bool:
    """PoW, credential and launch prompt; False when the client failed one of them."""
    _send(conn, f"[+] Prefix: {PREFIX}\n[!] Your Answer : ")
    answer = _recvline(conn)
    if not _solved(answer, zeros):
        _send(conn, f"\n[-] wrong PoW ({answer})\n")
        return False
    _send(conn, "\n[+] Correct PoW!\n")
    if variant == "slow":
        time.sleep(4)  # reproduce the pre-credential network stall
    _send(conn, "[!] Input your token : ")
    if not _recvline(conn):
        _send(conn, "\n[-] empty token\n")
        return False
    _send(conn, "\n[!] token ok!\n[?] NEED_LAUNCH (y/n) ")
    _recvline(conn)
    return True


def _shell(conn: socket.socket, prompt: str, needles: tuple, flag: str, seconds: int) -> None:
    """Answer each line with the prompt until one holds every needle, then print the flag."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        conn.settimeout(2)
        try:
            line = _recvline(conn)
        except socket.timeout:
            continue
        if line and all(needle in line for needle in needles):
            _send(conn, f"\n{flag}\n{prompt}")
            return
        if line:
            _send(conn, f"\n{prompt}")


def _download(url: str) -> bytes:
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("only HTTP and HTTPS URLs are fetched")
    with urllib.request.urlopen(url, timeout=15) as reply:  # NOSONAR  # skipcq: BAN-B310
        return reply.read()


def _serve_url(conn: socket.socket) -> None:
    _send(conn, f"\n[!] Give me your exploit url, you can run **{BOX_PATH}**\n[!] Input your exploit url : ")
    try:
        data = _download(_recvline(conn))
    except (OSError, ValueError) as exc:
        _send(conn, f"\n[-] download failed: {exc}\n")
        return
    print(f"[mock] downloaded {len(data)} bytes", flush=True)
    _send(conn, "\n~ $ ")
    _shell(conn, "~ $ ", (BOX_PATH,), "FLAG{mock_url_ok}", 30)


def _serve_size(conn: socket.socket) -> None:
    _send(conn, "\n[*] send size in bytes, then the raw bytes:\n")
    size = int(_recvline(conn))
    got = b""
    while len(got) < size:
        chunk = conn.recv(min(65536, size - len(got)))
        if not chunk:
            break
        got += chunk
    _send(conn, f"[+] got {len(got)} bytes\nFLAG{{mock_size_ok}}\n")


def _serve_line(conn: socket.socket, prompt: str, flag: str) -> None:
    _send(conn, prompt)
    _recvline(conn)
    _send(conn, f"{flag}\n")


def _serve_shell(conn: socket.socket) -> None:
    _send(conn, "\n/ # ")
    _shell(conn, "/ # ", (BOX_PATH, "chmod"), "FLAG{mock_shell_ok}", 40)


DELIVERY = {
    "url": _serve_url,
    "slow": _serve_url,
    "size": _serve_size,
    "base64": lambda conn: _serve_line(conn, "\n[*] send the exploit as base64, one line:\n", "FLAG{mock_base64_ok}"),
    "gzip": lambda conn: _serve_line(conn, "\n[*] send gzip+base64, one line:\n", "FLAG{mock_gzip_ok}"),
    "shell": _serve_shell,
}


def _serve_unknown(conn: socket.socket) -> None:
    _serve_line(conn, "\n[?] UNKNOWN_PROMPT please respond: ", "\n[*] ok")


def serve(conn: socket.socket, variant: str, zeros: int | None = None) -> None:
    if _handshake(conn, variant, ZEROS if zeros is None else zeros):
        DELIVERY.get(variant, _serve_unknown)(conn)


def _recv_until(conn: socket.socket, marker: str) -> str:
    seen = b""
    while marker.encode() not in seen:
        chunk = conn.recv(4096)
        if not chunk:
            raise ConnectionError(f"closed before {marker!r}: {seen!r}")
        seen += chunk
    return seen.decode(errors="replace")


def self_test() -> int:
    """In-process round-trip of the PoW + 'size' delivery, no external client. Returns 0 on success."""
    import threading

    zeros = 3  # keep the self-test instant regardless of POW_ZEROS
    payload = b"\x90" * 128
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)

        def _server():
            conn, _ = srv.accept()
            with conn:
                serve(conn, "size", zeros)

        threading.Thread(target=_server, daemon=True).start()
        with socket.create_connection(("127.0.0.1", srv.getsockname()[1]), timeout=5) as cli:
            _recv_until(cli, "Your Answer : ")
            number = 0
            while not _solved(str(number), zeros):
                number += 1
            cli.sendall(f"{number}\n".encode())
            _recv_until(cli, "Input your token : ")
            cli.sendall(b"dummy-token\n")
            _recv_until(cli, "(y/n) ")
            cli.sendall(b"y\n")
            _recv_until(cli, "raw bytes:\n")
            cli.sendall(f"{len(payload)}\n".encode() + payload)
            tail = _recv_until(cli, "}\n")
    ok = "FLAG{mock_size_ok}" in tail
    print("self-test:", "PASS" if ok else f"FAIL ({tail!r})")
    return 0 if ok else 1


def main() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "--self-test":
        return self_test()
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    port = int(sys.argv[1])
    variant = sys.argv[2] if len(sys.argv) > 2 else "size"
    host = sys.argv[3] if len(sys.argv) > 3 else "127.0.0.1"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))  # NOSONAR
        s.listen(1)
        print(f"[mock] listening on {host}:{port}, variant={variant}", flush=True)
        conn, addr = s.accept()
        print(f"[mock] connection from {addr}", flush=True)
        try:
            serve(conn, variant)
        finally:
            time.sleep(1)
            conn.close()
    print("[mock] done", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
