#!/bin/bash
# CTF workspace - Kali side, OPTIONAL tier (run as root; called by install.ps1 -ExtrasOnly, can be re-run any time).
#   setup-extras.sh <kali-user> <workspace-name> <package-dir-inside-wsl> <1 = skip docker images>
# Full apt list, extra Ruby/pipx/Go tools, HexStrike, Ghidra, .NET + ilspycmd, source-built tools, Docker images.
# Each item is its own step: one failure never undoes the core and never stops the other items.
U="${1:?kali user needed}"
WS_NAME="${2:-workspace}"
PKG="${3:?package dir needed}"
SKIP_DOCKER="${4:-0}"
[[ "$(id -u)" = 0 ]] || { echo "run as root"; exit 1; }
id "$U" >/dev/null 2>&1 || { echo "user $U does not exist"; exit 1; }
H=$(getent passwd "$U" | cut -d: -f6)
WS="$H/ctf/$WS_NAME"
K="$PKG/kali"
LOG=/var/log/ctf-install.log
. "$K/lib.sh" || { echo "cannot read $K/lib.sh"; exit 1; }
exec > >(tee -a "$LOG") 2>&1
echo "################ setup-extras start $(date '+%F %T')  user=$U ws=$WS"
PY313=$(command -v python3.13 || command -v python3)   # Kali rolling may no longer ship 3.13; any python3 will do

# ---------------------------------------------------------------- 1. full apt list
inst_apt_batch() {
  apt_install_list "$K/apt-packages.txt" "$STATE/apt-failed.txt"
  [[ -f /usr/share/wordlists/rockyou.txt ]] || { [[ -f /usr/share/wordlists/rockyou.txt.gz ]] && gunzip -k /usr/share/wordlists/rockyou.txt.gz; }
  command -v nmap >/dev/null
}
rm -f "$STATE/apt-update-extras.done"   # always refresh the index for a later run
step apt-update-extras apt_get update
step apt-packages inst_apt_batch
PY313=$(command -v python3.13 || command -v python3)

# ---------------------------------------------------------------- 2. Ruby gems
inst_gems() { for g in one_gadget seccomp-tools zsteg; do retry 3 gem install "$g" --no-document || return 1; done; }
step gems inst_gems

# ---------------------------------------------------------------- 3. pipx 工具（裝在 /opt/pipx，執行檔連結到 /usr/local/bin）
inst_pipx_tools() {
  local rc=0
  for p in oletools git-dumper pyinstxtractor-ng frida-tools uncompyle6 xortool regipy python-evtx; do
    pipx install "$p" || pipx install --force "$p" || { echo "pipx $p 失敗"; rc=1; }
  done
  chmod -R a+rX /opt/pipx
  cat > /usr/local/bin/evtx_dump <<'EOF'
#!/opt/pipx/venvs/python-evtx/bin/python
# 用法: evtx_dump Security.evtx > sec.xml   （把每筆事件輸出成 XML）
import sys
from Evtx.Evtx import Evtx
if len(sys.argv) != 2:
    sys.exit("usage: evtx_dump <file.evtx>")
print('<?xml version="1.0" encoding="utf-8"?>\n<Events>')
with Evtx(sys.argv[1]) as log:
    for rec in log.records():
        try:
            print(rec.xml())
        except Exception as e:
            print(f"<!-- record {rec.record_num()} parse error: {e} -->")
print('</Events>')
EOF
  chmod +x /usr/local/bin/evtx_dump
  return $rc
}
step pipx-tools inst_pipx_tools

# ---------------------------------------------------------------- 4. 系統 Python 的補充套件
inst_py_extras() {
  pip3 install --break-system-packages --only-binary :all: randcrack || return 1
  local sp; sp=$(python3 -c "import site; print(site.getsitepackages()[0])"); mkdir -p "$sp"
  fetch -o "$sp/hlextend.py" https://raw.githubusercontent.com/stephenbradshaw/hlextend/master/hlextend.py || return 1
  # Debian 的 python3-pycryptodome 提供的是 Cryptodome；解題腳本用的是 Crypto，所以替使用者另外裝一份
  as_user pip3 install --user --break-system-packages pycryptodome || return 1
  as_user python3 -W ignore -c "import Crypto, hlextend, randcrack"
}
step python-extras inst_py_extras

