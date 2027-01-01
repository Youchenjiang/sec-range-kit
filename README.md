# sec-range-kit

[閱讀繁體中文版](README.zh-TW.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)](https://www.python.org/downloads/)

> A shared, reusable toolkit for cyber range exercises and DFIR competitions. It is the sister project of [sec-compendium](https://github.com/Youchenjiang/sec-compendium):
>
> - **sec-compendium**: 📚 teaching material (courses, study groups, playbooks, exams)
> - **sec-range-kit**: 🛠️ battle-tested tooling you clone and use on game day

## Start here

| Situation | Entry point |
|---|---|
| Jeopardy CTF: prepare laptops, create the solving folder | [`rangekit/ctf/`](rangekit/ctf/README.md), then its [checklist](rangekit/ctf/CHECKLIST.zh-TW.md) |
| Forensics: E01, AD1, triage bundles, auditd, suspicious mail | [`rangekit/dfir/`](rangekit/dfir/README.md) |
| Drive a Windows analysis VM: set up, collect, run scenarios | [`rangekit/vm/`](rangekit/vm/README.md) |
| Open a suspicious link in an isolated VM | [`rangekit/vm/linklab/`](rangekit/vm/linklab/README.md) |
| Several people or agents on one case | [`rangekit/collab/`](rangekit/collab/README.md) |
| Connect tools to an agent over MCP | [`rangekit/mcp/`](rangekit/mcp/README.md) |
| Technique references for an agent | [`skills/`](skills/) |
| Change the CTF installers and test them | [`rangekit/ctf/setup/`](rangekit/ctf/setup/README.md) |

## Layout

```text
sec-range-kit/
├── rangekit/        # Python package (pip install -e ".[dfir]")
│   ├── common/      # Shared path safety checks
│   ├── dfir/        # Evidence parsers and query helpers (E01, ESE, AD1, auditd)
│   ├── vm/          # Analysis VM operations (vmrun guest ops, setup and collection scripts)
│   ├── ctf/         # Jeopardy CTF kit: toolchain setup, cheat sheets, solve templates, checklist
│   ├── collab/      # Multi-session collaboration bus for team play
│   └── mcp/         # MCP bridges and the server registry
├── skills/      # Agent skills (with upstream source and license manifest)
├── docs/        # Architecture decision records
├── tools/       # Repository governance (commit lint, PR tool, release checks)
└── tests/
```

## How the kit evolves

The kit improves with every event instead of being copied per event.

1. **Before an event**: use `main`. There is no branch per event.
2. **During the event**: do not edit the kit. Challenges, evidence, notes and write-ups stay **outside** the repository, in the event's own folder.
3. **After the event**: open PRs that bring reusable improvements to `main` (bug fixes, new tools, better templates). Event-only hacks stay in the event folder.

Teachable lessons from an event go to sec-compendium as course material.

## Ground rules

- No hardcoded hosts, accounts or absolute paths; everything machine-specific comes from environment variables or a git-ignored config file.
- No event evidence, participant data or credentials in the repository.
- Imported third-party skills keep their upstream license and commit in the source manifest.

## Development

```bash
python scripts/install-hooks.py            # commit-msg and pre-push hooks
python -m unittest discover -s tests       # run the test suite
```

Commits follow Conventional Commits; see [AGENTS.md](AGENTS.md) for the full rules and allowed scopes.

## License

[MIT](LICENSE). Imported skills keep their own upstream licenses.
