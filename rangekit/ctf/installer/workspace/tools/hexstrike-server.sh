#!/bin/bash
# 啟動 HexStrike API server（只綁 127.0.0.1，不對比賽網路開放）。
# 用法: tools/hexstrike-server.sh [start|stop|status]
HEX="$HOME/hexstrike-ai"
PY="$HEX/hexstrike-env/bin/python3"
PORT="${HEXSTRIKE_PORT:-8888}"
LOG="$HOME/.cache/hexstrike-server.log"
up() { (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; }
case "${1:-start}" in
  start)
    if up; then echo "already running on :$PORT" >&2; exit 0; fi
    mkdir -p "$(dirname "$LOG")"
    cd "$HEX" || exit 1
    HEXSTRIKE_PORT="$PORT" setsid nohup "$PY" -c \
      "import hexstrike_server as h; h.app.run(host='127.0.0.1', port=h.API_PORT, debug=False)" \
      >>"$LOG" 2>&1 </dev/null &
    for i in $(seq 1 90); do up && { echo "started on :$PORT (log: $LOG)" >&2; exit 0; }; sleep 1; done
    echo "server did not come up, see $LOG" >&2; exit 1 ;;
  stop)   pkill -f "import hexstrike_server as h" && echo stopped >&2 || echo "not running" >&2 ;;
  status) up && echo "running on :$PORT" || { echo "not running"; exit 1; } ;;
  *) echo "usage: $0 start|stop|status" >&2; exit 1 ;;
esac