# ---------------------------------------------------------------- 5. 從原始碼或發行檔安裝的工具
inst_pycdc_build() {
  rm -rf /opt/pycdc && git clone --depth 1 https://github.com/zrax/pycdc.git /opt/pycdc && cd /opt/pycdc \
  && cmake . && make -j"$(nproc)" && cp pycdc pycdas /usr/local/bin/
}
inst_rsactftool() {
  rm -rf /opt/RsaCtfTool && git clone --depth 1 https://github.com/RsaCtfTool/RsaCtfTool.git /opt/RsaCtfTool && cd /opt/RsaCtfTool \
  && "${PY313:-python3}" -m venv venv && venv/bin/pip install -q --upgrade pip && venv/bin/pip install -q . \
  && ln -sf /opt/RsaCtfTool/venv/bin/RsaCtfTool /usr/local/bin/RsaCtfTool
}
inst_jwt_tool() {
  rm -rf /opt/jwt_tool && git clone --depth 1 https://github.com/ticarpi/jwt_tool.git /opt/jwt_tool \
  && printf '#!/bin/sh\nexec python3 /opt/jwt_tool/jwt_tool.py "$@"\n' > /usr/local/bin/jwt_tool && chmod +x /usr/local/bin/jwt_tool
}
inst_pwninit() {
  fetch -o /usr/local/bin/pwninit https://github.com/io12/pwninit/releases/latest/download/pwninit \
  && chmod +x /usr/local/bin/pwninit && /usr/local/bin/pwninit --version
}
inst_bkcrack() {
  local url; url=$(gh_asset kimci86/bkcrack "'Linux' in n and 'x86_64' in n") || return 1
  rm -rf /tmp/bk && mkdir /tmp/bk && fetch -o /tmp/bk/bk.tgz "$url" && tar -xf /tmp/bk/bk.tgz -C /tmp/bk \
  && install -m 755 "$(find /tmp/bk -type f -name bkcrack | head -1)" /usr/local/bin/bkcrack && command bkcrack --version
}
inst_ysoserial() {
  mkdir -p /opt/ysoserial && fetch -o /opt/ysoserial/ysoserial.jar https://github.com/frohoff/ysoserial/releases/latest/download/ysoserial-all.jar || return 1
  cat > /usr/local/bin/ysoserial <<'EOF'
#!/bin/sh
# Java 21 下部分 gadget 需要 --add-opens；失敗時改用 docker 的舊版 JDK
exec java --add-opens=java.xml/com.sun.org.apache.xalan.internal.xsltc.trax=ALL-UNNAMED --add-opens=java.xml/com.sun.org.apache.xalan.internal.xsltc.runtime=ALL-UNNAMED --add-opens=java.base/java.net=ALL-UNNAMED --add-opens=java.base/java.util=ALL-UNNAMED -jar /opt/ysoserial/ysoserial.jar "$@"
EOF
  chmod +x /usr/local/bin/ysoserial; chmod -R a+rX /opt/ysoserial
}
inst_sstimap() {
  rm -rf /opt/SSTImap && git clone --depth 1 https://github.com/vladko312/SSTImap.git /opt/SSTImap && cd /opt/SSTImap \
  && "${PY313:-python3}" -m venv venv && venv/bin/pip install -q -r requirements.txt \
  && printf '#!/bin/sh\nexec /opt/SSTImap/venv/bin/python /opt/SSTImap/sstimap.py "$@"\n' > /usr/local/bin/sstimap \
  && chmod +x /usr/local/bin/sstimap && chmod -R a+rX /opt/SSTImap
}
inst_hayabusa() {
  local url b; url=$(gh_asset Yamato-Security/hayabusa "'lin-x64-gnu' in n") || return 1
  rm -rf /opt/hayabusa && mkdir -p /opt/hayabusa && fetch -o /tmp/hayabusa.zip "$url" && cd /opt/hayabusa && 7z x -y /tmp/hayabusa.zip >/dev/null \
  && b=$(find /opt/hayabusa -maxdepth 1 -name 'hayabusa-*-lin-x64-gnu' | head -1) && chmod +x "$b" \
  && printf '#!/bin/sh\ncd /opt/hayabusa && exec %s "$@"\n' "$b" > /usr/local/bin/hayabusa && chmod +x /usr/local/bin/hayabusa && chmod -R a+rX /opt/hayabusa
}
inst_rustscan() {   # HexStrike 會用到的快速埠掃描器（選用）
  local url; url=$(gh_asset bee-san/RustScan "'x86_64' in n and 'linux' in n.lower() and 'musl' not in n") || url=$(gh_asset bee-san/RustScan "'x86_64' in n and 'linux' in n.lower()") || return 1
  rm -rf /tmp/rs && mkdir /tmp/rs && cd /tmp/rs && fetch -o pkg "$url" || return 1
  case "$url" in
    *.zip) 7z x -y pkg >/dev/null ;;
    *.tar.gz|*.tgz) tar -xf pkg ;;
    *) ;;
  esac
  for f in *.tar.gz *.tgz; do [[ -f "$f" ]] && tar -xf "$f"; done
  local b; b=$(find /tmp/rs -type f -name rustscan | head -1)
  [[ -n "$b" ]] && install -m 755 "$b" /usr/local/bin/rustscan && command rustscan --version
}
step pycdc inst_pycdc_build
step RsaCtfTool inst_rsactftool
step jwt_tool inst_jwt_tool
step pwninit inst_pwninit
step bkcrack inst_bkcrack
step ysoserial inst_ysoserial
step sstimap inst_sstimap
step hayabusa inst_hayabusa
step rustscan inst_rustscan

