# CTF teammate installer

Rebuilds a CTF solving environment on a Windows machine for a teammate who has never set one up: WSL2 + Kali, a short essential toolset, Claude Code, a ready workspace (skills, sub-agent, `new.sh` / `flag.sh` / `pack.sh`, templates) and a desktop launcher. It is **tiered and resumable**.

| Tier | Entry point | What | Time |
|---|---|---|---|
| Preflight | `preflight.bat` | Windows build, virtualization, disk, RAM, network, winget, WSL/Kali/Docker/VS Code state; says what is missing and what to do | seconds |
| **Core** | `install.bat` | WSL2 + Kali, apt core list (`kali/apt-core.txt`), venv `~/ctf-venv` (pwntools, pycryptodome, z3, sympy, gmpy2), gdb + pwndbg, checksec, ROPgadget, one_gadget, patchelf, binwalk, sqlmap, ffuf, Claude Code CLI, workspace, VS Code, desktop launcher | 10-20 min |
| Optional | `install-extras.bat` | full apt list (`kali/apt-packages.txt`), pipx/gem/Go tools, HexStrike, Ghidra, .NET + ilspycmd, source-built tools, Docker Desktop, Sage + base images | 1 h+, can run later |

Every Kali step is idempotent (`/var/lib/ctf-install/<step>.done`), downloads are retried, and a failing step never stops the others. The run ends with an `[ OK ]` / `[FAIL]` / `[SKIP]` list and the log paths. The installer UI and the teammate manual are in Traditional Chinese (`manual.zh-TW.md`).

## Where this lives

`rangekit/ctf/installer/` is the single source for "install the environment + create the workspace + get a beginner started". It does not depend on any other repository. See `docs/adr/0003-teammate-installer-placement.md` for what is shared with the rest of the kit and what is not.

| Path | Role |
|---|---|
| `install.ps1`, `*.bat`, `windows/launch.ps1` | Windows side: preflight, WSL, VS Code, launcher |
| `kali/` | Kali side: root-run `setup-core.sh` / `setup-extras.sh`, `lib.sh` (step state, retry, fetch), package lists |
| `workspace/` | Source of the Kali-side workspace (scripts, templates, generic event docs) |
| `docs/manual.zh-TW.md` | Generic teammate manual with `<<FILL: ...>>` fields |
| `build-teammate-kit.ps1` | One-command build + secret scan |

Taken from the rest of the repository **at build time** (no second copy is stored here): the nine `skills/ctf-*` skills with their LICENSE files, `ctf-scenario`, `ctfd.py` (read-only) and `ctfd.env.example`, the write-up template, `BOARD.md`, the per-category cheat sheets and exploit templates.

## Build the teammate zip

```powershell
powershell -ExecutionPolicy Bypass -File rangekit\ctf\installer\build-teammate-kit.ps1
```

Output: `dist\ctf-teammate-kit.zip` (reproducible: same inputs give the same bytes). The build stages everything, **scans it for secrets, personal paths and key/VPN file types, and refuses to write the zip if anything matches**.

To ship an event's own manual, rules and info page, keep them in a folder **outside** the repository and pass it in:

```powershell
build-teammate-kit.ps1 -EventDir D:\ctf\myevent    # EVENT-INFO.md, TEAM-RULES.md, manual.zh-TW.md, forbidden.txt
```

`forbidden.txt` holds extra strings (for example a VPN peer name) that must never appear in the kit; the scan fails if they do. The build refuses an `-EventDir` inside the repository.

## Use (teammate)

1. Extract the zip (do not run from inside it). 2. `preflight.bat`, then `install.bat`. UAC appears only when WSL must be enabled (a reboot follows; the installer resumes after login). You enter a Kali password once. 3. `install-extras.bat` whenever convenient. 4. Desktop shortcut **CTF 解題啟動器** starts the environment check and opens VS Code (Remote-WSL) or a Kali terminal; `-PlatformUrl <url>` makes it send one HEAD request to confirm the VPN. 5. In the terminal run `claude`, then `./new.sh pwn <name>` and ask for `/solve`.

`install.ps1` parameters: `-PreflightOnly -ExtrasOnly -WithExtras -NoDocker -SkipVSCode -KaliUser -WorkspaceName -DistroName -PlatformUrl -SkipPassword -Resume -Yes`.

## Design notes

- The kit is copied to `C:\ProgramData\ctf-kit` (ASCII path) before Kali reads it, so user names or folders with spaces / non-ASCII characters do not break `/mnt/c/...`; `*.sh` / `*.txt` are forced to LF on copy.
- Runs as the normal user; elevation only for enabling WSL. No machine-wide execution-policy change.
- `wsl --install` is retried with `--web-download` and after `wsl --update`; common WSL error codes are translated into what to do.
- Kali rolling: missing package names are skipped, batch install falls back to one-by-one, a stale archive keyring is refreshed, a skewed WSL clock is repaired.
- Third-party scripts are downloaded to a file and checked before they run; pwndbg comes from a pinned release; the VS Code fallback installer must carry a valid Microsoft signature.
- No licensed software (IDA, Burp Pro) is bundled or installed.
- **Flags are never submitted by any tool.** `flag.sh` only records to `loot/flags.md`; the skills say a person submits.
- **Dropped on purpose:** the Windows reverse-shell port forwarding (`portfwd`). It needs a UAC prompt and changes Windows firewall / port-proxy settings, which a default install should not do. If a challenge needs a callback, the agent asks the player.

## Troubleshooting

Logs: `C:\ProgramData\ctf-kit\logs\install.log`, Kali `/var/log/ctf-install.log`, per-step `/tmp/ctf-step-<step>.log`. Force a Kali step again: delete `/var/lib/ctf-install/<step>.done` and re-run.

## Test a change

For people who change the installer. The unit tests parse the scripts and run the real build, but they never install
anything. To test an install, use a throwaway WSL distribution so your own `kali-linux` is left alone:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File rangekit\ctf\installer\build-teammate-kit.ps1
```

Extract `dist\ctf-teammate-kit.zip` into a folder whose path has spaces and non-ASCII characters, then run in that folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -DistroName ctfkit-test -KaliUser tester -WorkspaceName ws-test -SkipVSCode -NoDocker -SkipPassword -Yes
```

- The core tier takes several minutes and needs the network. It should end with `OK=9  FAIL=0`.
- Run the same command again: every Kali step except the last check should say `SKIP`.
- Then try the workspace inside the distribution: `./new.sh`, `./flag.sh`, `./pack.sh`, `./start.sh --core`.
- The install also writes to Windows. Remove all three when done: the distribution (`wsl --unregister ctfkit-test`),
  the folder `C:\ProgramData\ctf-kit` and the desktop shortcut. Do this only if the folder and shortcut were not there
  before, or you will remove your own installation.
- This does not test enabling WSL, the reboot and resume, Docker Desktop, VS Code or the launcher.
## Not verified on a fresh PC

The paths below have never been run on a machine that did not already have the tools. Treat them as untested:

- enabling WSL on a PC that never had it, the reboot, and the automatic resume (`RunOnce`)
- Docker Desktop installation and the WSL integration prompt
- VS Code installation (winget and the fallback installer) and the Claude Code VS Code extension inside WSL
- the full optional tier end to end (only a subset was run), and HexStrike
- the apt keyring refresh path and the winget-missing path
- the skills were never loaded by a live Claude Code session through this installer