#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run with sudo: sudo ./uninstall.sh"
  exit 1
fi

echo "==> Stopping and removing brewbyproxy.service (and any legacy bookoo-lm-bridge.service)..."
systemctl disable --now brewbyproxy.service 2>/dev/null || true
systemctl disable --now bookoo-lm-bridge.service 2>/dev/null || true
rm -f /etc/systemd/system/brewbyproxy.service /etc/systemd/system/bookoo-lm-bridge.service
systemctl daemon-reload

echo "==> Removing /opt/brewbyproxy (keeping /etc/default/brewbyproxy & /var/lib/brewbyproxy)..."
rm -rf /opt/brewbyproxy /opt/bookoo-lm-pi
echo "Done. To also delete config/state: sudo rm -rf /etc/default/brewbyproxy /var/lib/brewbyproxy"
