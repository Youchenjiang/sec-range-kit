#!/bin/bash
# CTF workspace - Kali side, CORE tier (run as root; called by install.ps1, can be re-run any time).
#   setup-core.sh <kali-user> <workspace-name> <package-dir-inside-wsl> <distro-name>
# Target: usable solving environment in well under 20 minutes. Heavy extras live in setup-extras.sh.
# Each step is independent and idempotent; a failure is recorded, the run continues.
U="${1:?kali user needed}"
WS_NAME="${2:-workspace}"
PKG="${3:?package dir needed}"
DISTRO="${4:-kali-linux}"
[[ "$(id -u)" = 0 ]] || { echo "run as root"; exit 1; }
id "$U" >/dev/null 2>&1 || { echo "user $U does not exist"; exit 1; }
H=$(getent passwd "$U" | cut -d: -f6)
WS="$H/ctf/$WS_NAME"
K="$PKG/kali"
LOG=/var/log/ctf-install.log
. "$K/lib.sh" || { echo "cannot read $K/lib.sh (is the package folder visible inside WSL?)"; exit 1; }
exec > >(tee -a "$LOG") 2>&1
echo "################ setup-core start $(date '+%F %T')  user=$U ws=$WS"

# ---------------------------------------------------------------- 1. apt update (+ keyring / clock repair)
inst_apt_update() {
  local o=/tmp/apt-update.out rc
  apt_get update >"$o" 2>&1; rc=$?; cat "$o"
  if grep -q 'not valid yet' "$o"; then   # WSL clock behind
    date -s "$(curl -sI https://deb.kali.org | sed -n 's/^[Dd]ate: //p' | tr -d '\r')" && apt_get update >"$o" 2>&1; rc=$?
  fi
  if [[ $rc -ne 0 ]] || grep -qE 'NO_PUBKEY|EXPKEYSIG' "$o"; then
    echo "apt reported a signing-key problem: refreshing kali-archive-keyring"
    fix_kali_keyring && apt_get update || return 1
  fi
}
step apt-update inst_apt_update

# ---------------------------------------------------------------- 2. core apt packages
inst_apt_core() {
  apt_install_list "$K/apt-core.txt" "$STATE/apt-core-failed.txt"
  command -v gcc >/dev/null && command -v gdb >/dev/null && command -v git >/dev/null && command -v curl >/dev/null && command -v python3 >/dev/null
}
step apt-core inst_apt_core

# ---------------------------------------------------------------- 3. one_gadget (ruby gem)
inst_gems() { command -v one_gadget >/dev/null && return 0; retry 3 gem install one_gadget --no-document && command -v one_gadget; }
step one_gadget inst_gems

