# 讓 Claude Code 直接使用 IDA Pro 與 Burp（MCP）

目標：解 reverse／pwn 時 Claude Code 能讀 IDA 的反編譯結果，解 web 時能讀 Burp 的請求紀錄、經 Burp 送請求。
**IDA 用無頭模式，不用開視窗；Burp 要由你先打開。**
**賽前接通並測過才算數；比賽中接不起來就不要硬修，改回「你操作 GUI、把結果貼給 Claude Code」。**

## 一、IDA：預設用無頭模式（idalib）

需要 IDA Pro 9 附的 idalib。Claude Code 會自己啟動它，**不用開 IDA 視窗**。

1. 在 `.mcp.json` 的 `mcpServers` 加上這段，路徑換成你電腦上 `idalib-mcp.exe` 的位置：

   ```json
   "idalib": {
     "command": "C:\\<IDA 安裝資料夾>\\.conda\\Scripts\\idalib-mcp.exe",
     "args": ["--stdio", "--max-workers", "4"]
   }
   ```

2. 開新的工作階段，第一次詢問時允許這個 MCP server。已經開著的工作階段讀不到新設定。
3. 驗證：在這個資料夾執行下面這行，最後出現 `PASS` 才算可用。它用和 Claude Code 相同的方式啟動 idalib，開一個執行檔副本並反編譯，不會動到題目檔案。

   ```powershell
   python sec-range-kit/rangekit/ctf/helpers/idalib_check.py
   ```

   kit 放在別處時，把 `sec-range-kit` 換成 `START.md` 最後寫的 kit 路徑。

   再開新的工作階段，請 Claude「用 idalib 開這個執行檔的副本，列出函式並反編譯 main」，確認工作階段也讀得到。

使用規則（參數名稱以你安裝的版本為準）：

- 開啟：`idb_open(input_path=<二進位檔副本的完整路徑>, preferred_session_id="<類別>-<題名>")`；之後**每個工具都要帶** `database="<類別>-<題名>"`；結束用 `idb_close(database=..., save=True)`。
- IDA 會把 `.i64` 寫在輸入檔旁邊，所以**開題目資料夾裡的副本**，不要開 `original\` 裡的檔案。
- `decompile(addr="0x...")` 接受位址或既有的名稱；`start` 不一定存在，先用 `list_funcs` / `lookup_funcs`。`imports` 要帶 `count` 與 `offset`，`xrefs_to(addrs=...)`。
- 每個資料庫是獨立的 worker 行程，數量有上限（實測 4 個）；名稱要帶類別（例如 `reverse-<題名>`），避免不同類別的同名題目互撞。
- 除錯工具預設不顯示，GUI 插件另外提供（`http://127.0.0.1:13337/mcp?ext=dbg`）。
- IDA 是共用資源：多個代理人同時用時，先在 `BOARD.md` 寫明誰能開、最多幾個。

### 備用：開 IDA 視窗的插件（mrexodia/ida-pro-mcp）

無頭 IDA 不能用，或需要在 IDA 視窗裡一起看時才裝。

需求（官方 README）：IDA Pro **8.3 以上**（建議 9），**IDA Free 不支援**；IDA 使用的 Python 需 **3.11 以上**（用 IDA 附的 `idapyswitch` 切換）。

1. 安裝 IDA 端插件（用 IDA 所用的那個 Python 的 pip）：

   ```powershell
   pip install https://github.com/mrexodia/ida-pro-mcp/archive/refs/heads/main.zip
   ```

   ```powershell
   ida-pro-mcp --install
   ```

   完成後**完全關閉再重開 IDA**。

2. 讓 Claude Code 認得它（官方給 Claude Code 的方式）：

   ```powershell
   claude plugin marketplace add mrexodia/claude-marketplace
   ```

   ```powershell
   claude plugin install ida-pro-mcp@mrexodia
   ```

3. 驗證：在 IDA 開一個執行檔、等分析完成並啟動插件（啟動方式以官方 README 為準，README 未寫明選單位置），再到這個資料夾啟動 `claude`，請它「列出這個 binary 的函式並反編譯 main」。

備註：作者在 README 建議改用 Hex-Rays 官方的 IDA MCP（https://github.com/HexRaysSA/ida-mcp），且 GUI 插件日後會淘汰。上面的方式接不起來時再試官方版。

## 二、Burp MCP（PortSwigger 官方 mcp-server）

1. 取得擴充套件，二選一：
   - Burp 的 **Extensions → BApp Store** 搜尋「MCP Server」，有就直接安裝（README 未說明是否已上架）。
   - 自己編譯（需要 Java；`ctf_windows_gui.ps1` 已裝 Temurin 21）：

     ```powershell
     git clone https://github.com/PortSwigger/mcp-server $env:USERPROFILE\ctf-tools\burp-mcp
     ```

     ```powershell
     cd $env:USERPROFILE\ctf-tools\burp-mcp; .\gradlew.bat embedProxyJar
     ```

     在 Burp 的 **Extensions → Add**，Extension type 選 **Java**，選 `build\libs\burp-mcp-all.jar`。
2. Burp 出現 **MCP** 分頁：勾 **Enabled**。保留「送請求前詢問」的預設；**不要**開「Enable tools that can edit your config」。
3. 預設監聽 `http://127.0.0.1:9876`（`/mcp`）。這個資料夾的 `.mcp.json` 已寫好這個位址，名稱 `burp`。
4. 驗證：在這個資料夾啟動 `claude`，第一次會詢問是否允許專案的 MCP server（選允許），再執行：

   ```powershell
   claude mcp list
   ```

   `burp` 顯示已連線後，請它「列出 Burp proxy history 最近 5 筆」。

README 未說明 Burp **Community** 版能否使用；用 Community 的話賽前務必實測。

## 三、驗收

- [ ] 看得到 `idalib`；Burp 開著時也看得到 `burp` 已連線。終端機有 `claude` 指令時用 `claude mcp list` 看；只用桌面版時，直接在新的工作階段問 Claude「idalib 和 burp 的工具能用嗎」。
- [ ] 沒有開 IDA 視窗時，Claude Code 能反編譯一個執行檔副本的 `main`。
- [ ] Claude Code 能讀 Burp proxy history；要它送一個請求時，Burp 會跳出確認。
- [ ] 任一項失敗：記下來，比賽時直接用 GUI，不要在比賽中修。
