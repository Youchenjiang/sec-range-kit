#!/bin/bash
# 以 root 執行：建立 Kali 使用者、設為 WSL 預設使用者、啟用 systemd。用法: init-user.sh <使用者名稱>
set -e
U="$1"
[[ -n "$U" ]] || { echo "usage: init-user.sh <user>"; exit 1; }
if ! id "$U" >/dev/null 2>&1; then
  useradd -m -s /bin/bash "$U"
  echo "created user $U"
fi
for g in sudo adm plugdev users; do
  if getent group "$g" >/dev/null; then usermod -aG "$g" "$U"; fi
done
cat > /etc/wsl.conf <<EOF
[boot]
systemd=true

[user]
default=$U
EOF
echo "wsl.conf written, default user = $U"
