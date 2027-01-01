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
- **2027-01-02 mail forensics tools (branch feat/mail-lab-tools)**: `rangekit.dfir.eml`, `dfir/response/hunt_ioc.ps1` and `vm/linklab` were generalised from one phishing exercise. Unverified: `hunt_ioc.ps1 -System` (only a non-admin run), and `linklab` PowerShell on a real VM since it was parameterised. Pitfall: `sorted(Path.rglob())` ignores case on Windows only, so number files by `as_posix()`.
