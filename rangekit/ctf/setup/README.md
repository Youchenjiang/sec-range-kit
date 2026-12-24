# CTF setup scripts: testing and pitfalls

For people who change these scripts. To use them, see [the CTF kit README](../README.md).

## Test `ctf_setup.sh` in a clean container

Test on Kali and Ubuntu, because they fail differently: the Kali image runs as root with a new Python, while
Ubuntu lacks some packages. Run these in PowerShell from the repository root (Git Bash rewrites `/kit`
into a Windows path). The kit is mounted read-only.

Preview first; it takes seconds and changes nothing:

```powershell
docker run --rm -v "${PWD}:/kit:ro" kalilinux/kali-rolling bash /kit/rangekit/ctf/setup/ctf_setup.sh --dry-run
```

Real install of only the categories you changed (`base` is always included):

```powershell
docker run --name ctfkit-test -v "${PWD}:/kit:ro" kalilinux/kali-rolling bash /kit/rangekit/ctf/setup/ctf_setup.sh --only pwn
```

Then read the result, and remove the container:

```powershell
docker inspect ctfkit-test --format '{{.State.ExitCode}}'
docker logs --tail 15 ctfkit-test
docker rm ctfkit-test
```

- Exit 0 means everything requested was installed. Exit 3 means something was not; the `not installed` line names it.
- On Ubuntu (`ubuntu:24.04`), also test as a normal user with `sudo`: as root, `$SUDO` is empty and hides mistakes.
- Exit 0 does not prove that a tool runs. Also start each tool you added, by running the script and the tool in one
  `bash -c "..."`. Built binaries are in `~/.local/bin` and Python tools in `~/ctf-venv/bin`; neither is on `PATH` there.
- Reference times from 2026-11-26: Kali about 15 minutes without the optional flags, Ubuntu about 43 minutes.
- A container cannot test `kali.ps1`, WSL, the Windows GUI installer, or the IDA and Burp MCP connections.

## Pitfalls already hit

| Symptom | Cause | What the scripts do |
|---|---|---|
| `DEBIAN_FRONTEND=...: command not found` as root | `$SUDO VAR=x cmd` with an empty `$SUDO` turns the assignment into a command name | `$SUDO env VAR=x cmd` |
| Installation takes far longer than expected | One `apt-get` call per package costs about 20 s each | One call per category; retry one by one only when the batch fails |
| `ropper` fails to build with pip on Kali | Its `filebytes` dependency does not build on some new Python versions | Try pip, then fall back to the apt package |
| An option such as `--upgrade` is reported as a failed package | `pip_install` treats every argument as a package name | Call pip directly when options or `-r` are needed |
| Docker Desktop containers are detected as WSL | `/proc/version` says "microsoft" in both | Check `WSL_DISTRO_NAME` or `WSLInterop` |
| Rerunning the workspace script creates `ctf-pwn\ctf-pwn` | `Copy-Item` of a folder onto an existing one nests it | Copy the folder's contents (`Copy-FolderContent`) |
| pwn binaries do not run from the shared folder | `/mnt/c` has no exec bits | Copy them into the Kali home first |

## Working on the kit from a git worktree

- Do not put the worktree under the system temp directory: `test_mcp_probe` and `repo_hygiene` fail there.
- Git gives hooks an absolute `GIT_DIR` when pushing from a linked worktree. A hook that runs other git commands must
  unset it first, or those commands write to the main repository. `scripts/hooks/pre-push` already does this.
