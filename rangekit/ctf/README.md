# rangekit.ctf

Jeopardy CTF kit: install the toolchain, then solve with the cheat sheets and templates.
Categories: Reverse, Web, Pwn, Crypto, Misc, Forensic, plus the OSINT tools that scenario challenges use.

## Before the event

Work through [CHECKLIST.zh-TW.md](CHECKLIST.zh-TW.md) on every laptop (network adapter, accounts that
must not need a phone, toolchain, snapshot, roles).

Two checks for a Claude Code laptop, both run from the solving folder (standard library only, nothing is sent).
If the kit is somewhere else (`-Kit`), use its path, which the end of `START.md` shows, in place of `sec-range-kit`:

| Question | Command |
|---|---|
| Does headless IDA really open and decompile a binary? | `python sec-range-kit/rangekit/ctf/helpers/idalib_check.py` ([source](helpers/idalib_check.py)) |
| What fills a session before its first answer, and what can be switched off? | `python sec-range-kit/rangekit/ctf/helpers/startup_cost.py` ([source](helpers/startup_cost.py)) |

The second one reads the newest saved session of that folder and prints sizes and names only, so start a session
there and get one answer first. Its split is an estimate, and it depends on an undocumented transcript format.

## Solving folder on the event laptop

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File rangekit\ctf\setup\ctf_workspace.ps1 -Workspace C:\Users\<you>\Downloads\Sec
```

For a team that runs more than one agent, add `-MultiAgent`: it also writes `AGENTS.md` (rules for agents other than Claude Code), `dispatch\` (work-order templates), and blank `BOARD.md` and `HANDOVER.md`. A rerun refreshes `AGENTS.md` and the templates only; `BOARD.md`, `HANDOVER.md` and your orders are never overwritten.

```text
Sec\
├── START.md            one table: category -> folder, first move, tools, template
├── new-challenge.ps1   .\new-challenge.ps1 pwn babyrop  ->  pwn\babyrop\ with notes.md + template
├── CLAUDE.md           the layout and rules, for Claude Code
├── tools\ctfd.py       read-only CTFd helper (list, show, fetch attachments, solves; cannot submit; token in your own ctfd.env)
├── sage.ps1            .\sage.ps1 solve.sage  ->  SageMath in Docker, on the current folder
├── tools\koh-night\    King of the Hill night watch: rule changes, AI-rewritten bots, silent at night (its own README)
├── .claude\skills\     the ctf-* skills, loaded by Claude Code started in Sec\
├── cheatsheets\        every sheet, starting with 00-triage.md
├── reverse\ web\ pwn\ crypto\ misc\ forensic\ scenario\
│                       each with _cheatsheet.md, and _*.py templates for web, pwn, crypto
└── sec-range-kit\      the kit itself
```

Rerunning refreshes the kit, skills, START.md, CLAUDE.md, the helpers, sheets and templates; challenge folders,
.mcp.json and `CLAUDE.local.md` (put your own notes for Claude Code there) are never overwritten. `-Branch` picks another branch of the kit;
`-DryRun` previews. Each challenge's `notes.md` uses one format (Given / Tried / Found / Next,
status, flag) so a teammate or Claude Code can take over.

In Claude Code, `/solve` runs the flow for one challenge (folder, triage, category skill, notes, write-up) and stops at "flag found, reported to you": no skill, agent or tool in the kit submits flags. With `-MultiAgent`, `/autopilot` is a dispatcher session that keeps `BOARD.md` and hands challenges to the `ctf-solver` agent. `ctf-scenario` (story-style challenges) is by star2643, see its `NOTICE.md`.

The repository's own `skills/` folder is not loaded by Claude Code automatically: it looks in
`.claude/skills/` under the folder it was started in and under your user profile.

## Install

| Where | Command |
|---|---|
| Ubuntu / Debian / Kali, in a VM or WSL2 | `bash rangekit/ctf/setup/ctf_setup.sh --with-wordlists --with-pwndbg` |
| Some categories only | `bash rangekit/ctf/setup/ctf_setup.sh --only pwn,crypto` |
| Preview | `bash rangekit/ctf/setup/ctf_setup.sh --dry-run` |
| Windows host (GUI tools) | `powershell -NoProfile -ExecutionPolicy Bypass -File rangekit\ctf\setup\ctf_windows_gui.ps1` |

- Linux: apt packages in one batch per category (a name the distribution lacks is skipped and listed at the end), Python
  tools in `~/ctf-venv` (`source ~/ctf-venv/bin/activate`), Ruby gems with `--user-install`, git checkouts
  in `~/ctf-tools`. Rerunning skips what is installed; exit 3 means something did not install.
- Windows: Git, Python, Java 21, Burp Suite Community, Wireshark, 7-Zip, HxD and VS Code via winget;
  Ghidra, dnSpyEx and CyberChef (offline HTML) from their latest GitHub release into `%USERPROFILE%\ctf-tools`.

## During the event

| Need | File |
|---|---|
| First five minutes on any challenge | [cheatsheets/00-triage.md](cheatsheets/00-triage.md) |
| Remote hangs, drops or is out of reach from WSL | [cheatsheets/remote.md](cheatsheets/remote.md), relay: [helpers/tcp_relay.ps1](helpers/tcp_relay.ps1) |
| Category sheets | [reverse](cheatsheets/reverse.md), [pwn](cheatsheets/pwn.md), [crypto](cheatsheets/crypto.md), [web](cheatsheets/web.md), [forensic](cheatsheets/forensic.md), [misc](cheatsheets/misc.md) |
| Single sign-on, roles, wallet or shop challenges | [cheatsheets/web-identity.md](cheatsheets/web-identity.md) |
| Bots or line-ups ranked over many rounds | [cheatsheets/king-of-the-hill.md](cheatsheets/king-of-the-hill.md) |
| Pwn with a restricted read/write: gate table, heap leak, FSOP | [cheatsheets/pwn-restricted-primitives.md](cheatsheets/pwn-restricted-primitives.md) |
| Rules change while everyone sleeps | [workspace/tools/koh-night/](workspace/tools/koh-night/README.md) |
| pwntools exploit skeleton (local / GDB / REMOTE) | [templates/pwn_exploit.py](templates/pwn_exploit.py) |
| Run Lua 5.1 bytecode, permuted opcodes included (stdlib only) | [helpers/lua51vm.py](helpers/lua51vm.py) |
| RSA, XOR, CRT and root helpers (stdlib only, self-test) | [templates/crypto_helpers.py](templates/crypto_helpers.py) |
| requests session with Burp switch and flag finder | [templates/web_session.py](templates/web_session.py) |
| PyInstaller unpack and shuffled opcode recovery (runs nothing from the target) | [helpers/pyinst_remap.py](helpers/pyinst_remap.py) |
| Flask / Starlette session cookie key check (offline) | [helpers/session_key.py](helpers/session_key.py) |
| Run `jwt_tool` on Python 3.14 and later | [helpers/jwt_tool_py314.py](helpers/jwt_tool_py314.py) |
| Leak-free kernel privesc from a controlled call: find store-what-where / COP dispatcher / stack-pivot gadgets sourced from a controlled buffer (static scan of `objdump -d -M intel`) | [helpers/rdi_gadget_scan.py](helpers/rdi_gadget_scan.py) |
| Resumable parallel parameter sweep against a local simulator or server (stdlib only, self-test) | [templates/sweep.py](templates/sweep.py) |
| Team write-up as one PDF (overview, links, attack chains) | [cheatsheets/writeup.md](cheatsheets/writeup.md), [helpers/writeup_pdf.py](helpers/writeup_pdf.py), [templates/writeup/](templates/writeup/) |

With Claude Code, the `ctf-*` skills in `skills/` cover each category's techniques; point it at the
challenge folder and ask for a script that prints the flag, then run and check it yourself.

Forensic challenges can also use the DFIR parsers in `rangekit/dfir/` and the Windows collectors in
`rangekit/vm/collect/`.

## Teammate installer (Windows -> WSL2 + Kali + Claude Code)

[installer/](installer/README.md) turns a plain Windows PC into a solving machine for someone who has never set one up:
`preflight.bat` checks the PC, `install.bat` installs WSL2 + Kali, the core tools, Claude Code and a ready workspace in
10-20 minutes (resumable, idempotent), `install-extras.bat` adds the heavy optional tools. A beginner follows
[installer/docs/manual.zh-TW.md](installer/docs/manual.zh-TW.md) (a generic template with `<<FILL: ...>>` fields) to install,
start, claim a challenge, run `./new.sh`, ask for `/solve` and record a flag (`./flag.sh` only records; a person submits).

Build the zip for your team with one command; an event's own manual, rules and info page are injected from a folder
outside the repository, and the build scans for secrets and personal paths before it writes anything:

```powershell
powershell -ExecutionPolicy Bypass -File rangekit\ctf\installer\build-teammate-kit.ps1 [-EventDir <folder outside the repo>]
```

Never tested on a fresh PC: enabling WSL + reboot + resume, Docker Desktop and VS Code installation, the Claude Code
extension inside WSL, the full optional tier. The list is in [installer/README.md](installer/README.md#not-verified-on-a-fresh-pc).
