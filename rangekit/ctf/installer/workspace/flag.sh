#!/bin/bash
# 用法: ./flag.sh <題名> '<flag>'    只記錄到 loot/flags.md，不提交（沒有任何工具會替你提交 flag）。
cd "$(dirname "$(readlink -f "$0")")" || exit 1
[[ -z "$2" ]] && { echo "用法: $0 <題名> '<flag>'"; exit 1; }
mkdir -p loot
[[ -e loot/flags.md ]] || printf '| 時間 | 題目 | flag | 狀態 |\n|---|---|---|---|\n' > loot/flags.md
# shellcheck disable=SC2016  # the backticks are Markdown, not a command
printf '| %s | %s | `%s` | 待提交（由人提交） |\n' "$(date '+%m-%d %H:%M:%S')" "$1" "$2" >> loot/flags.md
tail -1 loot/flags.md
echo ">> 現在：1) 依團隊規則回報這個 flag  2) 由負責提交的人自己送（你不要用工具送）  3) 補完 Writeups/ 與 notes.md  4) ./pack.sh"