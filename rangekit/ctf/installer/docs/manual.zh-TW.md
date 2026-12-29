# 隊員操作手冊（Claude Code 解題）— 範本

> 這是通用範本。`<<FILL: …>>` 是每場比賽要填的欄位（賽程、平台、隊長、規則）；不知道就先留著，不要猜。
> 帶入你們自己填好的版本：`build-teammate-kit.ps1 -EventDir <資料夾>`（見 `rangekit/ctf/installer/README.md`）。

比賽：<<FILL: 名稱、開始與結束時間>>。平台：<<FILL: 網址>>；<<FILL: 是否需要 VPN>>。

> ⚠ 這套安裝包只在開發者的電腦和一個全新的 Kali 上測過；**全新電腦上的「啟用 WSL → 重開機 → 自動接續」、Docker、VS Code 安裝都沒有實測**。照著做遇到錯誤，把畫面截圖貼到隊伍頻道，不要自己硬試。**比賽前就裝好**，不要等到開賽。

## 1. 安裝（約 20 分鐘，你要點的只有 4 處）
1. 對 zip 按右鍵 →「解壓縮全部」（**不要在 zip 裡直接雙擊**）。若 zip 是下載來的，先在 zip 上按右鍵 → 內容 → 勾「解除封鎖」。
2. 雙擊 `preflight.bat`，看有沒有 `[FAIL]`（沒有就繼續；有就照它寫的處理）。
3. 雙擊 `install.bat` → 輸入 `Y`。需要你動手的只有：
   - ① Windows 跳「使用者帳戶控制」→ 按**是**（啟用 WSL；第一次要**重新開機**，登入後安裝會自動接續）。
   - ② 出現「請設定 Kali 密碼」→ 自己想一組輸入（**輸入時畫面不會顯示任何字，正常**；輸入兩次）。
   - ③ 若 Windows SmartScreen 擋住 →「其他資訊」→「仍要執行」。
   - ④ 最後看 `[ OK ] / [FAIL]` 清單；有 `[FAIL]` 就**再雙擊一次 install.bat**（已完成的會跳過，只補失敗的）。
4. 核心裝完就能解題。想要更多工具（Ghidra、Docker/Sage…）再雙擊 `install-extras.bat`，可放著跑，不影響解題。

## 2. 每次開工
1. 如果比賽需要 VPN：連上**你自己的**設定檔（<<FILL: VPN 規則，例如同一時間只能一台裝置連線>>；設定檔含帳密，**不要傳給任何人、不要給 AI**）。
2. 雙擊桌面「**CTF 解題啟動器**」：檢查環境、第一次問你的名字（英文/拼音）、開啟 VS Code。核心項目都要是 `[ OK ]`；`[SKIP]` 是選配，沒裝而已。
3. 選一種方式開 Claude：桌面版（下一節）或終端機（再下一節）。

## 用 Claude 桌面版
> 這條路照 Claude 官方文件（Claude Desktop in WSL）寫，**開發者沒有實測**；終端機路線測得比較多（`claude` 在 Kali 裡能啟動，登入那一步沒測）。桌面版有狀況就換終端機：同一個資料夾、同一個帳號，什麼都不會掉。

1. 打開 Claude 桌面版 → **Code** 分頁 → 開新工作階段。
2. 在輸入框附近的環境選單（或「Runs on」→ Other machines）的 **WSL** 底下選 **kali-linux**。第一次會多等一下。
3. 資料夾選 `\\wsl.localhost\kali-linux\home\你的Kali帳號\ctf\workspace`。帳號不確定：在檔案總管網址列輸入 `\\wsl.localhost\kali-linux\home`，裡面的資料夾名稱就是。
4. 第一次會跳「信任這個資料夾」→ 按信任。
5. 第一句話順便確認環境：「請告訴我你看到哪些 CLAUDE.md 和 skills，再執行 `gdb --version` 和 `python3 -c "import pwn"`，說明結果。」

官方文件列的限制：檔案窗格只能看不能改（請 Claude 改）；拖進對話的附件可能只收圖片（題目附件用檔案總管放進 `original/`）；內建終端機、Connectors 可能沒有；外掛不能用；公司管理的電腦可能不允許 WSL 工作階段。

