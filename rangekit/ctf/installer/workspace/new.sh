#!/bin/bash
# 用法: ./new.sh <web|pwn|reverse|crypto|forensic|misc|scenario> <題名>   （也可在任何地方執行 ctf-new）
# 建立：<類別>/<題名>/（original/ 放原始附件、notes.md、解題腳本範本）與 Writeups/<類別>_<題名>.md。已存在的檔案不會被覆蓋。
set -e
cd "$(dirname "$(readlink -f "$0")")"
cat="$1"; raw="$2"
[[ "$cat" = forensics ]] && cat=forensic
[[ -z "$raw" ]] && { echo "用法: $0 <類別> <題名>   類別: web pwn reverse crypto forensic misc scenario"; exit 1; }
[[ -d "$cat" ]] || { echo "沒有這個類別: $cat（可用: web pwn reverse crypto forensic misc scenario）"; exit 1; }
name=$(printf '%s' "$raw" | sed 's/[^A-Za-z0-9._-]\+/_/g; s/^_\+//; s/_\+$//')
[[ -n "$name" ]] || { echo "題名只有特殊字元，請用英文或拼音（例如 baby_rsa）"; exit 1; }
[[ "$name" != "$raw" ]] && echo "題名已改成: $name"

# 負責人：環境變數 CTF_PLAYER > ~/.ctf-player；第一次互動執行時問一次
player="${CTF_PLAYER:-$(cat "$HOME/.ctf-player" 2>/dev/null)}"
if [[ -z "$player" ]] && [[ -t 0 ]]; then
  read -r -p "你的名字（英文或拼音，寫在筆記與 write-up 的「解題者」）: " player
  [[ -n "$player" ]] && echo "$player" > "$HOME/.ctf-player"
fi
player="${player:-unknown}"

d="$cat/$name"; mkdir -p "$d/original"
# 範本來自套件的 rangekit/ctf/templates（建置時複製進 templates/）；沒有就略過
case "$cat" in
  pwn)    [[ -e "$d/exp.py" ]]   || cp templates/pwn_exploit.py "$d/exp.py" 2>/dev/null || true ;;
  web)    [[ -e "$d/solve.py" ]] || cp templates/web_session.py "$d/solve.py" 2>/dev/null || true ;;
  crypto) [[ -e "$d/solve.py" ]] || cp templates/crypto_helpers.py "$d/solve.py" 2>/dev/null || true ;;
  *) ;;
esac
now="$(date '+%F %H:%M')"
event="$(basename "$PWD")"
sub() { local f="$1"; sed "s/{{NAME}}/$name/g; s/{{CAT}}/$cat/g; s/{{CATEGORY}}/$cat/g; s/{{TIME}}/$now/g; s/{{PLAYER}}/$player/g; s/{{OWNER}}/$player/g; s/{{EVENT}}/$event/g" "$f"; }
[[ -e "$d/notes.md" ]] || sub templates/notes.md > "$d/notes.md"
w="Writeups/${cat}_${name}.md"
mkdir -p Writeups
[[ -e "$w" ]] || sub templates/writeup-template.md > "$w"
echo "已建立 $d/   （原始附件放 $d/original/，不要改動）"
echo "  筆記: $d/notes.md    write-up: $w    負責人: $player"
echo "提醒: 先在隊伍頻道說「我做 $cat/$name」，確認沒人已認領。類別速查: templates/cheatsheets/$cat.md"