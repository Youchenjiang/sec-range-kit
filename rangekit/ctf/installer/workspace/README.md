# CTF 解題工作區（Kali / WSL）

Kali（WSL2）＋ Claude Code。先讀 `docs/TEAM-RULES.md` 與 `docs/EVENT-INFO.md`（賽程、規則、flag 怎麼處理）。

## 最常用的指令（在這個資料夾，或任何地方用 ctf-new / ctf-pack）
| 想做的事 | 指令 |
|---|---|
| 開一題（先在隊伍頻道認領） | `./new.sh <web\|pwn\|reverse\|crypto\|forensic\|misc\|scenario> <題名>` |
| 記錄 flag（只記錄，不會提交） | `./flag.sh <題名> '<flag>'` |
| 打包 write-up 材料 / 交接卡住的題 | `./pack.sh [題名]` |
| 環境檢查（核心必過，[SKIP] 是選配） | `./start.sh` |
| 啟動並檢查 | `./up.sh` |

## 目錄
| 目錄 | 用途 |
|---|---|
| web/ pwn/ reverse/ crypto/ forensic/ misc/ scenario/ | 一題一個子資料夾：`original/`（原始附件，別動）、`notes.md`、解題腳本 |
| Writeups/ | 每題的 write-up（`new.sh` 建骨架；解出後補完整腳本與指令） |
| templates/ | notes / write-up 範本、解題腳本範本、各類別速查（`cheatsheets/`） |
| docs/ | 比賽資訊、團隊規則 |
| out/ | `pack.sh` 的輸出 |
| loot/flags.md | 找到的 flag 紀錄（由人提交） |
| .claude/ | skills（solve、autopilot、ctf-*）與子 Agent |

## 底線
- Flag 由人提交；不猜、不暴力送、不叫 AI 送。
- 不掃描、不壓測平台與題目主機。
- 不貼 VPN 設定檔、帳密；write-up 何時能公開看 `docs/EVENT-INFO.md`。
- Kali 路徑（Windows 檔案總管）：`\\wsl.localhost\__DISTRO__\home\__KALI_USER__\ctf\__WS_NAME__`