# ---------------------------------------------------------------- 6. .NET SDK + ilspycmd（C# 反編譯）
inst_dotnet_ilspy() {
  export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 DOTNET_ROOT=/opt/dotnet
  cd /tmp && fetch -o dotnet-install.sh https://dot.net/v1/dotnet-install.sh || return 1
  bash dotnet-install.sh --channel LTS --install-dir /opt/dotnet || return 1
  ln -sf /opt/dotnet/dotnet /usr/local/bin/dotnet
  rm -rf /opt/dotnet-tools && dotnet tool install ilspycmd --tool-path /opt/dotnet-tools || return 1
  cat > /usr/local/bin/ilspycmd <<'EOF'
#!/bin/sh
# ILSpy 命令列反編譯器。用法: ilspycmd x.dll            印出 C#
#                          ilspycmd -p -o outdir x.dll  輸出成專案
export DOTNET_ROOT=/opt/dotnet DOTNET_ROLL_FORWARD=LatestMajor DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
exec /opt/dotnet-tools/ilspycmd "$@"
EOF
  chmod +x /usr/local/bin/ilspycmd; chmod -R a+rX /opt/dotnet /opt/dotnet-tools
  printf 'export DOTNET_ROOT=/opt/dotnet\nexport DOTNET_CLI_TELEMETRY_OPTOUT=1\n' > /etc/profile.d/dotnet.sh
  ilspycmd --version
}
step dotnet-ilspycmd inst_dotnet_ilspy

# ---------------------------------------------------------------- 7. Ghidra 11.1.2（skill 與 start.sh 都寫死這個路徑）
GHIDRA_ZIP=ghidra_11.1.2_PUBLIC_20240709.zip
GHIDRA_SHA256=219ec130b901645779948feeb7cc86f131dd2da6c36284cf538c3a7f3d44b588   # 官方發行頁公布的值
inst_ghidra() {
  [[ -x /opt/ghidra_11.1.2_PUBLIC/ghidraRun ]] && return 0
  fetch -o "/tmp/$GHIDRA_ZIP" "https://github.com/NationalSecurityAgency/ghidra/releases/download/Ghidra_11.1.2_build/$GHIDRA_ZIP" || return 1
  if [[ "${#GHIDRA_SHA256}" = 64 ]]; then echo "$GHIDRA_SHA256  /tmp/$GHIDRA_ZIP" | sha256sum -c - || return 1; fi
  cd /opt && unzip -q -o "/tmp/$GHIDRA_ZIP" && rm -f "/tmp/$GHIDRA_ZIP" \
  && ln -sf /opt/ghidra_11.1.2_PUBLIC/ghidraRun /usr/local/bin/ghidra && chmod -R a+rX /opt/ghidra_11.1.2_PUBLIC
}
step ghidra inst_ghidra

