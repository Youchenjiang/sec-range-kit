#!/bin/bash
# 環境檢查（不改動題目資料）。用法: ./start.sh [--core]
#   核心項目缺了 = [FAIL]（會影響解題）；選配項目缺了 = [SKIP]（沒裝而已，不算失敗）。
cd "$(dirname "$(readlink -f "$0")")" || exit 1
export PATH="$HOME/ctf-venv/bin:$PATH:$HOME/go/bin:$HOME/.local/bin:/usr/sbin"
ok()   { printf '[ OK ] %s\n' "$*"; }
bad()  { printf '[FAIL] %s\n' "$*"; FAILS=$((FAILS+1)); }
skp()  { printf '[SKIP] %s\n' "$*"; }
FAILS=0
echo "== CTF 工作區 環境檢查 $(date '+%F %T') =="

# ---- 核心 ----
if timeout 8 curl -s -o /dev/null https://1.1.1.1; then ok "Kali 對外網路可用"; else bad "Kali 對外網路不通（網路或 VPN 問題？）"; fi
miss=""
for t in python3 gcc gdb git curl checksec ROPgadget one_gadget patchelf binwalk sqlmap ffuf pwndbg claude; do command -v "$t" >/dev/null 2>&1 || miss="$miss $t"; done
if [[ -z "$miss" ]]; then ok "核心命令列工具齊全"; else bad "核心工具缺:$miss（重跑安裝程式可補）"; fi
if python3 -W ignore -c "import pwn, z3, Crypto, gmpy2, sympy, requests" 2>/dev/null; then ok "Python 套件（pwntools z3 pycryptodome gmpy2 sympy）$(python3 --version 2>&1)"; else bad "Python 套件有缺（python3 要是 ~/ctf-venv 的那個：$(command -v python3)）"; fi
free_g=$(df -BG --output=avail . | tail -1 | tr -dc 0-9); if [[ "${free_g:-0}" -ge 5 ]]; then ok "磁碟剩餘 ${free_g}G"; else bad "磁碟剩餘不足 ${free_g}G"; fi
if [[ -f docs/EVENT-INFO.md ]]; then ok "docs/EVENT-INFO.md"; else bad "缺 docs/EVENT-INFO.md"; fi

[[ "$1" = "--core" ]] && { echo "== 結果：$([[ $FAILS -eq 0 ]] && echo 核心全部通過 || echo "$FAILS 項失敗") =="; exit $FAILS; }

# ---- 選配 ----
if command -v docker >/dev/null 2>&1 && timeout 15 docker info >/dev/null 2>&1; then
  ok "Docker 引擎運作中"
  for i in ubuntu:22.04 ubuntu:24.04 sagemath/sagemath:latest; do if docker image inspect "$i" >/dev/null 2>&1; then ok "映像檔 $i"; else skp "沒有映像檔 $i（選配）"; fi; done
else
  skp "Docker 不可用（選配；要 Docker Desktop + WSL integration。只影響 tools/sage 與本機重現題目環境）"
fi
if [[ -x "$HOME/hexstrike-ai/hexstrike-env/bin/python3" ]]; then
  tools/hexstrike-server.sh start >/dev/null 2>&1; if tools/hexstrike-server.sh status >/dev/null 2>&1; then ok "HexStrike API (127.0.0.1:8888)"; else skp "HexStrike 起不來（選配），見 ~/.cache/hexstrike-server.log"; fi
else skp "HexStrike 未安裝（選配）"; fi
if [[ -x /opt/ghidra_11.1.2_PUBLIC/ghidraRun ]]; then ok "Ghidra"; else skp "Ghidra 未安裝（選配）"; fi
ex=""; for t in nmap radare2 r2 tshark john hashcat steghide zsteg foremost exiftool nuclei jadx apktool qemu-x86_64 gdb-multiarch seccomp-tools RsaCtfTool; do command -v "$t" >/dev/null 2>&1 || ex="$ex $t"; done
if [[ -z "$ex" ]]; then ok "選配工具齊全"; else skp "選配工具未裝:$ex"; fi
if [[ -f /usr/share/wordlists/rockyou.txt ]]; then ok "rockyou 字典"; else skp "沒有 rockyou 字典（選配）"; fi
n=$(find inbox -mindepth 1 -not -name README.md 2>/dev/null | wc -l); ok "inbox 待處理項目：$n"
echo "== 結果：$([[ $FAILS -eq 0 ]] && echo 核心全部通過 || echo "$FAILS 項核心失敗")（[SKIP] 是選配，沒裝不影響） =="
exit $FAILS