# ---------------------------------------------------------------- 4. python venv (~/ctf-venv, sees the apt python packages)
inst_venv() {
  local v="$H/ctf-venv" py="$H/ctf-venv/bin/python" pair mod pipname
  [[ -x "$py" ]] || as_user python3 -m venv --system-site-packages "$v" || return 1
  as_user "$py" -m pip install -q --upgrade pip 2>&1 | tail -2
  for pair in pwn:pwntools Crypto:pycryptodome z3:z3-solver sympy:sympy gmpy2:gmpy2 requests:requests; do
    mod=${pair%%:*}; pipname=${pair#*:}
    as_user "$py" -c "import $mod" 2>/dev/null && { echo "have $mod"; continue; }
    retry 3 as_user "$py" -m pip install -q "$pipname" || echo "pip $pipname failed"
  done
  # Debian's python3-pycryptodome may only provide 'Cryptodome'; solve scripts use 'Crypto'
  as_user "$py" -W ignore -c "import pwn, Crypto, z3, sympy, gmpy2, requests; print('venv ok')"
}
step python-venv inst_venv

# ---------------------------------------------------------------- 5. pwndbg (portable release, pinned; own gdb bundled, run as 'pwndbg')
PWNDBG_VER=2026.10.28
inst_pwndbg() {
  [[ -x /usr/local/bin/pwndbg ]] && return 0
  [[ "$(uname -m)" = x86_64 ]] || { echo "pwndbg portable build: x86_64 only"; return 1; }
  local f="pwndbg_${PWNDBG_VER}_x86_64-portable.tar.xz"
  retry 3 fetch -o "/tmp/$f" "https://releases.pwndbg.re/releases/$PWNDBG_VER/$f" || return 1
  rm -rf /usr/local/lib/pwndbg-gdb && mkdir -p /usr/local/lib/pwndbg-gdb \
  && tar -xf "/tmp/$f" -C /usr/local/lib/pwndbg-gdb --strip-components=2 \
  && ln -sf /usr/local/lib/pwndbg-gdb/bin/pwndbg /usr/local/bin/pwndbg && rm -f "/tmp/$f" \
  && [[ -x /usr/local/bin/pwndbg ]]
}
step pwndbg inst_pwndbg

# ---------------------------------------------------------------- 6. Claude Code CLI (official installer, fetched to a file and checked first)
inst_claude_cli() {
  [[ -x "$H/.local/bin/claude" ]] && return 0
  local s=/tmp/claude-install.sh
  retry 3 fetch -o "$s" https://claude.ai/install.sh || return 1
  head -1 "$s" | grep -q '^#!/bin/bash' || { echo "unexpected content from claude.ai/install.sh"; return 1; }
  grep -q 'downloads.claude.ai/claude-code-releases' "$s" || { echo "installer no longer points at downloads.claude.ai"; return 1; }
  chmod 644 "$s"
  retry 3 as_user bash "$s" || return 1
  [[ -x "$H/.local/bin/claude" ]]
}
step claude-cli inst_claude_cli

# ---------------------------------------------------------------- 7. shell environment for the user
inst_user_env() {
  cat > "$H/.ctf-env.sh" <<'EOF'
# ctf-kit: python venv first, user tools, go tools
export PATH="$HOME/ctf-venv/bin:$HOME/.local/bin:$HOME/go/bin:$PATH"
command -v wslview >/dev/null 2>&1 && export BROWSER=wslview
alias ctf='cd ~/ctf/__WS_NAME__'
EOF
  sed -i "s#__WS_NAME__#$WS_NAME#g" "$H/.ctf-env.sh"
  local f
  for f in "$H/.profile" "$H/.bashrc"; do
    touch "$f"
    # shellcheck disable=SC2016
    grep -q '.ctf-env.sh' "$f" || printf '\n[ -f "$HOME/.ctf-env.sh" ] && . "$HOME/.ctf-env.sh"   # ctf-kit\n' >> "$f"
  done
  chown "$U:$U" "$H/.ctf-env.sh" "$H/.profile" "$H/.bashrc"
  getent group docker >/dev/null || groupadd docker
  usermod -aG docker "$U"
  mkdir -p "$H/.cache" && chown "$U:$U" "$H/.cache"
  # hide Kali's login banner (kali-motd prints it to login shells with a tty and breaks output parsing)
  touch "$H/.hushlogin" && chown "$U:$U" "$H/.hushlogin"
}
step user-env inst_user_env

# ---------------------------------------------------------------- 8. workspace
inst_workspace() {
  if [[ -e "$WS/AGENTS.md" ]]; then echo "workspace exists, not overwritten: $WS"; return 0; fi
  as_user mkdir -p "$WS" && as_user tar -xzf "$PKG/workspace.tar.gz" -C "$WS" || return 1
  cd "$WS" || return 1
  find . -type d -exec chmod 755 {} + ; find . -type f -exec chmod 644 {} +
  # keep LF endings even if the package was copied with CRLF
  find . -type f \( -name '*.sh' -o -name '*.py' -o -name '*.md' -o -name '*.json' -o -name '*.env' -o -name 'sage' \) -exec sed -i 's/\r$//' {} +
  local f
  for f in .mcp.json README.md AGENTS.md; do
    sed -i -e "s#__WS_DIR__#$WS#g" -e "s#__WS_NAME__#$WS_NAME#g" -e "s#__KALI_USER__#$U#g" -e "s#__DISTRO__#$DISTRO#g" "$f"
  done
  mkdir -p reverse web pwn crypto misc forensic scenario Writeups loot inbox out
  chmod +x new.sh flag.sh start.sh up.sh pack.sh tools/*.sh tools/sage tools/ctfd.py 2>/dev/null
  chown -R "$U:$U" "$WS"
  ln -sf "$WS/new.sh" /usr/local/bin/ctf-new; ln -sf "$WS/pack.sh" /usr/local/bin/ctf-pack
  echo "$WS" > "$H/.ctf-workspace"; chown "$U:$U" "$H/.ctf-workspace"
  ! grep -rIl '__WS_DIR__\|__WS_NAME__\|__KALI_USER__\|__DISTRO__' . >/dev/null
}
step workspace inst_workspace

# ---------------------------------------------------------------- 9. verification
verify_core() {
  local miss="" t
  # package renames on rolling: fall back to what pwntools / pip provide
  command -v checksec >/dev/null 2>&1 || { as_user "$H/ctf-venv/bin/python" -c "import pwn" 2>/dev/null && printf '#!/bin/sh\nexec %s/ctf-venv/bin/python -m pwnlib.commandline.main checksec "$@"\n' "$H" > /usr/local/bin/checksec && chmod +x /usr/local/bin/checksec; }
  command -v ROPgadget >/dev/null 2>&1 || { as_user "$H/ctf-venv/bin/python" -m pip install -q ropgadget && ln -sf "$H/ctf-venv/bin/ROPgadget" /usr/local/bin/ROPgadget; }
  for t in python3 gcc gdb git curl checksec ROPgadget one_gadget patchelf binwalk sqlmap ffuf pwndbg; do command -v "$t" >/dev/null 2>&1 || as_user bash -lc "command -v $t" >/dev/null 2>&1 || miss="$miss $t"; done
  [[ -x "$H/.local/bin/claude" ]] || miss="$miss claude"
  [[ -z "$miss" ]] || { echo "missing:$miss"; return 1; }
}
rm -f "$STATE/verify-core.done"   # always re-check
step verify-core verify_core

print_summary
[[ -s "$STATE/apt-core-failed.txt" ]] && echo "apt names missing/failed (core): $(cat "$STATE/apt-core-failed.txt")"
if [[ -x "$WS/start.sh" ]]; then
  echo "---------------- workspace check ----------------"
  as_user bash -lc "cd '$WS' && ./start.sh --core" || true
fi
echo "################ setup-core end $(date '+%F %T')"
[[ "$NFAIL" = 0 ]]
