#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="$(python3 -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("'"${REPO_DIR}"'/pyproject.toml").read_text())["project"]["version"])')"
PKG_NAME="brewbyproxy"
DIST_DIR="${REPO_DIR}/dist"
STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "${STAGE_DIR}"' EXIT

mkdir -p \
  "${DIST_DIR}" \
  "${STAGE_DIR}/DEBIAN" \
  "${STAGE_DIR}/opt/brewbyproxy" \
  "${STAGE_DIR}/lib/systemd/system"

# Copy application source (excluding caches)
cp -r "${REPO_DIR}/src" "${STAGE_DIR}/opt/brewbyproxy/"
find "${STAGE_DIR}/opt/brewbyproxy" -type d -name "__pycache__" -exec rm -rf {} +
cp "${REPO_DIR}/pyproject.toml" "${REPO_DIR}/README.md" "${STAGE_DIR}/opt/brewbyproxy/"

# Ship env template under /opt/brewbyproxy and install /etc/default/brewbyproxy in postinst
# only if missing (avoids non-interactive dpkg conffile prompts during unattended OTA upgrades)
cp "${REPO_DIR}/systemd/brewbyproxy.env.example" "${STAGE_DIR}/opt/brewbyproxy/brewbyproxy.env.example"
chmod 0644 "${STAGE_DIR}/opt/brewbyproxy/brewbyproxy.env.example"
cp "${REPO_DIR}/systemd/brewbyproxy.service" "${STAGE_DIR}/lib/systemd/system/brewbyproxy.service"
chmod 0644 "${STAGE_DIR}/lib/systemd/system/brewbyproxy.service"

cat > "${STAGE_DIR}/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Maintainer: BarYamin <noreply@github.com>
Depends: bluez, python3 (>= 3.10), python3-venv, python3-pip
Replaces: bookoo-lm-pi (<< 2.0.0)
Conflicts: bookoo-lm-pi (<< 2.0.0)
Provides: bookoo-lm-pi
Description: BrewByProxy — Headless BLE scale proxy for La Marzocco Linea Mini
 Always-on Bluetooth Low Energy scale proxy with a permanent static public MAC
 on Raspberry Pi / Linux, relaying live weight (up to 20 Hz), auto-tare, timer
 commands, shot telemetry, and Home Assistant integration for Brew-by-Weight.
EOF

cat > "${STAGE_DIR}/DEBIAN/postinst" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" != "configure" ]]; then
  exit 0
fi

INSTALL_DIR="/opt/brewbyproxy"
STATE_DIR="/var/lib/brewbyproxy"
ENV_FILE="/etc/default/brewbyproxy"
BT_CONF="/etc/bluetooth/main.conf"

LEGACY_INSTALL_DIR="/opt/bookoo-lm-pi"
LEGACY_STATE_DIR="/var/lib/bookoo-lm-pi"
LEGACY_ENV_FILE="/etc/default/bookoo-lm-pi"
MIGRATION_MARKER="${STATE_DIR}/.migrated_from_bookoo_lm_pi"

mkdir -p "${STATE_DIR}"
chmod 0700 "${STATE_DIR}"

# Migrate legacy bookoo-lm-pi state, config, and clean up old system artifacts once
if [[ -d "${LEGACY_STATE_DIR}" || -f "${LEGACY_ENV_FILE}" || -d "${LEGACY_INSTALL_DIR}" || -f "/etc/systemd/system/bookoo-lm-bridge.service" ]]; then
  if [[ -d /run/systemd/system ]]; then
    systemctl disable --now bookoo-lm-bridge.service 2>/dev/null || true
  fi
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
    if [[ -f "${STATE_DIR}/auth.json" ]]; then
      chmod 0600 "${STATE_DIR}/auth.json"
    fi
    date -u +"%Y-%m-%dT%H:%M:%SZ" > "${MIGRATION_MARKER}"
    chmod 0600 "${MIGRATION_MARKER}"
  fi

  if [[ -f "${LEGACY_ENV_FILE}" ]]; then
    # Preserve user customizations from legacy /etc/default/bookoo-lm-pi and update default repo slug
    sed -E \
      -e 's|^([[:space:]]*GITHUB_REPO[[:space:]]*=[[:space:]]*)BarYamin/bookoo-lm-pi([[:space:]]*)$|\1BarYamin/BrewByProxy\2|I' \
      -e 's|bookoo-lm-bridge|brewbyproxy|g' \
      "${LEGACY_ENV_FILE}" > "${ENV_FILE}"
    chmod 0644 "${ENV_FILE}"
    rm -f "${LEGACY_ENV_FILE}"
  fi

  rm -rf "${LEGACY_STATE_DIR}" "${LEGACY_INSTALL_DIR}"
  echo "Migrated legacy bookoo-lm-pi state/config into ${STATE_DIR} and cleaned old artifacts."
