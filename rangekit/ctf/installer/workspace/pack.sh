#!/bin/bash
# 用法: ./pack.sh [題名...]     （也可在任何地方執行 ctf-pack）
# 把 write-up、筆記、解題腳本打成一個壓縮檔放進 out/，方便貼給隊友（卡住交接）或併入隊伍 write-up。
# 不含 original/（大檔）、loot/、ctfd.env；單檔超過 2 MB 的略過。不含任何憑證。
cd "$(dirname "$(readlink -f "$0")")" || exit 1
player="$(cat "$HOME/.ctf-player" 2>/dev/null || echo unknown)"
stamp=$(date '+%m%d-%H%M')
mkdir -p out
list=$(mktemp)
{
  ls Writeups/*.md 2>/dev/null
  for c in web pwn reverse crypto forensic misc scenario; do
    for d in "$c"/*/; do
      [[ -d "$d" ]] || continue
      n=$(basename "$d")
      if [[ $# -gt 0 ]]; then case " $* " in *" $n "*) ;; *) continue ;; esac; fi
      find "$d" -type f -not -path '*/original/*' -size -2048k
    done
  done
} | sort -u > "$list"
if [[ $# -gt 0 ]]; then for n in "$@"; do ls Writeups/*_"$n".md 2>/dev/null; done > "$list.w"; { cat "$list.w"; grep -v '^Writeups/' "$list"; } | sort -u > "$list.2"; mv "$list.2" "$list"; rm -f "$list.w"; fi
[[ -s "$list" ]] || { echo "沒有可打包的內容（先用 ./new.sh 建題）"; rm -f "$list"; exit 1; }
f="out/${player}-${stamp}.tar.gz"
tar -czf "$f" -T "$list" && echo "已打包 $(wc -l < "$list") 個檔案 → $PWD/$f"
win_path="//wsl.localhost/${WSL_DISTRO_NAME:-kali-linux}$PWD/$f"
printf 'Windows 檔案總管路徑: %s\n' "${win_path//\//\\}"
rm -f "$list"
