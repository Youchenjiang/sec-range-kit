# sec-range-kit

[Read in English](README.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/downloads/)

> 給靶場演練與 DFIR 競賽共用的實戰工具包，是 [sec-compendium](https://github.com/Youchenjiang/sec-compendium) 的姊妹專案：
>
> - **sec-compendium**：📚 教材（課程、讀書會、playbooks、試卷）
> - **sec-range-kit**：🛠️ 比賽當天 clone 下來就能用、經過實戰驗證的工具

## 從這裡開始

| 情境 | 入口 |
|---|---|
| 解題賽（Jeopardy CTF）：備妥筆電、建立解題資料夾 | [`rangekit/ctf/`](rangekit/ctf/README.md)，再照[檢查清單](rangekit/ctf/CHECKLIST.zh-TW.md)做 |
| 鑑識：E01、AD1、triage 收集包、auditd、可疑郵件 | [`rangekit/dfir/`](rangekit/dfir/README.md) |
| 操作 Windows 分析 VM：建置、蒐證、跑情境 | [`rangekit/vm/`](rangekit/vm/README.md) |
| 在隔離 VM 裡開可疑連結 | [`rangekit/vm/linklab/`](rangekit/vm/linklab/README.md) |
| 多人或多個 AI 處理同一個案例 | [`rangekit/collab/`](rangekit/collab/README.md) |
| 用 MCP 把工具接給 AI | [`rangekit/mcp/`](rangekit/mcp/README.md) |
| 給 AI 查的技術參考 | [`skills/`](skills/) |
| 修改並測試 CTF 安裝腳本 | [`rangekit/ctf/setup/`](rangekit/ctf/setup/README.md) |

## 目錄

```text
sec-range-kit/
├── rangekit/        # Python 套件（pip install -e ".[dfir]"）
│   ├── common/      # 共用的路徑安全檢查
│   ├── dfir/        # 證據解析與查詢（E01、ESE、AD1、auditd）
│   ├── vm/          # 分析 VM 操作（vmrun guest ops、建置與蒐證腳本）
│   ├── ctf/         # Jeopardy CTF：工具安裝、速查表、解題範本、賽前檢查清單
│   ├── collab/      # 團隊多 session 協作通訊
│   └── mcp/         # MCP bridge 與伺服器註冊表
├── skills/      # Agent skills（附上游來源與授權清單）
├── docs/        # 架構決策紀錄（ADR）
├── tools/       # 倉庫治理（commit lint、PR 工具、release 檢查）
└── tests/
```

## 工具包怎麼演進

每場比賽都讓工具包變強，而不是每場複製一份。

1. **賽前**：直接用 `main`，不為每場比賽開分支。
2. **賽中**：不修改工具包。題目、證據、筆記和 write-up 一律放在**倉庫外**該場比賽自己的資料夾。
3. **賽後**：把可重用的改進開 PR 合回 `main`（修 bug、新工具、更好的範本）；只對該場有效的臨時改法留在比賽資料夾。

比賽中值得教的內容，整理成教材放到 sec-compendium。

## 基本規則

- 不寫死主機名、帳號或絕對路徑；與機器相關的設定一律來自環境變數或 git-ignored 設定檔。
- 不把比賽證據、參賽者資料或憑證放進倉庫。
- 匯入的第三方 skills 在來源清單中保留上游授權與 commit。

## 開發

```bash
python scripts/install-hooks.py            # 安裝 commit-msg 與 pre-push hook
python -m unittest discover -s tests       # 執行測試
```

Commit 遵循 Conventional Commits；完整規則與允許的 scope 見 [AGENTS.md](AGENTS.md)。

## 授權

[MIT](LICENSE)。匯入的 skills 保留各自的上游授權。