fi

# Install default /etc/default/brewbyproxy on fresh installs without clobbering existing config
if [[ ! -f "${ENV_FILE}" && -f "${INSTALL_DIR}/brewbyproxy.env.example" ]]; then
  mkdir -p "$(dirname "${ENV_FILE}")"
  cp "${INSTALL_DIR}/brewbyproxy.env.example" "${ENV_FILE}"
  chmod 0644 "${ENV_FILE}"
fi

# Migrate legacy default ADVERTISE_NAME (LMZ-BREWBYPROXY / LMZ-BBPRXY) -> auto (LMZ-<MAC postfix>)
# Never touches custom user names (e.g. LMZ-BOOKOO, LMZ-B00K00, LMZ-112233)
if [[ -f "${ENV_FILE}" ]]; then
  sed -i -E 's|^([[:space:]]*ADVERTISE_NAME[[:space:]]*=[[:space:]]*)(LMZ-BREWBYPROXY|LMZ-BBPRXY)([[:space:]]*)$|\1auto\3|' "${ENV_FILE}"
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
  if [[ -d /run/systemd/system ]]; then
    systemctl restart avahi-daemon 2>/dev/null || true
  fi
  echo "Migrated hostname bookoo-bridge -> brewbyproxy (mDNS: brewbyproxy.local)."
fi

# Configure BlueZ for permanent static public MAC + fast reconnect out of standby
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
if [[ -d /etc/systemd/system ]]; then
  BLUETOOTHD_BIN="/usr/libexec/bluetooth/bluetoothd"
  if [[ ! -x "${BLUETOOTHD_BIN}" && -x "/usr/lib/bluetooth/bluetoothd" ]]; then
    BLUETOOTHD_BIN="/usr/lib/bluetooth/bluetoothd"
  fi
  mkdir -p /etc/systemd/system/bluetooth.service.d
  printf '[Service]\nExecStart=\nExecStart=%s --noplugin=mcp,vcp,bap,bass,csip,a2dp,avrcp,sap\n' \
    "${BLUETOOTHD_BIN}" > /etc/systemd/system/bluetooth.service.d/no-audio.conf
fi

# Create/update isolated Python virtualenv
if [[ ! -d "${INSTALL_DIR}/.venv" ]]; then
  python3 -m venv "${INSTALL_DIR}/.venv"
fi
"${INSTALL_DIR}/.venv/bin/pip" install --upgrade pip >/dev/null
"${INSTALL_DIR}/.venv/bin/pip" install --no-cache-dir --upgrade --upgrade-strategy eager "${INSTALL_DIR}"

if [[ -d /run/systemd/system ]]; then
  systemctl daemon-reload
  systemctl enable bluetooth >/dev/null 2>&1 || true
  systemctl stop brewbyproxy.service 2>/dev/null || true  # never restart bluetoothd under a live link
  systemctl restart bluetooth || true
  systemctl enable brewbyproxy.service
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
fi
EOF
chmod 0755 "${STAGE_DIR}/DEBIAN/postinst"

cat > "${STAGE_DIR}/DEBIAN/prerm" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == "remove" || "${1:-}" == "deconfigure" ]]; then
  if [[ -d /run/systemd/system ]]; then
    systemctl disable --now brewbyproxy.service 2>/dev/null || true
  fi
fi
EOF
chmod 0755 "${STAGE_DIR}/DEBIAN/prerm"

cat > "${STAGE_DIR}/DEBIAN/postrm" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

case "${1:-}" in
  remove)
    rm -rf /opt/brewbyproxy/.venv
    ;;
  purge)
    rm -rf /opt/brewbyproxy /var/lib/brewbyproxy /etc/default/brewbyproxy
    ;;
esac

if [[ -d /run/systemd/system ]]; then
  systemctl daemon-reload || true
fi
EOF
chmod 0755 "${STAGE_DIR}/DEBIAN/postrm"

# Sanity-check maintainer scripts before packing
bash -n "${STAGE_DIR}/DEBIAN/postinst" "${STAGE_DIR}/DEBIAN/prerm" "${STAGE_DIR}/DEBIAN/postrm"

OUT_DEB="${DIST_DIR}/${PKG_NAME}_${VERSION}_all.deb"
dpkg-deb --root-owner-group --build "${STAGE_DIR}" "${OUT_DEB}"
echo "Built ${OUT_DEB}"
dpkg-deb --info "${OUT_DEB}"
dpkg-deb --contents "${OUT_DEB}"
