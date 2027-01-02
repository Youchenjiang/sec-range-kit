#!/usr/bin/env python3
"""Show what fills a Claude Code session before its first answer: tools, connectors, skills, instructions.

Use it before an event to decide what to switch off. It reads a session transcript that Claude Code
already saved on this computer and prints sizes and names only, never message text. It sends nothing.

    python startup_cost.py                        # newest transcript of the current folder
    python startup_cost.py path/to/session.jsonl --top 15

The total is the token count of the first answer. The split is an estimate: characters scaled to that
total. The transcript format is not documented and can change; a transcript without the needed records
gives exit code 1. Standard library only.
"""
from __future__ import annotations

import argparse
import json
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

    def estimate(self, chars: int) -> int:
        return round(chars * self.tokens / self.total_chars)


def size(value) -> int:
    return len(value) if isinstance(value, str) else len(json.dumps(value, ensure_ascii=False))


def server_of(tool: str) -> str:
    """Return the MCP server part of a tool name, or an empty string for a built-in tool."""
    return tool.split("__")[1] if tool.startswith("mcp__") and tool.count("__") >= 2 else ""


def message_chars(message: dict) -> int:
    content = message.get("content") or []
    if isinstance(content, str):
        return len(content)
    return sum(len(part.get("text") or "") if isinstance(part, dict) else len(str(part)) for part in content)


def read_start(path: Path) -> tuple[dict | None, int, dict, int]:
    """Read up to the first answer: request shape, message characters, attachments, tokens."""
    shape, messages, attachments = None, 0, {}
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            kind = record.get("type")
            if kind == "api-request-shape" and shape is None:
                shape = record.get("shape")
            elif kind == "api-request-blob":
                messages += message_chars(record.get("message") or {})
            elif isinstance(record.get("attachment"), dict):
                attachments.setdefault(record["attachment"].get("type"), record["attachment"])
            elif kind == "assistant":
                usage = (record.get("message") or {}).get("usage")
                if usage:
                    return shape, messages, attachments, sum(usage.get(key) or 0 for key in USAGE_KEYS)
    return shape, messages, attachments, 0


def measure(path: Path) -> Startup:
    shape, messages, attachments, tokens = read_start(path)
    if not shape or not tokens:
        raise ValueError("no first request with a token count in this transcript (empty session or another format)")
    result = Startup(tokens=tokens)
    parts, servers, labels = result.parts, result.servers, {}
    for tool in shape.get("tools", []):
        server = server_of(tool.get("name") or "")
        parts["MCP tool definitions" if server else "built-in tools"] += size(tool)
        if server:
            servers[server] += size(tool)
    parts["system prompt"] = sum(size(block.get("text", "")) for block in shape.get("system", []))

    deferred = attachments.get("deferred_tools_delta", {})
    for name, line in zip(deferred.get("addedNames", []), deferred.get("addedLines", [])):
        parts["deferred tool names"] += len(line) + 1
        if server_of(name):
            servers[server_of(name)] += len(line) + 1
    instructions = attachments.get("mcp_instructions_delta", {})
    for name, block in zip(instructions.get("addedNames", []), instructions.get("addedBlocks", [])):
        parts["MCP server instructions"] += len(block)
        servers[name] += len(block)
        found = CONNECTOR_NAME.search(block)
        if found:
            labels[name] = found.group(1)
    listing = attachments.get("skill_listing", {}).get("content") or ""
    parts["skill list"] = len(listing)
    for item in SKILL_START.split(listing)[1:]:
        result.skills[re.match(r"[\w-]+(?::[\w-]+)?", item).group()] += len(item)
    agents = attachments.get("agent_listing_delta", {}).get("addedLines", [])
    parts["agent list"] = sum(len(line) + 1 for line in agents)

    tools_and_system = parts["built-in tools"] + parts["MCP tool definitions"] + parts["system prompt"]
    itemised = sum(parts.values()) - tools_and_system
    parts["CLAUDE.md, first message and the rest"] = max(0, messages - itemised)
    result.total_chars = tools_and_system + max(messages, itemised)
    result.servers = Counter()
    for name, chars in servers.items():
        result.servers[labels.get(name, name)] += chars
    return result


def newest_transcript(folder: Path, home: Path | None = None) -> Path:
    """Find the newest transcript that Claude Code saved for a folder."""
    projects = (home or Path.home()) / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(folder))
    found = sorted(projects.glob("*.jsonl"), key=lambda item: item.stat().st_mtime)
    if not found:
        raise FileNotFoundError(f"no transcript in {projects}; pass the .jsonl file yourself")
    return found[-1]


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
    parser.add_argument("transcript", type=Path, nargs="?", help="session .jsonl (default: newest of this folder)")
    parser.add_argument("--top", type=int, default=10, help="rows per list (default: 10)")
    args = parser.parse_args(argv)
    try:
        path = args.transcript or newest_transcript(Path.cwd())
        start = measure(path)
    except (OSError, ValueError) as exc:
        print(f"cannot measure: {exc}", file=sys.stderr)
        return 1
    lines = [f"{path.name}: {start.tokens:,} tokens before the first answer"]
    lines += table("By part", start.parts, start)
    lines += table("By MCP server: everything it adds; already counted above", start.servers, start, args.top)
    lines += table("By skill: list entries only; already counted above", start.skills, start, args.top)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
