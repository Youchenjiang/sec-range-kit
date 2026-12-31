# KoH 夜班工具

King of the Hill 題目半夜改規則時，讓 AI 自己改寫 bot、測試、上傳。**夜間時段全自動，不出任何聲音。**換題目只改設定檔。
打法見 `cheatsheets/king-of-the-hill.md`。

**適用範圍：** 兩個 bot 檔案對打、引擎印出 JSON 分數的遊戲，引擎可以在 Kali 跑。其他型態（塔防編隊、單人闖關）只能用監看和警報。
夜班需要 WSL Kali 和 `bwrap`（`apt install bubblewrap`）。

## 改版後會自動發生什麼

1. 發現規則頁或公告有變，只認「我們這題真的改版上線」（`live` 的 `match`、`skip`），不理預告、提示和別題消息。
2. 下載新引擎（`fetch_cmd`）。公告常比檔案早，抓到的還是舊檔就等 5 分鐘再抓，最多 4 次。
3. AI 在隔離環境讀新規則、改寫 bot，最多 40 分鐘。
4. 工具用新引擎讓新舊兩版打同一批對手。明顯比較強才算過關，沒過就把結果告訴 AI 再試，最多 3 次。
5. 過關後自動上傳（失敗隔 10 分鐘再試）。
6. AI 三次都失敗也不叫人。`night.from` 到 `night.to` 之間什麼都不響，結果和沒解決的事到早上一起響。
7. 之後每多 `min_new` 支新公開的對手，AI 就再改進一輪，打得贏目前版本才換。沒找到更好的就安靜跳過。

**第 7 步不能省。** 改版當下只有舊規則的 bot 可以練習，第一版很快就會過時。抓對手 bot 的排程也要整晚開著
（這個工具不含抓取程式，因為每個平台不同）。

## 保險

| 保險 | 內容 |
|---|---|
| 上傳開關 | 範例設定是開的。開賽時先確認規則允許程式上傳、隊伍也同意；不允許就把 `auto_upload` 改成 `false`，過關的版本留到早上由人上傳。臨時要停下 `pause`，恢復用 `resume` |
| 沒過關不上傳 | 檔案、引擎或規則在評選後有變動，那次評選就作廢 |
| 每天上限 | 24 小時內最多上傳 `max_uploads_per_day` 次 |
| AI 被隔離 | 看不到 Windows 磁碟和家目錄裡的其他資料，也不能上傳。它仍可連網（AI 本身需要），`agent_rw` 列出的路徑它讀寫得到。工作區要放在 `/mnt` 或家目錄底下，其他 Linux 路徑它看得到 |
| AI 的登入 | 它讀得到自己的登入檔，題目裡的惡意文字理論上能讓它把登入送出去。`agent_rw` 只列登入檔，不要列整個 `~/.claude`：裡面的 hooks 會在沙盒外執行 |
| 啟動就檢查 | 資料來源、引擎、AI（在隔離環境裡試）、上傳登入（開自動上傳時）有一項不通，當場響 |

## 開賽時做一次

1. 在 Kali 登入 Claude Code（`claude auth login`），確認額度夠用整晚。登入會過期。
2. 複製 `config.example.json` 成 `config.json`，填大寫的欄位。憑證放 `ctfd.env` 或環境變數，不要寫進設定檔。
   `headers_from_env` 的變數要在 Kali 裡看得到：在 PowerShell 設好後把名稱加進 `$env:WSLENV`。
3. 寫上傳程式（`upload_cmd`）：成功回傳 0；`--check` 只檢查登入還有效。
4. 把 `night` 設成全隊睡覺的時段。白天的警報只從這台電腦的喇叭發出。
5. 在工作區根目錄、一個不會關的終端機執行：

   ```powershell
   .\tools\koh-night\night.ps1 -Config tools/koh-night/config.json
   ```

   它會先檢查一輪。看到 `BAD` 就修好重跑。

Discord 不能用程式讀（`chat-export` 來源要自己匯出文字），改版要靠規則頁、CTFd 公告或附件的變化來發現。

## 其他指令

前面都加 `.\kali.ps1 python3 -I tools/koh-night/koh_night.py -c tools/koh-night/config.json`。

| 指令 | 用途 |
|---|---|
| `status` | 現在狀況、最近上傳、還沒確認的警報 |
| `ack` | 停止響鈴 |
| `check` | 重做啟動檢查 |
| `test-alarm` | 試響一次（`night.ps1` 要在跑，下一輪檢查時響） |
| `gate 新版 舊版` | 手動評選。`PASS` 可以上；`FAIL` 沒有明顯變強；`NO-SIGNAL` 是這批對手分不出高下 |
| `deploy 新版` | 上傳過關的版本 |
| `pause`／`resume` | 停止／恢復自動上傳 |

AI 的紀錄和每版 bot 在 `state/jobs/`。

用上一場的公告試 `match` 和 `live` 有沒有漏掉或誤判（格式見 `replay.py`）：

```powershell
.\kali.ps1 python3 -I tools/koh-night/replay.py tools/koh-night/config.json docs/last-announcements.txt
```

## 用的時候記得

- **看名次，不要看勝率。** 平台常配實力相近的對手，勝率總在五成上下。
- **對手池要包含和自己名次相近的 bot。** 只跟前幾名打會全輸，分不出哪一版比較好。
- 過關只代表比目前的 bot 強，不代表名次會好。
- 模型的安全機制可能中途拒絕；那件事會留到早上。
- 電腦斷電、斷網或程式壞掉就停擺，夜裡不會有任何通知，早上看終端機和 `status`。
- 開賽前實測：白天電腦會響、接得上當年的網站、上傳程式能用。

測試（不連網，假引擎、假 AI）：在 sec-range-kit 裡用 Kali 跑 `python3 -m unittest tests.test_ctf_koh_night`。
