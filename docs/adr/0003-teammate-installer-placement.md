# [ADR-0003] 隊員安裝包放在 rangekit/ctf/installer，技能與範本只留一份

* **狀態 (Status)**: 提議中 (Proposed)，待維護者確認
* **決策日期 (Date)**: 2026-12-18
* **參與者 (Deciders)**: AI 代理人（草擬）、維護者（待確認）
* **相關 issue / PR**: PR #14（解題代理人與唯讀 ctfd.py）、本 PR（隊員安裝包）

---

## 1. 背景與核心痛點 (Context & Problem Statement)

隊員要在自己的 Windows 電腦上從零裝好 WSL2 + Kali、Claude Code 與工作區，而且新手要能照手冊解出第一題。這套東西原本是 kit 之外的獨立安裝包，帶著一份自己的 `ctf-*` 技能、write-up 範本、筆記格式與規則文字。兩份拷貝會各自演進，kit 的修正不會到隊員手上；安裝包也含賽事專屬內容（日期、平台、VPN、隊伍規則），不能進公開 repo。

---

## 2. 決策考量與負面邊界 (Decision Drivers & Constraints)

* 🛑 **負面約束紅線**：
  - 公開 repo 不得含賽事專屬或個人資料（日期、平台網址、隊伍、使用者名稱、本機絕對路徑、憑證、VPN 材料）。
  - 不得有第二份技能、write-up 範本、筆記格式；第三方內容保留授權與出處。
  - 任何工具都不得提交 flag。
  - 不得依賴本 repo 以外的任何目錄或腳本。
  - 安裝程式預設不得修改 Windows 網路設定（防火牆、埠轉發）。
* 🎯 **驗收標準**：
  - 一條指令建出可重現的 zip（可選擇帶入 repo 外的賽事資料夾），並做秘密／個人路徑掃描，命中就不輸出。
  - 新人只靠這個 repo 就能安裝、啟動、開第一題。
  - 與既有 `eof-teammate-kit.zip` 的差異逐項說明。

---

## 3. 備選方案優缺點評估 (Considered Options)

### 方案 A: 安裝包留在 repo 外，kit 只連結
* 👍 零搬遷成本。
* 👎 兩份技能與範本繼續分岔；「單一來源」目標落空；公開 repo 無法驗證安裝包。

### 方案 B: 整包搬進 repo，賽事內容留在 repo 外，技能與範本建置時從 kit 取用（本 PR 採用）
* **概念**: `rangekit/ctf/installer/` 放 Windows／Kali 安裝程式、Kali 端工作區來源與通用範本；`build-teammate-kit.ps1` 在建置時複製 `skills/ctf-*`、`ctf-scenario`、`ctfd.py`、write-up 範本、`BOARD.md`、速查與腳本範本；賽事資料夾由 `-EventDir` 帶入。
* 👍 每種內容只有一份；賽事資料不會被提交；建置可重現、可掃描。
* 👎 Kali 端與 Windows 端工作區的腳本不同（`new.sh` 對 `new-challenge.ps1`），兩者要保持格式一致。

### 方案 C: 把安裝包的 Kali 套件清單與 `ctf_setup.sh` 完全合併
* 👍 只剩一份套件清單。
* 👎 架構不同：`ctf_setup.sh` 是使用者層、依類別、可重複；安裝包核心層是 root 執行、分步驟、可續跑、含狀態檔。硬合併會同時弄壞兩邊。

---

## 4. 最終決策結果與妥協代價 (Decision Outcome & Trade-offs)

### 選擇方案
**選定：方案 B。**

### 決策理由 (Why this option?)
1. 符合所有紅線；技能、write-up 範本、筆記格式、`ctfd.py`、`BOARD.md` 都只有 kit 這一份。
2. 賽事專屬文件（手冊、隊伍規則、比賽資訊）變成帶 `<<FILL: …>>` 欄位的通用範本，真實版本放 repo 外、建置時注入。

### 妥協代價與負面影響 (Consequences & Tech Debt Accepted)
* ⚠️ **已統一**：`skills/ctf-*`（含 LICENSE）、`ctf-scenario`、唯讀 `ctfd.py`、write-up 六段範本、`BOARD.md`、速查與腳本範本、flag 只記錄不提交。
* ⚠️ **留待之後**：(1) Kali 核心層與 `ctf_setup.sh` 的套件清單未合併（見方案 C）；(2) Kali 端 `solve`／`autopilot`／`ctf-solver` 是 Kali 原生版本（kit 版本呼叫 `kali.ps1`、`new-challenge.ps1`），日後可把 kit 版本改成與平台無關後再合一；(3) `ctf-writeup` 採用 kit 原版（英文），不再保留隊伍專用的中文改寫版；(4) kit 的 Windows 端工作區仍帶 `ctf-misc/ctfd-navigation.md`，只有安裝包建置時移除。
* ⚠️ **刻意捨棄**：Windows 埠轉發（`portfwd`）——需要 UAC 並改防火牆／port proxy，預設安裝不該做。
* 🛡️ **緩解**：`tests/test_ctf_installer.py` 檢查安裝包不含賽事資料、腳本可解析、flag 不會被提交、建置掃描會擋下測試用的假秘密。