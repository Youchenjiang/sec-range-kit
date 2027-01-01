#!/usr/bin/env python3
"""The link-lab VM's only way out: a forwarding proxy with a host allowlist and a log.

Runs on the HOST and listens on the host-only adapter:

    python -m rangekit.vm.linklab.allow_proxy --listen <host-only IP> --allowed allowed.txt

Only exact host names listed in the allowlist are reached, only on ports 80 and 443,
and never at a non-public address. TLS is not opened, so the allowlist decides which
host the proxy connects to, not what is said inside an https tunnel: a guest program
could ask a shared server for another of its sites. The log has one line per
connection; the requests themselves are in the browser's HAR.

Standard library only.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime
import ipaddress
import socket
import sys
import urllib.parse
from pathlib import Path

from rangekit.common.safe_paths import resolve_cli_path

PORTS = {80, 443}
MAX_HEAD, MAX_BODY, IDLE, DEADLINE = 64 * 1024, 1024 * 1024, 120, 30
HOP_HEADERS = ("host", "connection", "proxy-connection", "proxy-authorization", "keep-alive", "upgrade", "expect")
# asyncio.TimeoutError is not an OSError before Python 3.11
TIMEOUT = asyncio.TimeoutError
BROKEN = (OSError, ValueError, TIMEOUT, asyncio.IncompleteReadError, asyncio.LimitOverrunError)


def load_allowed(path: Path) -> set[str]:
    lines = (line.split("#")[0].strip().lower() for line in path.read_text("utf-8-sig").splitlines())
    return {line for line in lines if line}


async def resolve(host: str, port: int) -> str:
    """IPv4 only. Refuse a name that points into a private network (DNS rebinding)."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, family=socket.AF_INET, type=socket.SOCK_STREAM)
    ips = [info[4][0] for info in infos]
    if not ips or not all(ipaddress.ip_address(ip).is_global for ip in ips):
        raise PermissionError(f"resolves to a non-public address {ips}")
    return ips[0]


def plain_request(method: str, url: urllib.parse.SplitResult, host: str, port: int,
                  headers: list[str]) -> tuple[bytes, int, bool]:
    """(rewritten request head, body length, client waits for 100 Continue) of a non-CONNECT request."""
    fields = {name.strip().lower(): value.strip() for name, _, value in (h.partition(":") for h in headers)}
    size = int(fields.get("content-length", 0))
    if "transfer-encoding" in fields or not 0 <= size <= MAX_BODY:
        raise OverflowError("request body too large or chunked")
    keep = [h for h in headers if h.partition(":")[0].strip().lower() not in HOP_HEADERS]
    path = urllib.parse.urlunsplit(("", "", url.path or "/", url.query, ""))
    name = host if port == 80 else f"{host}:{port}"
    lines = [f"{method} {path} HTTP/1.1", f"Host: {name}", *keep, "Connection: close", "", ""]
    expects = size > 0 and fields.get("expect", "").lower() == "100-continue"
    return "\r\n".join(lines).encode("latin-1"), size, expects


class Proxy:
    def __init__(self, allowed: set[str], log: Path) -> None:
        self.allowed, self.log = allowed, log
        self.connections = 0

    def note(self, *fields: object) -> None:
        stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        line = "\t".join([stamp, *map(str, fields)])
        line = "".join(c if c.isprintable() or c == "\t" else "?" for c in line)
        print(line, flush=True)
        with self.log.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    @staticmethod
    async def pump(source: asyncio.StreamReader, target: asyncio.StreamWriter) -> int:
        total = 0
        # either side closing, or staying idle, ends the transfer
        with contextlib.suppress(OSError, TIMEOUT):
            while data := await asyncio.wait_for(source.read(65536), IDLE):
                total += len(data)
                target.write(data)
                await target.drain()
        return total

    @staticmethod
    async def reply(writer: asyncio.StreamWriter, status: str) -> None:
        try:
            writer.write(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
            await writer.drain()
        except OSError:
            pass  # the client is already gone

    @staticmethod
    async def forward(reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                      upstream: asyncio.StreamWriter, request: tuple[bytes, int, bool]) -> None:
        head, size, expects = request
        if expects:
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
            await writer.drain()
        upstream.write(head + await asyncio.wait_for(reader.readexactly(size), DEADLINE))
        await upstream.drain()

    async def admit(self, tag: str, method: str, host: str, port: int) -> str | None:
        """The address to connect to, or None after logging why the request is refused."""
        if host not in self.allowed or port not in PORTS:
            self.note("DENY", tag, method, f"{host}:{port}")
            return None
        try:
            return await asyncio.wait_for(resolve(host, port), DEADLINE)
        except PermissionError as error:
            self.note("DENY", tag, method, f"{host}:{port}", error)
            return None

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        number = self.connections
        try:
            await self.serve(reader, writer, number)
        except OverflowError:
            await self.reply(writer, "413 Content Too Large")
        except BROKEN as error:
            self.note("ERROR", f"#{number}", type(error).__name__, error)
            await self.reply(writer, "502 Bad Gateway")
        finally:
            writer.close()

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, number: int) -> None:
        tag = f"#{number}"
        head = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)).decode("latin-1")
        first, *headers = head[:-4].split("\r\n")
        method, target, _ = first.split(" ")
        connect = method == "CONNECT"
        url = urllib.parse.urlsplit("//" + target if connect else target)
        if not connect and url.scheme != "http":
            await self.reply(writer, "400 Bad Request")
            return
        host = (url.hostname or "").rstrip(".").lower()
        port = url.port or (443 if connect else 80)
        # one request per connection, and Host comes from the checked URL: a second request cannot slip past
        request = None if connect else plain_request(method, url, host, port, headers)
        ip = await self.admit(tag, method, host, port)
        if ip is None:
            await self.reply(writer, "403 Forbidden")
            return
        self.note("ALLOW", tag, method, f"{host}:{port}" if connect else target, ip)
        up_reader, up_writer = await asyncio.wait_for(asyncio.open_connection(ip, port), 20)
        sending = None
        try:
            if request is None:
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()
                sending = asyncio.create_task(self.pump(reader, up_writer))
            else:
                await self.forward(reader, writer, up_writer, request)
            received = await self.pump(up_reader, writer)
            self.note("DONE", tag, method, f"{host}:{port}", f"{received} bytes received")
        finally:
            if sending:
                sending.cancel()
            up_writer.close()


async def serve_forever(listen: str, port: int, allowed: set[str], log: Path) -> None:
    server = await asyncio.start_server(Proxy(allowed, log).handle, listen, port, limit=MAX_HEAD)
    print(f"listening on {listen}:{port}; allowed: {', '.join(sorted(allowed)) or '(nothing)'}", flush=True)
    async with server:
        await server.serve_forever()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rangekit.vm.linklab.allow_proxy", description="Allowlist proxy.")
    parser.add_argument("--listen", required=True, help="address of the host-only adapter")
    parser.add_argument("--port", type=int, default=8888)
    parser.add_argument("--allowed", required=True, help="one exact host name per line, # starts a comment")
    parser.add_argument("--log", default="proxy.log")
    args = parser.parse_args(argv)
    try:
        # every interface, or a public one, would offer the proxy to other machines
        address = ipaddress.ip_address(args.listen)
        if address.is_unspecified or not address.is_private:
            raise ValueError("--listen must be the private address of the host-only adapter")
        allowed = load_allowed(resolve_cli_path(args.allowed))
        asyncio.run(serve_forever(args.listen, args.port, allowed, resolve_cli_path(args.log)))
    except (OSError, ValueError) as error:  # UnsafePathError is a ValueError
        print(f"error: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
