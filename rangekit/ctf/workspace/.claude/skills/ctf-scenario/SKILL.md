---
name: ctf-scenario
description: CTF「情境題」解法流程：題目給一段事件或環境的情境敘述，要求多步驟調查（事件應變、惡意程式、記錄分析）或滲透（多台主機、Windows / AD、橫向移動），通常拆成多個小題或需要串起一條攻擊鏈。題目敘述是故事形式、有多個小問題、或給了一整包證據 / 一個網段時使用。
---

# 情境題

情境題不是新的技術類別，而是把 web、forensics、reverse、crypto 的技巧**串成一條鏈**。難點在於不迷路：每一步的輸出是下一步的輸入，漏記一個帳密或 IP 就卡住。

## 0. 先建立「情境檔」
在題目資料夾建 `scenario.md`，全程維護（這也是 write-up 的骨架）：
```
## 情境原文（一字不改）
## 小題清單            ← 每題：問什麼、答案格式、目前答案、依據
## 已知事實            ← 主機 / IP / 帳號 / 密碼 / 雜湊 / 時間點 / 檔名，每項標來源
## 時間軸              ← 調查型：事件依時間排列
## 攻擊鏈              ← 滲透型：入口 → 立足點 → 提權 → 橫向 → 目標
## 待驗證假設
```
讀完情境敘述，先把所有小題抄進清單。**小題的順序通常就是出題者預期的調查順序**，也是提示。

## 1. 判斷是哪一型
| 給你的東西 | 型別 | 主要用到 |
|---|---|---|
| 記憶體映像、磁碟映像、evtx、pcap、log、可疑檔案 | **事件調查** | `ctf-forensics`、`ctf-reverse` |
| 一個 IP / 網段 / VPN 設定、「取得某主機權限」 | **滲透** | `ctf-web`、`ctf-pwn`、下方 AD 流程 |
| 一個惡意程式樣本 + 「它做了什麼」 | **惡意程式分析** | `ctf-reverse`、`ctf-crypto`（C2 加密） |
| 混合 | 先調查再滲透（從證據找出帳密 / 入口） | 全部 |

## 2. 事件調查型
目標是回答「誰、何時、從哪裡、用什麼方法、做了什麼、拿走什麼」。
1. **盤點證據**：每個檔案 `file`、大小、雜湊，記進已知事實。
2. **先快掃再深挖**：
   - evtx → `hayabusa csv-timeline -d <dir> -o tl.csv -w`，先看 high / critical。
   - 記憶體 → `vol -f mem windows.info`、`pstree`、`cmdline`、`netscan`、`malfind`。
   - pcap → `tshark -q -z conv,tcp`、`-z io,phs`，找最大流量與異常埠。
   - 磁碟 → `fls -r`，看使用者目錄、下載、暫存、啟動項、最近修改的檔案。
   - Web log → 依來源 IP 統計、找掃描特徵與第一個成功的攻擊請求（狀態碼由 4xx/5xx 轉 200）。
3. **以時間為軸串起來**：不同來源的時間戳先確認時區（UTC 或本地）再合併到時間軸。
4. **每個小題的答案都要有依據**（哪個檔案、哪一筆記錄、哪個 offset）。答案格式照題目要求（時間格式、大小寫、是否含副檔名）— 格式錯是情境題最常見的失分。
5. 常見問法與去處：
   | 問題 | 去哪找 |
   |---|---|
   | 攻擊者 IP、入侵時間 | Web log 首個惡意請求、4624/4625、防火牆記錄、pcap |
   | 利用的弱點 / CVE | 攻擊請求的 payload 特徵、被打的服務版本 |
   | 上傳的 webshell / 惡意檔名與雜湊 | Web 目錄新檔、`filescan`、pcap 匯出物件 → `sha256sum` |
   | 執行了什麼指令 | 4688、PowerShell 4104、`cmdline`、bash_history、webshell 請求參數 |
   | 持久化方式 | Run 機碼、排程工作（4698）、新服務（7045）、新帳號（4720）、cron、`authorized_keys` |
   | 橫向移動 | 4624 type 3/10、4648、SMB / WinRM / RDP 連線 |
   | 外洩了什麼、傳到哪 | pcap 大流量、DNS 長子網域、壓縮檔建立記錄、C2 位址 |
   | 惡意程式的 C2 / 金鑰 | 逆向樣本（`ctf-reverse`），設定常被 XOR / RC4 / base64 包起來 |

## 3. 滲透型
**範圍只限題目明確給的主機與網段。** 不確定某台是不是題目的一部分就先不碰，列入「需要選手處理」。掃描併發調低。
1. **偵察**：`nmap -sV -sC -Pn -T3 <ip>`（單機全埠用 `-p- --min-rate 500`，不要更高）；結果記進已知事實。
2. **找入口**：Web 服務走 `ctf-web`；已知版本的服務 `searchsploit <名稱 版本>`；匿名 FTP / SMB / NFS / Redis；預設帳密。
3. **立足點後**：先穩定 shell，然後**立刻搜集憑證**（設定檔、歷史記錄、環境變數、資料庫、SSH 金鑰），全部記進已知事實 — 情境題的下一步幾乎都靠前一步拿到的憑證。
4. **Linux 提權**：`sudo -l`、SUID（`find / -perm -4000 2>/dev/null`）、可寫的 cron / service、capabilities、核心版本、docker 群組。
5. **Windows / AD**：
   - 列舉：`nxc smb <ip> -u U -p P --shares --users`、`enum4linux-ng -A <ip>`、`nxc ldap <dc> -u U -p P --bloodhound`（沒有 BloodHound GUI 就直接讀 JSON 或用 ldap 查詢）。
   - 常見路徑：AS-REP roasting（`impacket-GetNPUsers`）、Kerberoasting（`impacket-GetUserSPNs -request`）→ hashcat（`-m 18200` / `13100`）；密碼噴灑（`nxc smb <ip> -u users.txt -p 'Pass' --continue-on-success`，注意鎖定）；GPP 密碼；可讀的共享裡的腳本。
   - 拿到憑證或雜湊：`evil-winrm -i <ip> -u U -p P`（或 `-H <NTLM>`）、`impacket-psexec`、`impacket-wmiexec`、`impacket-secretsdump`（倒出更多雜湊，pass-the-hash 往下一台）。
6. **需要靶機回連時**：Kali 在 NAT 後面，見 `AGENTS.md` 的 `tools/portfwd.sh`；優先用不需回連的方式（WinRM、psexec、bind shell）。
7. 每拿下一台就更新攻擊鏈，並回頭檢查小題清單有哪些現在答得出來。

## 4. 卡住時
- 重讀情境原文，找還沒用到的名詞（人名、主機名、檔名、日期）— 出題者寫進去的東西多半有用。
- 檢查已知事實裡有沒有還沒試過的憑證 × 服務組合（憑證重用是情境題常客）。
- 某小題卡住不代表後面卡住：先跳過，後面的證據常回頭解開前面。
