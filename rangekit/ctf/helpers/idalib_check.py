#!/usr/bin/env python3
"""Check before an event that headless IDA (`idalib-mcp`) really opens and decompiles a binary.

"Connected" in Claude Code only proves that the server starts. This drives the same server the same way
(MCP over stdio): handshake, open a copy, list functions, decompile one, close.

    python idalib_check.py                          # the idalib entry of .mcp.json in this folder
    python idalib_check.py --config path/.mcp.json --binary sample.exe
    python idalib_check.py --server path/to/idalib-mcp.exe

It runs the command written in the config, so point it only at your own workspace. The binary is copied to
a temporary folder first, because IDA writes its database next to the input. Without --binary it uses a
copy of the running Python executable. Standard library only. Exit code 0 = all steps passed, 1 = a step
failed, 2 = no server to test.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

SESSION = "idalib-check"
DEFAULT_ARGS = ["--stdio", "--max-workers", "1"]


class CheckError(RuntimeError):
    """A step failed; the message says which one and why."""


def server_command(config: Path) -> list[str]:
    """Return the command line of the idalib server in an .mcp.json file."""
    try:
        servers = json.loads(config.read_text(encoding="utf-8-sig")).get("mcpServers", {})
    except FileNotFoundError:
        raise LookupError(f"{config} does not exist") from None
    except (ValueError, AttributeError) as exc:
        raise LookupError(f"{config} is not a valid MCP config: {exc}") from None
    for name, entry in servers.items():
        command = entry.get("command", "")
        if command and "idalib" in (name + command).lower():
            return [command, *entry.get("args", [])]
    raise LookupError(f"{config} has no idalib server with a command; see MCP_SETUP.zh-TW.md")


class StdioServer:
    """A minimal MCP client for one server started over stdio."""

    def __init__(self, command: list[str], log: Path, timeout: float) -> None:
        self.timeout = timeout
        self.last_id = 0
        self.lines: queue.Queue[str | None] = queue.Queue()
        with log.open("wb") as err:
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                            text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, message: dict) -> None:
        try:
            self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
            self.process.stdin.flush()
        except OSError as exc:
            raise CheckError(f"the server stopped: {exc}") from None

    def request(self, method: str, params: dict) -> dict:
        self.last_id += 1
        self.send({"id": self.last_id, "method": method, "params": params})
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                line = self.lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                raise CheckError(f"no answer to {method} within {self.timeout:g} s") from None
            if line is None:
                raise CheckError(f"the server stopped during {method}")
            try:
                reply = json.loads(line)
            except ValueError:
                continue  # a log line, not a message
            if isinstance(reply, dict) and reply.get("id") == self.last_id:
                if "error" in reply:
                    raise CheckError(f"{method}: {reply['error']}")
                return reply.get("result", {})

    def call(self, tool: str, **arguments):
        """Call one tool and return its decoded answer."""
        result = self.request("tools/call", {"name": tool, "arguments": arguments})
        text = "".join(part.get("text", "") for part in result.get("content", []))
        if result.get("isError"):
            raise CheckError(f"{tool}: {text[:300]}")
        try:
            data = json.loads(text)
        except ValueError:
            raise CheckError(f"{tool}: unexpected answer {text[:300]!r}") from None
        if isinstance(data, dict) and (data.get("success") is False or data.get("error")):
            raise CheckError(f"{tool}: {data.get('error') or text[:300]}")
        return data

    def stop(self) -> None:
        """End the server and the IDA workers it started."""
        if os.name == "nt" and self.process.poll() is None:
            taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
            subprocess.run([str(taskkill), "/PID", str(self.process.pid), "/T", "/F"], capture_output=True, check=False)
        elif self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        for stream in (self.process.stdin, self.process.stdout):
            try:
                stream.close()
            except OSError:
                pass


def first_function(listing) -> dict:
    """Pick `main` when it has a name, otherwise the first function."""
    pages = listing if isinstance(listing, list) else [listing]
    functions = [f for page in pages if isinstance(page, dict) for f in page.get("data", [])]
    if not functions:
        raise CheckError("list_funcs: no functions found")
    return next((f for f in functions if f.get("name") == "main"), functions[0])


def run_steps(server: StdioServer, binary: Path, report=print) -> None:
    info = server.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                         "clientInfo": {"name": SESSION, "version": "1"}})
    server.send({"method": "notifications/initialized"})
    report(f"ok  handshake: {info.get('serverInfo', {}).get('name', 'unnamed server')}")
    tools = {tool["name"] for tool in server.request("tools/list", {}).get("tools", [])}
    missing = {"idb_open", "list_funcs", "decompile", "idb_close"} - tools
    if missing:
        raise CheckError(f"tools/list: missing {', '.join(sorted(missing))}")
    report(f"ok  tools: {len(tools)}")
    server.call("idb_open", input_path=str(binary), preferred_session_id=SESSION)
    report("ok  open")
    target = first_function(server.call("list_funcs", queries={"offset": 0, "count": 50}, database=SESSION))
    report(f"ok  functions: testing {target.get('name')} at {target.get('addr')}")
    code = server.call("decompile", addr=target.get("addr"), database=SESSION).get("code")
    if not code:
        raise CheckError("decompile: empty result (is there a decompiler licence for this architecture?)")
    report(f"ok  decompile: {len(code.splitlines())} lines")
    server.call("idb_close", database=SESSION, save=False)
    report("ok  close")


def check(command: list[str], binary: Path, timeout: float, report=print) -> bool:
    with tempfile.TemporaryDirectory(prefix="idalib-check-", ignore_cleanup_errors=True) as folder:
        copy = Path(folder, "sample" + binary.suffix)
        shutil.copyfile(binary, copy)
        log = Path(folder, "server.log")
        try:
            server = StdioServer(command, log, timeout)
        except OSError as exc:
            report(f"FAIL  cannot start {command[0]}: {exc}")
            return False
        try:
            run_steps(server, copy, report)
            return True
        except CheckError as exc:
            report(f"FAIL  {exc}")
        finally:
            server.stop()
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines()[-5:]:
            report("      " + line)
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that headless IDA opens and decompiles a binary.")
    parser.add_argument("--config", type=Path, default=Path(".mcp.json"), help="MCP config (default: ./.mcp.json)")
    parser.add_argument("--server", help="idalib-mcp executable, instead of the config")
    parser.add_argument("--binary", type=Path, default=Path(sys.executable), help="binary to open (a copy is used)")
    parser.add_argument("--timeout", type=float, default=120, help="seconds to wait for each answer (default: 120)")
    args = parser.parse_args(argv)
    try:
        command = [args.server, *DEFAULT_ARGS] if args.server else server_command(args.config)
    except LookupError as exc:
        print(f"no server to test: {exc}", file=sys.stderr)
        return 2
    if not args.binary.is_file():
        parser.error(f"{args.binary} is not a file")
    print("server:", command[0])
    passed = check(command, args.binary, args.timeout)
    print("PASS: headless IDA works" if passed else "FAILED: use the IDA window or the command-line tools")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
