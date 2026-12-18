#!/bin/bash
# Shared helpers for setup-core.sh / setup-extras.sh (sourced, not run directly).
# Every step is independent: a failure is recorded and the run continues.
# A finished step leaves /var/lib/ctf-install/<name>.done so a re-run skips it.

export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
export PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin
STATE=/var/lib/ctf-install
mkdir -p "$STATE"
RESULTS=()
NOK=0; NFAIL=0; NSKIP=0

# ---- progress / result lines -------------------------------------------------
step() {   # step <name> <function or command...>
  local name=$1; shift
  # ONLY="a b" runs just those steps (retry one item / testing); SKIP_STEPS="x y" leaves some out
  if [[ -n "${ONLY:-}" ]]; then case " $ONLY " in *" $name "*) ;; *) return 0 ;; esac; fi
  case " ${SKIP_STEPS:-} " in *" $name "*) skip_note "$name" "excluded"; return 0 ;; esac
  if [[ -e "$STATE/$name.done" ]]; then
    echo "[SKIP] $name (already done)"; RESULTS+=("[SKIP] $name (already done)"); NSKIP=$((NSKIP+1)); return 0
  fi
  echo "[....] $name"
  local t0=$SECONDS
  if "$@" >"/tmp/ctf-step-$name.log" 2>&1; then
    touch "$STATE/$name.done"; NOK=$((NOK+1))
    echo "[ OK ] $name ($((SECONDS-t0))s)"; RESULTS+=("[ OK ] $name")
  else
    NFAIL=$((NFAIL+1))
    local why; why=$(tail -3 "/tmp/ctf-step-$name.log" | tr '\n' ' ' | cut -c1-240)
    echo "[FAIL] $name :: $why"; RESULTS+=("[FAIL] $name :: $why   (log: /tmp/ctf-step-$name.log)")
  fi
}
skip_note() { echo "[SKIP] $1 ($2)"; RESULTS+=("[SKIP] $1 ($2)"); NSKIP=$((NSKIP+1)); }
print_summary() {
  echo
  echo "================ RESULT ================"
  local r; for r in "${RESULTS[@]}"; do echo "$r"; done
  echo "----------------------------------------"
  echo "OK=$NOK  FAIL=$NFAIL  SKIP=$NSKIP"
  echo "Full log: $LOG   (per-step logs: /tmp/ctf-step-<step>.log)"
}

# ---- network helpers ------------------------------------------------------------
retry() {   # retry <times> <cmd...>
  local n=$1 i; shift
  for i in $(seq 1 "$n"); do
    "$@" && return 0
    echo "  (attempt $i/$n failed: $*)"; sleep $((i*3))
  done
  return 1
}
fetch() { curl -fsSL --retry 5 --retry-all-errors --connect-timeout 20 --max-time 900 "$@"; }
apt_get() { apt-get -o Acquire::Retries=5 -o DPkg::Lock::Timeout=600 -o Dpkg::Options::=--force-confold "$@"; }
as_user() { sudo -H -u "$U" env PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$H/go/bin:$H/.local/bin" "$@"; }

# Install a list of apt packages; skip names the repo does not have (rolling-release renames),
# try one batch first, then package by package so one bad package cannot block the others.
apt_install_list() {   # apt_install_list <file> <failed-list-file>
  local file=$1 out=$2 want avail="" p bad=""
  want=$(grep -vE '^\s*(#|$)' "$file")
  for p in $want; do
    if apt-cache show "$p" >/dev/null 2>&1; then avail="$avail $p"; else echo "not in repo, skipped: $p"; bad="$bad $p"; fi
  done
  # shellcheck disable=SC2086
  if ! apt_get install -y --no-install-recommends $avail; then
    echo "batch install failed, retrying one by one"
    local still=""
    for p in $avail; do apt_get install -y --no-install-recommends "$p" >/dev/null 2>&1 || still="$still $p"; done
    bad="$bad $still"
  fi
  echo "$bad" > "$out"
  echo "packages missing or failed:${bad:- none}"
}

# GitHub release asset URL. Falls back to the HTML redirect when the anonymous API quota (60/h) is used up.
gh_asset() {   # gh_asset <owner/repo> <python condition on n (file name)>
  local repo=$1 cond=$2 url tag
  url=$(fetch "https://api.github.com/repos/$repo/releases/latest" 2>/dev/null | python3 -c "
import sys, json
try:
    assets = json.load(sys.stdin)['assets']
except Exception:
    sys.exit(1)
for a in assets:
    n = a['name']
    if $cond:
        print(a['browser_download_url']); break
else:
    sys.exit(1)" 2>/dev/null)
  if [[ -n "$url" ]]; then echo "$url"; return 0; fi
  tag=$(curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 -o /dev/null -w '%{url_effective}' "https://github.com/$repo/releases/latest" | sed -n 's#.*/releases/tag/##p')
  [[ -n "$tag" ]] || return 1
  fetch "https://github.com/$repo/releases/expanded_assets/$tag" | python3 -c "
import sys, re
for href in re.findall(r'href=\"(/[^\"]+/releases/download/[^\"]+)\"', sys.stdin.read()):
    n = href.rsplit('/', 1)[-1]
    if $cond:
        print('https://github.com' + href); break
else:
    sys.exit(1)"
}

# Refresh the Kali archive keyring when apt reports a missing / expired signing key (old WSL images).
fix_kali_keyring() {
  fetch -o /usr/share/keyrings/kali-archive-keyring.gpg https://archive.kali.org/archive-keyring.gpg
}
