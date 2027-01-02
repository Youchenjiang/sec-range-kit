#!/usr/bin/env python3
"""Check before an event that headless IDA (`idalib-mcp`) really opens and decompiles a binary.

"Connected" in Claude Code only proves that the server starts. This drives the same server the same way
(MCP over stdio): handshake, open a copy, list functions, decompile one, close.

    python idalib_check.py                      # run it in the folder that holds your .mcp.json
    python idalib_check.py --binary sample.exe

It runs the idalib command in that .mcp.json, so use it only in your own workspace, never in a folder with
challenge files. Nothing on the command line can choose another program. The binary is copied to
a temporary folder first, because IDA writes its database next to the input. Without --binary it uses a
copy of the running Python executable. Standard library only. Exit code 0 = all steps passed, 1 = a step
failed, 2 = no server to test.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

SESSION = "idalib-check"
CONFIG = Path(".mcp.json")
VARIABLE = re.compile(r"\$\{(\w+)(?::-([^}]*))?\}")


class CheckError(RuntimeError):
    """A step failed; the message says which one and why."""


@dataclass
class ServerEntry:
    """How the MCP config says to start the server."""

    command: list[str]
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None


def expand(text: str) -> str:
    """Fill in ${NAME} and ${NAME:-default} the way Claude Code does in .mcp.json."""
    def value(match: re.Match) -> str:
        found = os.environ.get(match[1], match[2])
        if found is None:
            raise LookupError(f"the MCP config uses {match[0]}, but that variable is not set")
        return found
    return VARIABLE.sub(value, text)


def read_entry(name: str, entry) -> ServerEntry | None:
    """Return the entry when it starts idalib, also through a wrapper such as uv; otherwise None."""
    if not isinstance(entry, dict) or not isinstance(entry.get("command"), str):
        return None
    args, env, cwd = entry.get("args") or [], entry.get("env") or {}, entry.get("cwd")
    if "idalib" not in " ".join([name, entry["command"], str(args)]).lower():
        return None
    if not isinstance(args, list) or not isinstance(env, dict):
        raise LookupError(f"server {name}: args must be a list and env an object")
    return ServerEntry([expand(str(part)) for part in (entry["command"], *args)],
                       {key: expand(str(value)) for key, value in env.items()}, expand(cwd) if cwd else None)


def find_server(config: Path) -> ServerEntry:
    """Return the idalib server of an .mcp.json file."""
    try:
        data = json.loads(config.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise LookupError(f"cannot read {config}: {exc.strerror}; run this in your solving folder") from None
    except ValueError as exc:
        raise LookupError(f"{config} is not valid JSON: {exc}") from None
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        raise LookupError(f"{config} has no mcpServers object")
    for name, entry in servers.items():
        found = read_entry(name, entry)
        if found:
            return found
    raise LookupError(f"{config} has no idalib server with a command; see MCP_SETUP.zh-TW.md")


def end_tree(process: subprocess.Popen) -> None:
    """End the server and the IDA workers it started."""
    if os.name == "nt":
        # full path: Windows would look in the current folder first, which may hold untrusted challenge files
        taskkill = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        # false positive: no shell; only the Windows folder and the number of our own child process vary
        # nosemgrep: dangerous-subprocess-use-audit, dangerous-subprocess-use-tainted-env-args
        subprocess.run([taskkill, "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


class StdioServer:
    """A minimal MCP client for one server started over stdio."""

    def __init__(self, entry: ServerEntry, log: Path, timeout: float) -> None:
        self.timeout = timeout
        self.last_id = 0
        self.lines: queue.Queue[str | None] = queue.Queue()
        group = {} if os.name == "nt" else {"start_new_session": True}
        with log.open("wb") as err:
            # false positive: no shell, and the command is the operator's own, from the .mcp.json that
            # Claude Code runs as well
            # nosemgrep: dangerous-subprocess-use-audit
            self.process = subprocess.Popen(entry.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                            text=True, encoding="utf-8", errors="replace", cwd=entry.cwd,
                                            env={**os.environ, **entry.env}, **group)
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
        end_tree(self.process)
        self.process.wait(timeout=10)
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


def check(entry: ServerEntry, binary: Path, timeout: float, report=print) -> bool:
    with tempfile.TemporaryDirectory(prefix="idalib-check-", ignore_cleanup_errors=True) as folder:
        copy = Path(folder, "sample" + binary.suffix)
        log = Path(folder, "server.log")
        try:
            shutil.copyfile(binary, copy)
        except OSError as exc:
            report(f"FAIL  cannot copy {binary}: {exc}")
            return False
        try:
            server = StdioServer(entry, log, timeout)
        except OSError as exc:
            report(f"FAIL  cannot start {entry.command[0]}: {exc}")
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
    parser.add_argument("--binary", type=Path, default=Path(sys.executable), help="binary to open (a copy is used)")
    parser.add_argument("--timeout", type=float, default=120, help="seconds to wait for each answer (default: 120)")
    args = parser.parse_args(argv)
    try:
        entry = find_server(CONFIG)
    except LookupError as exc:
        print(f"no server to test: {exc}", file=sys.stderr)
        return 2
    print("server:", entry.command[0])
    passed = check(entry, args.binary, args.timeout)
    print("PASS: headless IDA works" if passed else "FAILED: use the IDA window or the command-line tools")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