# ---------------------------------------------------------------- 8. Go 寫的掃描工具（以一般使用者編譯，再連結到 /usr/local/bin）
inst_go_tools() {
  local rc=0
  for m in github.com/projectdiscovery/nuclei/v3/cmd/nuclei github.com/projectdiscovery/httpx/cmd/httpx \
           github.com/projectdiscovery/katana/cmd/katana github.com/projectdiscovery/subfinder/v2/cmd/subfinder \
           github.com/hahwul/dalfox/v2; do
    as_user env GOTOOLCHAIN=auto GOFLAGS=-buildvcs=false go install "$m@latest" || { echo "go install $m 失敗"; rc=1; }
  done
  for f in "$H"/go/bin/*; do [[ -f "$f" ]] && ln -sf "$f" /usr/local/bin/; done
  # shellcheck disable=SC2016
  grep -q 'go/bin' "$H/.bashrc" 2>/dev/null || echo 'export PATH=$PATH:$HOME/go/bin' >> "$H/.bashrc"
  return $rc
}
step go-tools inst_go_tools

# ---------------------------------------------------------------- 9. HexStrike AI（MCP server + 虛擬環境）
HEX_COMMIT=9b8c780f324ce5145a322bfa23c98886f8424ba3
inst_hexstrike() {
  local hx="$H/hexstrike-ai" py="${PY313:-python3}"
  if [[ ! -d "$hx/.git" ]]; then as_user git clone https://github.com/0x4m4/hexstrike-ai.git "$hx" || return 1; fi
  as_user git -C "$hx" checkout -q "$HEX_COMMIT" 2>/dev/null || echo "找不到固定的版本 $HEX_COMMIT，改用預設分支最新版"
  [[ -x "$hx/hexstrike-env/bin/python3" ]] || as_user "$py" -m venv "$hx/hexstrike-env" || return 1
  local pip="$hx/hexstrike-env/bin/pip"
  as_user "$pip" install -q --upgrade pip
  # 先照原環境的版本清單原樣安裝（--no-deps：清單本身已是完整的一組，不讓 pip 重新解析相依）；
  # Python 版本不同導致裝不起來時，退回不鎖版本的核心清單
  if ! as_user "$pip" install -q --no-deps -r "$K/venv-requirements.txt"; then
    echo "鎖定版本的清單裝不起來，改裝核心清單"
    as_user "$pip" install -q -r "$hx/requirements.txt" || true
    as_user "$pip" install -q -r "$K/venv-core.txt" || return 1
  fi
  cat > "$hx/hexstrike-ai-mcp.json" <<EOF
{
  "mcpServers": {
    "hexstrike-ai": {
      "command": "$hx/hexstrike-env/bin/python3",
      "args": ["$hx/hexstrike_mcp.py", "--server", "http://127.0.0.1:8888"],
      "description": "HexStrike AI v6.0",
      "timeout": 300,
      "alwaysAllow": []
    }
  }
}
EOF
  chown "$U:$U" "$hx/hexstrike-ai-mcp.json"
  # register the MCP server in the workspace (the core tier ships empty MCP files)
  if [[ -d "$WS" ]]; then
    WS="$WS" python3 - <<'PYEOF'
import json, os
ws = os.environ['WS']
for rel, key, entry in (('.mcp.json', 'mcpServers', {'command': ws + '/tools/hexstrike-mcp.sh', 'args': []}),
                        ('.vscode/mcp.json', 'servers', {'type': 'stdio', 'command': '${workspaceFolder}/tools/hexstrike-mcp.sh', 'args': []})):
    p = os.path.join(ws, rel)
    try:
        d = json.load(open(p, encoding='utf-8'))
    except Exception:
        d = {}
    d.setdefault(key, {})['hexstrike-ai'] = entry
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(d, open(p, 'w', encoding='utf-8', newline='\n'), indent=2)
PYEOF
    chown -R "$U:$U" "$WS/.mcp.json" "$WS/.vscode" 2>/dev/null
  fi
  as_user "$hx/hexstrike-env/bin/python3" -W ignore -c "import flask, mcp, requests, angr, volatility3, unicorn, pwn"
}
step hexstrike inst_hexstrike

# ---------------------------------------------------------------- Docker images (needs Docker Desktop running with WSL integration)
# ---------------------------------------------------------------- 13. Docker 映像檔（Docker Desktop 尚未就緒時跳過，之後重跑本腳本或 up.sh 即可）
inst_docker_images() {
  timeout 20 docker info >/dev/null 2>&1 || { echo "Docker 尚未就緒"; return 1; }
  local rc=0 img i
  for img in ubuntu:18.04 ubuntu:20.04 ubuntu:22.04 ubuntu:24.04 sagemath/sagemath:latest; do
    for _ in $(seq 1 20); do docker pull -q "$img" && break; sleep 3; done
    docker image inspect "$img" >/dev/null 2>&1 || { echo "拉不到 $img"; rc=1; }
  done
  return $rc
}
if [[ "$SKIP_DOCKER" = 1 ]]; then skip_note docker-images "Docker not requested"; else step docker-images inst_docker_images; fi

print_summary
[[ -s "$STATE/apt-failed.txt" ]] && echo "apt names missing/failed (extras): $(cat "$STATE/apt-failed.txt")"
echo "################ setup-extras end $(date '+%F %T')"
[[ "$NFAIL" = 0 ]]