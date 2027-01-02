# START HERE

## 怎麼開始（先看這裡）

**一兩題：用 `/solve`，一題開一個工作階段**

1. 在這個資料夾開新的工作階段。
2. 打 `/solve`，後面貼上：題目敘述、檔案路徑或連線位址、flag 格式。
3. Claude 會建資料夾、判斷類型、解題並寫 `notes.md`。15 分鐘沒有新發現就停下來回報。
4. 找到 flag 時，Claude 會告訴你並寫好 write-up。**flag 由你提交**，再回覆它「通過」或「沒過」。

**同時有很多題：用 `/autopilot`，只開一個調度工作階段**（建立工作區時要加 `-MultiAgent`）

1. 打 `/autopilot`，貼上題目清單和附件路徑。
2. 它會排順序、更新 `BOARD.md`，把 pwn、reverse、web、forensic 題派給 `ctf-solver` 工人，最多同時 3 題。
3. crypto 和 misc 題會寫成 `dispatch\` 裡的工作單，由你交給其他 AI；沒有其他 AI 時，就各開一個 `/solve`。
4. scenario 題，以及需要用瀏覽器或 Burp 的 web 題，各開一個 `/solve`。工人沒有瀏覽器和 Burp，也不能上網搜尋。
5. flag 一樣由你提交。

**你要自己做的事**

| 情況 | 你要做什麼 |
|---|---|
| reverse／pwn | 先照 `MCP_SETUP.zh-TW.md` 設定一次無頭 IDA，之後不用開 IDA 視窗 |
| web 需要攔截請求 | 先打開 Burp；送請求時由你在 Burp 按同意 |
| 可疑郵件、惡意網站或惡意程式 | 照主辦方規定，只在隔離的虛擬機裡打開 |
| 登入、驗證碼、提交 flag | 都由你操作 |

剛改過 `.mcp.json` 或 `CLAUDE.md` 時，要開新的工作階段才會生效。

## Folders and first moves

New challenge: `.\new-challenge.ps1 <category> <name>` (PowerShell in this folder) creates
`<category>\<name>\` with `notes.md` and the category template, then opens it.
Every category folder starts with `_cheatsheet.md` (and `_*.py` templates where they exist).

| Category | First move | Main tools | Template |
|---|---|---|---|
| [reverse](reverse/_cheatsheet.md) | `file`, `strings`, `ltrace` | Ghidra/IDA, dnSpyEx (.NET), jadx (APK), pyinstxtractor + pycdc (Python exe), gdb + pwndbg, z3 | - |
| [web](web/_cheatsheet.md) | read source and JS, `ffuf`, Burp proxy | Burp Suite, sqlmap, ffuf, flask-unsign, jwt_tool, git-dumper | `_web_session.py` |
| [pwn](pwn/_cheatsheet.md) | `checksec`, find the offset with `cyclic` | pwntools, gdb + pwndbg, ROPgadget, one_gadget, libc-database | `_pwn_exploit.py` |
| [crypto](crypto/_cheatsheet.md) | identify the scheme and the weak parameter | crypto_helpers, z3, SageMath, CyberChef | `_crypto_helpers.py` |
| [misc](misc/_cheatsheet.md) | CyberChef Magic, `file`, `binwalk` | CyberChef, zbarimg, bkcrack, pwntools for services | - |
| [forensic](forensic/_cheatsheet.md) | `file`, `exiftool`, `binwalk -e` | Wireshark/tshark, Volatility 3, zsteg, steghide + stegseek, foremost | - |
| [scenario](scenario/_cheatsheet.md) | read the story, list the artifacts | as forensic, plus the DFIR parsers in the kit's `rangekit\dfir` | - |

Solved: fill in `Writeups\<category>_<name>.md` (created with the challenge) at once: real commands, the script, evidence, flag.
No new finding for 15 minutes: write what you tried in `notes.md`, tell the team, switch.

## Where each tool runs (one rule, no duplicates)

| Tool | Runs on | How a person uses it | How Claude Code uses it |
|---|---|---|---|
| IDA Pro | Windows host (the installed copy) | GUI | headless `idalib` MCP once it is in `.mcp.json` (`MCP_SETUP.zh-TW.md`): starts by itself, no IDA window needed (max 4 databases) |
| Burp Suite | Windows host (the installed copy) | GUI, proxy 127.0.0.1:8080 | Burp MCP at `http://127.0.0.1:9876/mcp`, only while the user has Burp open (asks before sending requests) |
| Ghidra, dnSpyEx, jadx-gui, Wireshark, HxD, CyberChef | Windows host | GUI | not directly: paste the result, or use the Kali CLI equivalent |
| pwntools, gdb/pwndbg, checksec, ROPgadget, binwalk, volatility, tshark, sqlmap, hashcat, z3, bkcrack, pycdc, stegseek, ... | Kali (WSL2 first, VM as backup) | `.\kali.ps1 <command>` | `.\kali.ps1 <command>` from the challenge folder |
| Python helpers in this folder (`*_helpers.py`, templates) | Kali | `.\kali.ps1 python3 x.py` | same |

- Do not use Kali's copies of Ghidra or Burp; the host has them.
- `kali.ps1` runs in the Linux path of the current folder with `~/ctf-venv` active. `-Vm` uses the Kali VM over SSH
  (set `CTF_KALI_SSH=user@host` and `CTF_KALI_SHARE=<workspace path in the VM>`).
- Script tools are cloned in `~/ctf-tools` (`python3 ~/ctf-tools/jwt_tool/jwt_tool.py`, `~/ctf-tools/pyinstxtractor/pyinstxtractor.py`,
  `~/ctf-tools/libc-database/find`); pycdc and bkcrack are in `~/.local/bin`.
- pwn binaries: copy into the Kali home before running (`/mnt/c` has no exec bits and is slow).

## With Claude Code

Start it in this folder (`claude`); it reads `CLAUDE.md`, the `ctf-*` skills in `.claude\skills` and the MCP servers in `.mcp.json`
(approve them on first use; `claude mcp list` shows what is connected).
Then use `/solve` for one challenge or `/autopilot` for many, as described at the top.
