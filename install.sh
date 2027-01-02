#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run with sudo: sudo ./install.sh"
  exit 1
fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="/opt/brewbyproxy"
STATE_DIR="/var/lib/brewbyproxy"
ENV_FILE="/etc/default/brewbyproxy"
SERVICE_FILE="/etc/systemd/system/brewbyproxy.service"
BT_CONF="/etc/bluetooth/main.conf"

LEGACY_INSTALL_DIR="/opt/bookoo-lm-pi"
LEGACY_STATE_DIR="/var/lib/bookoo-lm-pi"
LEGACY_ENV_FILE="/etc/default/bookoo-lm-pi"
MIGRATION_MARKER="${STATE_DIR}/.migrated_from_bookoo_lm_pi"

echo "==> Installing system dependencies (BlueZ + Python venv)..."
apt-get update -qq
apt-get install -y --no-install-recommends bluez python3 python3-venv python3-pip

echo "==> Configuring BlueZ for static public MAC + fast reconnect..."
if [[ -f "${BT_CONF}" ]]; then
  cp -n "${BT_CONF}" "${BT_CONF}.bak" || true
  if grep -Eq '^[#[:space:]]*Privacy[[:space:]]*=' "${BT_CONF}"; then
    sed -i -E 's/^[#[:space:]]*Privacy[[:space:]]*=.*/Privacy = off/' "${BT_CONF}"
  else
    printf '\n[General]\nPrivacy = off\n' >> "${BT_CONF}"
  fi
  if grep -Eq '^[#[:space:]]*FastConnectable[[:space:]]*=' "${BT_CONF}"; then
    sed -i -E 's/^[#[:space:]]*FastConnectable[[:space:]]*=.*/FastConnectable = true/' "${BT_CONF}"
  else
    printf 'FastConnectable = true\n' >> "${BT_CONF}"
  fi
  if grep -Eq '^[#[:space:]]*Experimental[[:space:]]*=' "${BT_CONF}"; then
    sed -i -E 's/^[#[:space:]]*Experimental[[:space:]]*=.*/Experimental = false/' "${BT_CONF}"
  else
    printf 'Experimental = false\n' >> "${BT_CONF}"
  fi
  if grep -Eq '^[#[:space:]]*Channels[[:space:]]*=' "${BT_CONF}"; then
    sed -i -E 's/^[#[:space:]]*Channels[[:space:]]*=.*/Channels = 1/' "${BT_CONF}"
  fi
  if grep -Eq '^[#[:space:]]*ControllerMode[[:space:]]*=' "${BT_CONF}"; then
    sed -i -E 's/^[#[:space:]]*ControllerMode[[:space:]]*=.*/ControllerMode = le/' "${BT_CONF}"
  else
    printf 'ControllerMode = le\n' >> "${BT_CONF}"
  fi
fi

# Disable BlueZ audio/media plugins (mcp/vcp/bap/a2dp/avrcp/sap) so Experimental=true
# does not stall Android GATT setup with Media Control reads or expose Volume Control (0x1844).
BLUETOOTHD_BIN="/usr/libexec/bluetooth/bluetoothd"
if [[ ! -x "${BLUETOOTHD_BIN}" && -x "/usr/lib/bluetooth/bluetoothd" ]]; then
  BLUETOOTHD_BIN="/usr/lib/bluetooth/bluetoothd"
fi
mkdir -p /etc/systemd/system/bluetooth.service.d
cat > /etc/systemd/system/bluetooth.service.d/no-audio.conf <<EOF
[Service]
ExecStart=
ExecStart=${BLUETOOTHD_BIN} --noplugin=mcp,vcp,bap,bass,csip,a2dp,avrcp,sap
EOF

systemctl daemon-reload
systemctl enable bluetooth

mkdir -p "${INSTALL_DIR}" "${STATE_DIR}"
chmod 0700 "${STATE_DIR}"