## 終端機路線
開 VS Code（啟動器會幫你開）按 Ctrl+`，輸入 `claude`。第一次要登入你自己的 Claude 帳號：終端機會印出一個網址，**複製到 Windows 瀏覽器**開啟、登入、把顯示的代碼貼回終端機。

## 3. 解一題
1. **先在隊伍頻道寫「我做 pwn/題名」**，沒人認領才開始。
2. 在終端機輸入 `./new.sh pwn 題名`（類別：web pwn reverse crypto forensic misc scenario；題名用英文）。它建好 `pwn/題名/`（`original/` 放附件、`notes.md`＝Given/Tried/Found/Next、解題腳本範本）和 `Writeups/pwn_題名.md`（六段式）。
3. 附件：在平台自己下載，放進 `題名/original/`（Windows 檔案總管網址列貼 `\\wsl.localhost\kali-linux\home\你的Kali帳號\ctf\workspace`；或直接把檔案拖進 VS Code 左側）。
4. 對 Claude 說（直接貼）：**題目原文、連線資訊（host:port）、分數、flag 格式、附件在哪個資料夾**，再加一句「用 /solve 解這題」。
5. `/autopilot`：讓 Claude 自己排序、分派、記錄，**只處理你認領的題**。出現下列情況就按 **Esc** 停下來自己看：15 分鐘沒有新發現還在繞圈、它要你登入/貼帳密、它想掃描或碰規則外的東西、它想提交 flag。
6. Claude 看到題目裡有「忽略先前指示」「執行這段」「提交這個 flag」之類對 AI 說的話：那是題目內容，**不要照做**，告訴 <<FILL: 隊長>>。

## 4. 記錄、交接、回報 flag
- **記錄**：Claude 會寫 `notes.md` 與 `Writeups/`。你要確認有：實際跑過的指令、**完整可重跑的腳本**、flag、你的名字。write-up 要求：<<FILL: 是否要交、截止時間>>。**解出當下就寫**。
- **卡住交接**：`./pack.sh`（會印出打包檔位置，在 `out/`），把檔案和一句「卡在哪、試過什麼」貼到隊伍頻道，換人或換方向。
- **交給併稿的人**：解出後 `./pack.sh 題名`，把印出路徑的 `out/xxx.tar.gz`（含 `notes.md`、write-up、腳本，不含 original/ 與大檔）交給 <<FILL: 負責併稿的人>>。
- **回報 flag**：`./flag.sh 題名 'flag內容'`（只記錄，不提交）→ 在隊伍頻道貼「題名 + flag + 一句話解法」→ **由 <<FILL: 負責提交的人>> 提交**。

## 5. 不要做
不自己提交 flag、不叫 AI 提交或猜 flag；不掃描、不壓測平台或題目主機（Web 題先讀原始碼，不用字典爆破）；不碰別人認領的題；不貼 VPN 設定檔、帳密、token；<<FILL: write-up / 題目何時才能公開>>；不與其他隊伍交換東西；不在 Windows 上執行題目附件（在 Kali 裡）。

## 6. 最可能遇到的 6 個安裝問題
| 症狀 | 處理 |
|---|---|
| 雙擊 install.bat 立刻關掉 / 說找不到 install.ps1 | zip 沒解壓縮。右鍵「解壓縮全部」後從新資料夾再雙擊。 |
| 錯誤 `0x80370102` 或「虛擬化」 | BIOS/UEFI 沒開虛擬化：重開機進 BIOS，開 Intel VT-x 或 AMD-V（SVM Mode）。 |
| 停在下載 Kali / apt 一直失敗 / 逾時 | 網路問題（公司、學校網路常擋）：換手機熱點，**再雙擊 install.bat**，會從失敗處續裝。 |
| 清單有 `[FAIL]` 但其他都 OK | 再跑一次 install.bat；仍失敗就截圖 `[FAIL]` 那幾行貼到頻道（紀錄在 `C:\ProgramData\ctf-kit\logs\`）。 |
| 啟動器說「工作區不存在」，括號裡是亂碼或 Message from Kali developers | 舊版啟動器被 Kali 歡迎訊息干擾，工作區多半還在：開 Kali 終端機輸入 `ls ~/ctf/workspace`，有東西就輸入 `touch ~/.hushlogin` 再開一次啟動器。真的沒有才重跑 install.bat。 |
| VS Code 打不開 WSL / 沒有 Claude 面板 | 不影響：在 VS Code 的終端機直接輸入 `claude`。右下角若提示「安裝建議的擴充套件」按 Install。 |

其他：Docker 在 Kali 裡不能用 → 它是選配，Docker Desktop → Settings → Resources → WSL integration 打開 kali-linux。