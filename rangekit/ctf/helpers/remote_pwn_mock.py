#!/usr/bin/env python3
"""Offline mock of a launch-gated pwn gateway, to test remote_pwn_gateway.ps1 without spending a
real launch. Replays: PoW -> optional credential -> y/n -> one of several exploit-delivery modes.

    python3 -I remote_pwn_mock.py <port> <variant>
        variants: url | size | base64 | gzip | shell | slow | unknown
    python3 -I remote_pwn_mock.py --self-test        # in-process round-trip of the 'size' path

'slow' injects a 4s stall right before the credential prompt -- it reproduces the read-timing race
that a "quiet gap means done, send now" client mis-handles (the whole reason the real client waits
for the actual next keyword instead). 'url' fetches the URL you give it, then drops into a shell with
the file at /tmp/exploit, mirroring the real "give me your exploit url" infra. Standard library only.
"""
from __future__ import annotations
import hashlib
import os
import socket
import sys
import time

PREFIX = "MOCKPREFIX0001"
ZEROS = int(os.environ.get("POW_ZEROS", "6"))  # SHA256(prefix + answer) starts with this many hex 0s


def _recvline(conn: socket.socket) -> str:
    buf = b""
    while not buf.endswith(b"\n"):
        c = conn.recv(1)
        if not c:
            break
        buf += c
    return buf.decode(errors="replace").strip()


def serve(conn: socket.socket, variant: str) -> None:
    send = lambda s: conn.sendall(s.encode())
    send(f"[+] Prefix: {PREFIX}\n[!] Your Answer : ")
    ans = _recvline(conn)
    if not hashlib.sha256((PREFIX + ans).encode()).hexdigest().startswith("0" * ZEROS):
        send(f"\n[-] wrong PoW ({ans})\n")
        return
    send("\n[+] Correct PoW!\n")
    if variant == "slow":
        time.sleep(4)  # reproduce the pre-credential network stall
    send("[!] Input your token : ")
    if not _recvline(conn):
        send("\n[-] empty token\n")
        return
    send("\n[!] token ok!\n[?] NEED_LAUNCH (y/n) ")
    _recvline(conn)

    if variant in ("url", "slow"):
        send("\n[!] Give me your exploit url, you can run **/tmp/exploit**\n[!] Input your exploit url : ")
        url = _recvline(conn)
        try:
            import urllib.request
            data = urllib.request.urlopen(url, timeout=15).read()
        except Exception as e:  # noqa: BLE001
            send(f"\n[-] download failed: {e}\n")
            return
        print(f"[mock] downloaded {len(data)} bytes", flush=True)
        send("\n~ $ ")
        deadline = time.time() + 30
        while time.time() < deadline:
            conn.settimeout(2)
            try:
                line = _recvline(conn)
            except socket.timeout:
                continue
            if line and "/tmp/exploit" in line:
                send("\nFLAG{mock_url_ok}\n~ $ ")
                return
            if line:
                send("\n~ $ ")
    elif variant == "size":
        send("\n[*] send size in bytes, then the raw bytes:\n")
        sz = int(_recvline(conn))
        got = b""
        while len(got) < sz:
            chunk = conn.recv(min(65536, sz - len(got)))
            if not chunk:
                break
            got += chunk
        send(f"[+] got {len(got)} bytes\nFLAG{{mock_size_ok}}\n")
    elif variant == "base64":
        send("\n[*] send the exploit as base64, one line:\n")
        _recvline(conn)
        send("FLAG{mock_base64_ok}\n")
    elif variant == "gzip":
        send("\n[*] send gzip+base64, one line:\n")
        _recvline(conn)
        send("FLAG{mock_gzip_ok}\n")
    elif variant == "shell":
        send("\n/ # ")
        deadline = time.time() + 40
        while time.time() < deadline:
            conn.settimeout(2)
            try:
                line = _recvline(conn)
            except socket.timeout:
                continue
            if line and "/tmp/exploit" in line and "chmod" in line:
                send("\nFLAG{mock_shell_ok}\n/ # ")
                return
            if line:
                send("\n/ # ")
    else:
        send("\n[?] UNKNOWN_PROMPT please respond: ")
        _recvline(conn)
        send("\n[*] ok\n")


def self_test() -> int:
    """In-process round-trip of the PoW + 'size' delivery, no external client. Returns 0 on success."""
    import threading

    global ZEROS
    saved_zeros, ZEROS = ZEROS, 3  # keep the self-test instant regardless of POW_ZEROS

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    result = {}

    def _server():
        c, _ = srv.accept()
        serve(c, "size")
        c.close()

    t = threading.Thread(target=_server, daemon=True)
    t.start()

    cli = socket.create_connection(("127.0.0.1", port), timeout=5)
    banner = cli.recv(4096).decode()
    assert "Prefix:" in banner, banner
    # solve PoW (at the lowered self-test difficulty)
    i = 0
    while not hashlib.sha256((PREFIX + str(i)).encode()).hexdigest().startswith("0" * ZEROS):
        i += 1
    cli.sendall(f"{i}\n".encode())
    time.sleep(0.05)
    _ = cli.recv(4096)  # Correct PoW + token prompt
    cli.sendall(b"dummy-token\n")
    time.sleep(0.05)
    _ = cli.recv(4096)  # token ok + NEED_LAUNCH
    cli.sendall(b"y\n")
    time.sleep(0.05)
    _ = cli.recv(4096)  # size prompt
    payload = b"\x90" * 128
    cli.sendall(f"{len(payload)}\n".encode())
    cli.sendall(payload)
    time.sleep(0.1)
    tail = cli.recv(4096).decode()
    cli.close()
    srv.close()
    ZEROS = saved_zeros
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
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", port))
    s.listen(1)
    print(f"[mock] listening on {port}, variant={variant}", flush=True)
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
