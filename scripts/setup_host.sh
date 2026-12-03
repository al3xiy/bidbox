#!/usr/bin/env bash
# Phase 0 host preparation for an Ubuntu/Debian VM. Review before running.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOST_DOC="${ROOT}/docs/HOST.md"

echo "== recording host specifications =="
{
  echo "# Host specification"
  echo
  echo "Recorded: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo '```'
  uname -a || true
  echo
  echo "CPUs: $(nproc)"
  grep -m1 'model name' /proc/cpuinfo || true
  echo
  free -h
  echo
  df -h /
  echo '```'
} > "${HOST_DOC}"
cat "${HOST_DOC}"

if ! swapon --show | grep -q .; then
  echo "== creating 4G swap at /swapfile =="
  sudo fallocate -l 4G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  if ! grep -q '^/swapfile ' /etc/fstab; then
    echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
  fi
else
  echo "== swap already present =="
  swapon --show
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "== installing Docker =="
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER" || true
fi

if command -v ufw >/dev/null 2>&1; then
  echo "== opening VM firewall ports 80 and 443 =="
  sudo ufw allow 80/tcp || true
  sudo ufw allow 443/tcp || true
  sudo ufw --force enable || true
  sudo ufw status || true
else
  echo "ufw is not installed; open TCP 80 and 443 in the VM firewall manually."
fi

cat <<'EOF'

Next steps:
1. Open TCP 80 and 443 in the cloud network security list as well as the VM firewall.
2. Point DOMAIN in deployment/.env at the VM public IP, e.g.
   bidbox.203.0.113.10.sslip.io
3. cp deployment/.env.example deployment/.env and change every secret.
4. python scripts/fetch_regulations.py
5. docker compose -f deployment/docker-compose.yml up -d --build
EOF
