#!/usr/bin/env python3
"""Show what fills a Claude Code session before its first answer: tools, connectors, skills, instructions.

Use it before an event to decide what to switch off. It reads a session transcript that Claude Code
already saved on this computer and prints sizes and names only, never message text. It sends nothing.

    python startup_cost.py                        # newest session of the current folder
    python startup_cost.py --session 1a2b3c4d --top 15

The total is the token count of the first answer. The split is an estimate: characters scaled to that
total. The transcript format is not documented and can change; a transcript without the needed records
gives exit code 1. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

USAGE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
SKILL_START = re.compile(r"(?m)^- (?=[\w-]+(?::[\w-]+)?(?: \(|:))")
CONNECTOR_NAME = re.compile(r'This connector is named "([^"]+)"')


@dataclass
class Startup:
    tokens: int = 0
    total_chars: int = 0
    parts: Counter = field(default_factory=Counter)
    servers: Counter = field(default_factory=Counter)
    skills: Counter = field(default_factory=Counter)
    media: int = 0

    def estimate(self, chars: int) -> int:
        return round(chars * self.tokens / self.total_chars)


def size(value) -> int:
    return len(value) if isinstance(value, str) else len(json.dumps(value, ensure_ascii=False))


def server_of(tool: str) -> str:
    """Return the MCP server part of a tool name, or an empty string for a built-in tool."""
    return tool.split("__")[1] if tool.startswith("mcp__") and tool.count("__") >= 2 else ""


@dataclass
class Request:
    """What a transcript records up to the first answer."""

    shape: dict | None = None
    message_chars: int = 0
    media: int = 0
    attachments: dict = field(default_factory=dict)
    cwd: str | None = None
    tokens: int = 0

    def add_message(self, content) -> None:
        for part in content if isinstance(content, list) else [content or ""]:
            if not isinstance(part, dict):
                self.message_chars += size(part)
            elif part.get("type") in ("image", "document"):
                self.media += 1  # encoded size says nothing about tokens
            else:
                self.message_chars += size(part["text"] if part.get("type") == "text" else part)

    def add(self, record: dict) -> None:
        kind, message = record.get("type"), record.get("message") or {}
        self.cwd = self.cwd or record.get("cwd")
        if kind == "api-request-shape":
            self.shape = self.shape or record["shape"]
        elif kind == "api-request-blob":
            self.add_message(message.get("content"))
        elif kind == "assistant":
            usage = message.get("usage") or {}
            self.tokens = sum(usage.get(key) or 0 for key in USAGE_KEYS)
        elif record.get("attachment"):
            self.attachments.setdefault(record["attachment"]["type"], record["attachment"])

    def added(self, kind: str, *fields: str):
        """Return the rows of a delta attachment, one tuple per added item."""
        attachment = self.attachments.get(kind, {})
        return list(zip(*(attachment.get(name, []) for name in fields)))


def read_start(path: Path) -> Request:
    """Read a transcript up to its first answer."""
    request = Request()
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                request.add(record)
            if request.tokens:
                break
    return request


def count_servers(request: Request, result: Startup) -> None:
    """Add what each MCP server puts into the request; connectors get their readable name."""
    chars, labels = Counter(), {}
    for tool in request.shape["tools"]:
        server = server_of(tool.get("name") or "")
        result.parts["MCP tool definitions" if server else "built-in tools"] += size(tool)
        chars[server] += size(tool)
    for name, line in request.added("deferred_tools_delta", "addedNames", "addedLines"):
        result.parts["deferred tool names"] += len(line) + 1
        chars[server_of(name)] += len(line) + 1
    for name, block in request.added("mcp_instructions_delta", "addedNames", "addedBlocks"):
        result.parts["MCP server instructions"] += len(block)
        chars[name] += len(block)
        found = CONNECTOR_NAME.search(block)
        labels[name] = found[1] if found else name
    del chars[""]  # built-in tools
    for name, count in chars.items():
        result.servers[labels.get(name, name)] += count


def count_skills(request: Request, result: Startup) -> None:
    listing = request.attachments.get("skill_listing", {}).get("content") or ""
    result.parts["skill list"] = len(listing)
    for item in SKILL_START.split(listing)[1:]:
        result.skills[re.match(r"[\w-]+(?::[\w-]+)?", item)[0]] += len(item)


def split(request: Request) -> Startup:
    result = Startup(tokens=request.tokens, media=request.media)
    count_servers(request, result)
    count_skills(request, result)
    parts = result.parts
    parts["agent list"] = sum(len(line) + 1 for (line,) in request.added("agent_listing_delta", "addedLines"))
    parts["system prompt"] = sum(size(block.get("text", "")) for block in request.shape["system"])
    outside = parts["built-in tools"] + parts["MCP tool definitions"] + parts["system prompt"]
    itemised = sum(parts.values()) - outside
    parts["CLAUDE.md, first message and the rest"] = max(0, request.message_chars - itemised)
    result.total_chars = sum(parts.values())
    return result


def measure(path: Path, folder: Path | None = None) -> Startup:
    """Split the first request of a transcript; with a folder, only when the session ran there."""
    try:
        request = read_start(path)
        if folder and request.cwd and os.path.normcase(request.cwd) != os.path.normcase(folder):
            raise ValueError("the session ran in another folder")
        if not request.shape or not request.tokens:
            raise ValueError("no first answer with a token count yet, or another transcript format")
        return split(request)
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError(f"unexpected transcript format ({type(exc).__name__}: {exc})") from None


def transcripts(folder: Path, home: Path | None = None) -> list[Path]:
    """List the sessions that Claude Code saved for a folder, newest first."""
    projects = (home or Path.home()) / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(folder))
    return sorted(projects.glob("*.jsonl"), key=lambda item: item.stat().st_mtime, reverse=True)


def newest_start(folder: Path, session: str = "", home: Path | None = None) -> tuple[str, Startup]:
    """Measure the newest usable session; one without an answer yet or from another folder is skipped."""
    reason = "no saved session"
    for path in transcripts(folder, home):
        if path.stem.startswith(session):
            try:
                return path.stem, measure(path, folder)
            except ValueError as exc:
                reason = reason if "newest" in reason else f"newest session {path.stem[:8]}: {exc}"
    raise ValueError(f"{reason} (folder {folder})")


def table(title: str, rows: Counter, start: Startup, top: int | None = None) -> list[str]:
    lines = ["", f"{title} (estimated tokens)"]
    shown = [(name, chars) for name, chars in rows.most_common(top) if chars]
    lines += [f"  {start.estimate(chars):>7,}  {name}" for name, chars in shown]
    hidden = sum(rows.values()) - sum(chars for _, chars in shown)
    if hidden:
        lines.append(f"  {start.estimate(hidden):>7,}  ({len(rows) - len(shown)} more)")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show what fills a Claude Code session before its first answer.")
    parser.add_argument("--session", default="", help="start of a session id of this folder (default: the newest)")
    parser.add_argument("--top", type=int, default=10, help="rows per list (default: 10)")
    args = parser.parse_args(argv)
    try:
        name, start = newest_start(Path.cwd(), args.session)
    except (OSError, ValueError) as exc:
        print(f"cannot measure: {exc}", file=sys.stderr)
        return 1
    lines = [f"{name}: {start.tokens:,} tokens before the first answer"]
    if start.media:
        lines.append(f"{start.media} image or document block(s) cannot be sized, so the estimates below are too high")
    lines += table("By part", start.parts, start)
    lines += table("By MCP server: everything it adds; already counted above", start.servers, start, args.top)
    lines += table("By skill: list entries only; already counted above", start.skills, start, args.top)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
