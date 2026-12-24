#!/bin/bash
# 開工：問一次名字、（若有裝）啟動 Docker Desktop / HexStrike、跑環境檢查。
#   ./up.sh           啟動 + 檢查
#   ./up.sh status    只檢查
#   ./up.sh stop      停掉 HexStrike
# Windows 的桌面啟動器會呼叫它，然後用 VS Code 開啟這個資料夾。
cd "$(dirname "$(readlink -f "$0")")" || exit 1
DD='C:\Program Files\Docker\Docker\Docker Desktop.exe'
PS=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
case "${1:-}" in
  stop)   tools/hexstrike-server.sh stop; exit 0 ;;
  status) exec ./start.sh ;;
  *) ;;
esac

if [[ ! -s "$HOME/.ctf-player" ]] && [[ -t 0 ]]; then
  read -r -p "你的名字（英文或拼音；寫在筆記與 write-up 的「解題者」）: " p
  [[ -n "$p" ]] && echo "$p" > "$HOME/.ctf-player"
fi

if [[ -e "/mnt/c/Program Files/Docker/Docker/Docker Desktop.exe" ]]; then
  echo "[Docker Desktop]"
  if command -v docker >/dev/null 2>&1 && timeout 10 docker info >/dev/null 2>&1; then echo "      已在執行"
  else
    "$PS" -NoProfile -Command "Start-Process '$DD'" >/dev/null 2>&1 || echo "      無法從 WSL 啟動，請手動開啟 Docker Desktop"
    printf "      等待引擎啟動（最多 3 分鐘，沒有 Docker 也可以先解題）"
    for _ in $(seq 1 36); do command -v docker >/dev/null 2>&1 && timeout 5 docker info >/dev/null 2>&1 && break; printf "."; sleep 5; done; echo
  fi
fi
if [[ -x "$HOME/hexstrike-ai/hexstrike-env/bin/python3" ]]; then
  echo "[HexStrike API server]"; tools/hexstrike-server.sh start 2>&1 | sed 's/^/      /'
fi

# Claude Code 的 VS Code 擴充套件（WSL 端）：第一次才試，失敗不影響
if command -v code >/dev/null 2>&1 && [[ ! -e "$HOME/.cache/.cc-ext-tried" ]]; then
  mkdir -p "$HOME/.cache"; touch "$HOME/.cache/.cc-ext-tried"
  timeout 120 code --install-extension anthropic.claude-code >/dev/null 2>&1 || true
fi

./start.sh
exit $?
