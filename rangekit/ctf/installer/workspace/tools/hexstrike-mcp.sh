#!/bin/bash
# MCP 進入點：確保 API server 已啟動，再接上 stdio MCP client。
# stdout 只能給 MCP 協定用，所有訊息一律走 stderr。
DIR="$(cd "$(dirname "$0")" && pwd)"
HEX="$HOME/hexstrike-ai"
PORT="${HEXSTRIKE_PORT:-8888}"
"$DIR/hexstrike-server.sh" start >&2
exec "$HEX/hexstrike-env/bin/python3" "$HEX/hexstrike_mcp.py" --server "http://127.0.0.1:$PORT" "$@"
