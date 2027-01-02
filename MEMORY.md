# Agent Persistent Memory

> **Every agent session MUST read this file first** (defined in `.agent/rules.md`).
> **Every agent session MUST update this file before ending.**

---

## 🔑 User Preferences
- **Language**: 繁體中文 preferred for casual conversation; code/commits in English.
- **Style**: Direct, no fluff. Get things done with high engineering rigor.

---

## 📋 Current Active Tasks
- CTF toolkit: design in `docs/adr/0002-ctf-toolkit-layout.md`; container test steps and known pitfalls in `rangekit/ctf/setup/README.md`.
- `kali.ps1` and the IDA / Burp MCP setup: record real event-laptop results when someone reports them.

---

## 🏗️ Architectural Context
- **Project**: sec-range-kit
- **Archetype**: sec-research (Security Research / PoC)
- **Features**: git-worktree
- **Kit content stays generic**: no event data, credentials, organizer hosts or teammate details in `rangekit/ctf/`; event material lives in a separate private repo (`tests/test_ctf_kit.py` greps the kit for event names, dates and user paths).
- **Multi-agent files**: `ctf_workspace.ps1 -MultiAgent` overwrites `AGENTS.md` and the `dispatch/` templates, but copies `BOARD.md` and `HANDOVER.md` only when missing, so an edited board survives a rerun.
- **Windows host**: `python` on PATH can be the Microsoft Store stub (exit 49); use the real interpreter by full path. PS 5.1 strips double quotes from native arguments, so put JSON or shell one-liners in a file; write commit messages with `git commit -F <file>`.

---

## ✅ Completed Decisions & Lessons Learned
- Initialized with Youchen two-tier scaffolding system.
- **2026-12-18 teammate installer (PR 2, branch feat/teammate-installer)**: standalone CTF installer moved to `rangekit/ctf/installer/` (ADR-0003). Event data stays outside the repo and is injected with `build-teammate-kit.ps1 -EventDir`; skills, ctfd.py, write-up template and BOARD.md are copied from the kit at build time (one copy). portfwd dropped on purpose. Core tier verified in a throwaway WSL distro (9/9, idempotent); fresh-PC WSL enable/reboot, Docker, VS Code and the full extras tier are still unverified. Open follow-ups: merge Kali package lists with `ctf_setup.sh`; make kit solve/autopilot platform-neutral; kit Windows workspace still ships ctfd-navigation.md. Pitfalls: Windows `bash` is the WSL relay (use repo-relative paths); PowerShell here-strings with `-replace` need LF handling; `wsl --unregister` only for distros you created.
- **2026-12-29 launcher banner fix**: `kali-motd` prints to login shells with a tty, so never parse `bash -lc` output from Windows; use `wsl --exec bash -c`, marker lines and `~/.hushlogin`. Piped test runs do not show the banner: test the launcher with a real console. The desktop-app route in the manual is still untested.
- **2026-12-29 PR tooling on the Windows host**: run `tools/pr_tool.py` with the Windows Python (Miniforge), not inside Kali, where `git push` hangs for lack of a credential helper. Write PR body files as UTF-8 without BOM (PS 5.1 `Set-Content -Encoding utf8` adds one and preflight rejects the headings). The root hygiene audit skips git-ignored directories (egg-info, `.claude/worktrees`). SonarCloud rule python:S5332 fails the quality gate on literal `http://` URLs.
- **2026-12-29 PR gates**: commit scopes are limited to `ALLOWED_SCOPES` in `tools/lint_commits.py` (the CTF kit uses `tools`); the Repository Policy check rejects a PR body that holds a Windows backslash path, even in backticks; SonarCloud and DeepSource fail ported shell scripts on `[` tests, a missing default `case` branch and curl without HTTPS enforcement, after the local gate has passed.
- **2027-01-01 merged work (PRs 27-30)**: lessons sheets, a resumable parameter sweep template, a King of the Hill night watch, a post-contest cleanup guide with a junction-safe delete script, pinned CI actions and a write-up PDF builder. Night jobs must run unattended and silent; sound alarms are for daytime only.
- **2027-01-01 lessons**: deleting a tree recursively can follow junctions out of it, so remove junctions as links and delete nothing when a folder cannot be listed. Branch names are checked only by `pr_tool.py` (hooks from `scripts/install-hooks.py` are not installed by cloning, and CI checks the PR body, not the branch). Markdown parsers percent-encode image paths, so decode them before opening files, and run a builder end to end with non-ASCII names.
- **2027-01-01 review threads**: merging does not resolve them. Before saying a PR is ready, give the open thread count and ask to resolve; `pr_tool.py resolve --all` handles one thread at a time and needs more than ten minutes for a few hundred, so run it in the background. DeepSource can post the same finding several times.
- **2027-01-01 open items**: five code-scanning alerts left on purpose (operator-given paths in `tools/` and a lock file for `pyproject.toml`); the arguments of the repaired Nuclei scan have not been checked by a real run; the night watch has not been tried with the real model CLI inside its sandbox or a real platform.
- **2027-01-02 mail forensics tools (branch feat/mail-lab-tools)**: `rangekit.dfir.eml`, `dfir/response/hunt_ioc.ps1` and `vm/linklab` were generalised from one phishing exercise. Unverified: `hunt_ioc.ps1 -System` (only a non-admin run), and `linklab` PowerShell on a real VM since it was parameterised. Pitfall: `sorted(Path.rglob())` ignores case on Windows only, so number files by `as_posix()`.
- **2027-01-02 link lab VM run (branch fix/guest-args)**: all `vm/linklab` scripts ran on a VMware guest with the dry run only; details and gaps in its README. Pitfall: `vmrun` quotes every argument itself, so `runProgramInGuest` needs one item per argument for PowerShell or taskkill (`cmd /c` accepts one string); a faked `vmrun` does not show this. Still unverified: `hunt_ioc.ps1 -System`.
- **2027-01-02 headless IDA default (branch docs/headless-ida-flow)**: the workspace docs default to the `idalib` MCP; `.mcp.json` is still written with Burp only, because the IDA path differs per machine. `ctf-solver` has a `tools` list and reads only notes and the cheat sheet (start-up about 56k to 13k tokens). Pitfalls: Claude Code loads `CLAUDE.md` into custom subagents by itself, an edited agent file takes about a minute to apply, and a changed `.mcp.json` needs a new session. The worker has no Burp tools on purpose: proxy history can hold unrelated credentials. Unverified: the worker on a real challenge.
- **2027-01-02 preflight tools (branch feat/ctf-preflight-tools)**: `idalib_check.py` tests headless IDA over MCP stdio, because "connected" only proves that the server starts; `startup_cost.py` estimates start-up tokens from a saved transcript. Measured: account connectors, built-in tools and the browser outweigh the CTF skills (about 2k of 87k tokens). Pitfall: the transcript records are undocumented and can change. Unverified: the IDA check on Linux or macOS.