# Migrate legacy bookoo-lm-pi state/config and clean up older artifacts if present
if [[ -d "${LEGACY_STATE_DIR}" || -f "${LEGACY_ENV_FILE}" || -d "${LEGACY_INSTALL_DIR}" || -f "/etc/systemd/system/bookoo-lm-bridge.service" ]]; then
  echo "==> Migrating legacy bookoo-lm-pi installation to BrewByProxy..."
  systemctl disable --now bookoo-lm-bridge.service 2>/dev/null || true
  rm -f /etc/systemd/system/bookoo-lm-bridge.service /lib/systemd/system/bookoo-lm-bridge.service
  if [[ -d "${LEGACY_STATE_DIR}" && ! -f "${MIGRATION_MARKER}" ]]; then
    for item in "${LEGACY_STATE_DIR}"/*; do
      [[ -e "${item}" ]] || continue
      base="$(basename "${item}")"
      [[ "${base}" == "ota" ]] && continue
      if [[ ! -e "${STATE_DIR}/${base}" ]]; then
        cp -a "${item}" "${STATE_DIR}/${base}"
      fi
    done
    [[ -f "${STATE_DIR}/auth.json" ]] && chmod 0600 "${STATE_DIR}/auth.json"
    date -u +"%Y-%m-%dT%H:%M:%SZ" > "${MIGRATION_MARKER}"
    chmod 0600 "${MIGRATION_MARKER}"
  fi
  if [[ -f "${LEGACY_ENV_FILE}" && ! -f "${ENV_FILE}" ]]; then
    sed -E \
      -e 's|^([[:space:]]*GITHUB_REPO[[:space:]]*=[[:space:]]*)BarYamin/bookoo-lm-pi([[:space:]]*)$|\1BarYamin/BrewByProxy\2|I' \
      -e 's|bookoo-lm-bridge|brewbyproxy|g' \
      "${LEGACY_ENV_FILE}" > "${ENV_FILE}"
    chmod 0644 "${ENV_FILE}"
    rm -f "${LEGACY_ENV_FILE}"
  fi
  rm -rf "${LEGACY_STATE_DIR}" "${LEGACY_INSTALL_DIR}"
fi

# Migrate legacy default hostname bookoo-bridge -> brewbyproxy (never touches custom hostnames)
CURRENT_HOSTNAME="$(hostname 2>/dev/null || cat /etc/hostname 2>/dev/null || true)"
if [[ "${CURRENT_HOSTNAME}" == "bookoo-bridge" ]]; then
  if command -v hostnamectl >/dev/null 2>&1 && [[ -d /run/systemd/system ]]; then
    hostnamectl set-hostname brewbyproxy 2>/dev/null || true
  else
    printf 'brewbyproxy\n' > /etc/hostname 2>/dev/null || true
    hostname brewbyproxy 2>/dev/null || true
  fi
  if [[ -f /etc/hosts ]]; then
    sed -i -E 's/\bbookoo-bridge\b/brewbyproxy/g' /etc/hosts 2>/dev/null || true
  fi
  systemctl restart avahi-daemon 2>/dev/null || true
  echo "==> Migrated hostname bookoo-bridge -> brewbyproxy (mDNS: brewbyproxy.local)"
fi

echo "==> Installing BrewByProxy into ${INSTALL_DIR}..."
rm -rf "${INSTALL_DIR}/src"
cp -r "${REPO_DIR}/src" "${REPO_DIR}/pyproject.toml" "${REPO_DIR}/README.md" "${INSTALL_DIR}/"

if [[ ! -d "${INSTALL_DIR}/.venv" ]]; then
  python3 -m venv "${INSTALL_DIR}/.venv"
fi
"${INSTALL_DIR}/.venv/bin/pip" install --upgrade pip >/dev/null
"${INSTALL_DIR}/.venv/bin/pip" install --no-cache-dir --upgrade --upgrade-strategy eager "${INSTALL_DIR}"

if [[ ! -f "${ENV_FILE}" ]]; then
  cp "${REPO_DIR}/systemd/brewbyproxy.env.example" "${ENV_FILE}"
  chmod 644 "${ENV_FILE}"
fi

echo "==> Installing and starting systemd service..."
cp "${REPO_DIR}/systemd/brewbyproxy.service" "${SERVICE_FILE}"
systemctl daemon-reload
systemctl enable brewbyproxy.service
# Restart bluetoothd (new config) only while the bridge is stopped: restarting it under a live scale
# link can leave BlueZ with a stale "Connected" device (see bluez_recovery.py). Keeps downtime short.
systemctl stop brewbyproxy.service 2>/dev/null || true
systemctl restart bluetooth
systemctl restart brewbyproxy.service

sleep 2
BT_MAC="$(bluetoothctl show 2>/dev/null | awk '/Controller /{print $2; exit}' || true)"
MAC_SUFFIX="$(printf '%s' "${BT_MAC}" | tr -d ':' | tr '[:lower:]' '[:upper:]' | tail -c 6)"

echo ""
echo "============================================================"
echo " BrewByProxy is installed and running!"
echo " Static BLE MAC : ${BT_MAC:-check bluetoothctl show}"
echo " Advertise Name : LMZ-${MAC_SUFFIX:-XXXXXX} (default MAC postfix; locked in portal)"
echo " Web Portal     : http://brewbyproxy.local"
echo " Config file    : ${ENV_FILE}"
echo " Live logs      : sudo journalctl -u brewbyproxy -f"
echo "============================================================"
