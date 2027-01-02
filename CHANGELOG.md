# Changelog

All notable changes to **BrewByProxy** (formerly `bookoo-lm-pi`) are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.5] - 2027-01-02

> [!WARNING]
> **BREAKING CHANGE — Re-pairing required for stations using the previous `LMZ-BREWBYPROXY` or `LMZ-BBPRXY` defaults:**
> The default advertised BLE name is now derived automatically from your Raspberry Pi's static public BLE MAC address (**`LMZ-<last 6 hex digits>`**, e.g. `LMZ-112233`) to match real La Marzocco Connected Scales.
> - **Why:** Custom non-MAC names can be detected and paired into a Coffee Station in the La Marzocco app, only for the Coffee Station to disappear from the app on its own shortly afterward.
> - **Affected setups:** Stations using the legacy `LMZ-BREWBYPROXY` (v2.0.0–v2.0.3) or `LMZ-BBPRXY` (v2.0.4) defaults automatically migrate to `ADVERTISE_NAME=auto` (`LMZ-<MAC postfix>`) and **must be re-paired** once in the La Marzocco app (*Coffee Station → Add / Pair Scale → `LMZ-<MAC>`*).
> - **Unaffected setups:** Existing custom 10-character names (such as `LMZ-BOOKOO` or `LMZ-B00K00`) are preserved automatically, though switching to the MAC-postfix default is recommended if you experience Coffee Station dropouts.

### Breaking Changes
- **Default BLE name derived from Pi BLE MAC postfix (`LMZ-<MAC>`) (`ble/acaia_protocol.py`, `ble/bluez_gatt.py`, `main.py`, `packaging/build-deb.sh`):** Changed `ADVERTISE_NAME` default to `auto`, automatically deriving `LMZ-<last 6 uppercase hex digits of adapter MAC>` (matching real La Marzocco Connected Scales and Device Information Service `0x2A25`) instead of a hardcoded non-hex name. Automatically migrates legacy `LMZ-BREWBYPROXY` and `LMZ-BBPRXY` defaults to `auto` while preserving existing custom 10-character names (such as `LMZ-BOOKOO` or `LMZ-B00K00`).

### Changed
- **BLE name editing locked by default with disclaimer (Web Portal `Brew` tab):** Locked the advertised BLE name input by default behind an **Unlock** control that displays a disclaimer warning that custom non-MAC names may pair into a La Marzocco Coffee Station and later cause the Coffee Station to disappear from the app on its own, alongside a **Reset to MAC Default** (`POST /api/config {"advertise_name": "auto"}`) action.

## [2.0.4] - 2026-12-31

> [!WARNING]
> **BREAKING CHANGE — Re-pairing required for stations using the previous `LMZ-BREWBYPROXY` default (or any non-`LMZ-XXXXXX` name):**
> The default advertised BLE name has changed from `LMZ-BREWBYPROXY` to **`LMZ-BBPRXY`**, and BrewByProxy now strictly enforces the La Marzocco **`LMZ-XXXXXX`** format (exact `LMZ-` prefix + 6 printable ASCII characters, 10 characters total).
> - **Affected setups:** Existing coffee stations paired with `LMZ-BREWBYPROXY` (the v2.0.0–v2.0.3 default) or any custom name shorter/longer than 10 characters will automatically migrate to **`LMZ-BBPRXY`** on upgrade and **must be re-paired** once in the La Marzocco app (*Scale → Pair Scale → `LMZ-BBPRXY`*).
> - **Unaffected setups:** Migrated or custom setups already using a valid 10-character `LMZ-XXXXXX` name (such as `LMZ-BOOKOO` or `LMZ-B00K00`) are preserved automatically with no re-pairing needed.

### Breaking Changes
- **Default BLE name changed to `LMZ-BBPRXY` & strict `LMZ-XXXXXX` format enforced (`ble/acaia_protocol.py`, `ble/bluez_dbus.py`, `ble/bluez_gatt.py`, `web/server.py`, `main.py`, Web Portal):** Enforces the exact 10-character La Marzocco `LMZ-XXXXXX` format (`LMZ-` + 6 printable ASCII characters) across BLE GATT/advertising, CLI `--name`, `POST /api/config` (`400 Bad Request` on invalid names), and the Web Portal UI. Existing `/etc/default/brewbyproxy` files with `ADVERTISE_NAME=LMZ-BREWBYPROXY` automatically migrate to `LMZ-BBPRXY` on upgrade, and any invalid legacy name in `state.json` or env logs a warning and falls back to `LMZ-BBPRXY`.

## [2.0.3] - 2026-12-30

### Added
- **Bluetooth Comms pause/resume toggle (System tab, `POST /api/config {"bluetooth_enabled": bool}`):** Lets you turn off all BLE scale connections, scanning, and Linea Mini advertising from the Web Portal while keeping the Web Portal, shot history, logs, and OTA online — persisted across restarts and ideal when testing another BrewByProxy instance nearby without BLE pairing collisions.
- **Timemore Black Mirror Dot (`TES017`) & Basic 3 Link (`TES016`) scale driver (`scales/timemore/open_scale_protocol.py`, `scales/timemore/open_scale_client.py`):** Implemented from TIMEMORE's official [open-scale-protocol](https://github.com/TIMEMORE-COFFEE/open-scale-protocol) (`0xFFF0` / `0xFFF1` / `0xFFF2`, `0xA55A` framing with CRC-16/IBM; `SCALE_TYPE=timemore` or discovered automatically under `auto`). Supports 10 Hz weight, native flow & timer, battery, tare, timer start/stop/reset, remote power-off (`0x0B`), auto-shutdown on Linea Mini standby, app release, automatic grams enforcement on connect, and Brew-by-Weight safety drops on non-gram (`oz`) or overload frames.
- **Supported Scales & Validation Status table (`README.md`):** Clearly documents every supported scale, its `SCALE_TYPE`, capabilities, and hardware validation status (marking BOOKOO Mini as hardware-validated by `@BarYamin`, Felicita Arc as validated by `@thiesschneider`, and spec-based drivers as awaiting community hardware confirmation).

### Changed
- **BOOKOO Ultra firmware checks switched to plain JSON API (`scales/bookoo/firmware.py`):** Replaced the Nordic DFU `.zip` download & hand-rolled protobuf parser with BOOKOO's official `getDeviceVersionData?device=weight_ultra_scale` JSON endpoint — removing all binary/protobuf parsing and surfacing full English release notes for BOOKOO Ultra alongside Mini.
- **Modular package structure (`src/brewbyproxy/`):** Reorganized the flat `src/brewbyproxy/` layout into domain subpackages — `scales/` (with per-brand driver packages `scales/bookoo/`, `scales/felicita/`, `scales/timemore/`), `ble/`, `brew/`, `web/` (including `web/static/`), and `system/` — while keeping the `brewbyproxy` CLI entry point, `.deb` packaging, APIs, and Home Assistant integration 100% unchanged.
- **Scale-agnostic unpaired default (`scales/registry.py`, `scales/base.py`, `main.py`, `web/static/portal_core.js`):** When `SCALE_TYPE=auto` and no scale is paired (or after clicking **Forget Scale**), the bridge now runs a neutral `UnboundScaleClient` (`scale_type="none"`, `display_name="Scale"`, all brand-specific capabilities hidden) instead of defaulting to `"bookoo"`. Portal scans still discover all registered scale drivers and seamlessly switch backends on pair; legacy pre-v2.0.0 `state.json` files with a bound MAC and no `scale_type` still resolve to `"bookoo"` for backwards compatibility.
- **Automatic beta release pruning (`release.yml`, `packaging/prune-beta-releases.py`):** Automatically prunes older beta GitHub Releases (keeping the latest 2 during a beta cycle and removing all superseded prereleases when a stable release publishes, without deleting protected git tags).

## [2.0.2] - 2026-12-27

### Added
- **Smart Flush Filter (Experimental, Labs tab):** Optional cup-presence & 1st-drop live-view heuristic (`smart_flush_filter`, default OFF) that tracks cup placement/taring/removal (`cup_present`) and defers switching the Web Portal's Live Extraction card, dose progress bar, and brewing icon during pre-brew or post-brew flushes until either a cup is detected (`>= 35 g`) or 1st drop lands. Backend `ShotTracker` always records from `t = 0.0 s` so zero shots or extraction curves are ever missed.
- **First-session "NEW" feature indicators (Web Portal):** Replaces the sticky amber `Labs` tab dot with non-sticky, first-session-only cyan tab dots + inline `NEW` option pills (`localStorage` + `sessionStorage`) whenever a version introduces new toggles or controls. Brand-new installs seed silently; clicking the tab clears its dot immediately and closing the session clears the badge permanently.
- **In-portal OTA version changelog (`ota_updater.py`, System tab):** Exposes trimmed GitHub Release notes (`release_notes` + validated `html_url`) in `/api/status` and displays a collapsible "What's new in vX.Y.Z" changelog card in **System → Software Update (OTA)** whenever an update is available (rendered with pure DOM nodes, zero `innerHTML`).
- **Optional shot webhook (`SHOT_WEBHOOK_URL`, `shot_webhook.py`):** When set, every finished shot is POSTed as JSON (`{"event": "shot_completed", "version": …, "shot": {…}}`, the same shot object as `GET /api/shots`, including the curve) to the given `http://` or `https://` URL, so companion apps and loggers get shots without polling. Delivery runs in the background with a 5 s timeout and one retry after a network error or 5xx (redirects are not followed, 3xx/4xx are not retried); a slow or unreachable receiver never affects shot tracking or the Linea Mini link, and only the URL's scheme and host are logged. Off by default.

### Changed
- **Live / Last Shot card layout (`portal.html`):** Moved the extraction graph (`shotCurve` + zoom controls & legend) above the 2×2 shot stats grid so the live curve is immediately visible without scrolling.
- **Scale-agnostic API, auth & branding cleanup (100% backwards-compatible):**
  - Added canonical top-level `"scale"` JSON object in `/api/status` & `/api/events` (retaining `"bookoo"` as a backwards-compatible alias), canonical `/api/scale/*` REST routes (with `/api/bookoo/*` aliases), and `BrewByProxy-HMAC` auth + `brewbyproxy_session` cookie (accepting legacy `Bookoo-HMAC` & `bookoo_session`, with automatic scheme/path negotiation in Home Assistant for older bridges).
  - Cleaned up stray BOOKOO-only copy across `README.md`, `SECURITY.md`, module docstrings, Web Portal pre-load defaults & toasts, Lovelace card picker (`BrewByProxy Shot Curve`), HA device manufacturer (`BrewByProxy`), and generic Python internals (`update_scale_measurement`, `mark_scale_disconnected`, `scale_mac`/`scale_name` in `state.json`).
- **Home Assistant entity unique IDs (`custom_components/brewbyproxy/`):** Renamed the 14 legacy `bookoo_*` entity unique IDs (`bookoo_connected`, `bookoo_battery`, `bookoo_released`, `bookoo_bbw_compatible`, `bookoo_tare`, `bookoo_tare_start`, `bookoo_shutdown`, `bookoo_buzzer_level`, `bookoo_standby_minutes`, `bookoo_flow_smoothing`, `bookoo_release`, `bookoo_fast_startup`, `bookoo_touch_guard`, `bookoo_scale_mode_select`) to `scale_*`. Existing HA users upgrading via Marketplace/HACS should remove stale unavailable `bookoo_*` entities (or remove and re-add the BrewByProxy integration) and update any automations referencing `binary_sensor.*_bookoo_scale_connected` to `binary_sensor.*_scale_connected`.
- **Home Assistant Marketplace manifest (`hacs.json`):** Removed the deprecated `render_readme` key for clean Home Assistant Marketplace compatibility.

### Fixed
- **Stuck `Live · Brewing` card after empty flush (`portal_core.js`):** Fixed a `ReferenceError` when exiting live extraction mode (`loadShots(true)` -> `renderSelectedShot()` / `fetchShotHistory()`) that left the shot card stuck on `Live · Brewing` after a post-brew flush when `last_shot.id` had not changed.

## [2.0.1] - 2026-12-27

### Fixed
- **`install-deb.sh` release JSON parsing (#10):** Replaced `printf ... | python3 - <<'PY'` (where the heredoc overrode the piped release JSON on stdin and failed with `JSONDecodeError`) with `python3 -c "${PY_RESOLVER}"` so piped JSON reaches `sys.stdin` cleanly across all channels and versions.
- **Prevent `btmgmt` startup hang under `systemd` & start Web Portal first (#11):** Run `btmgmt` / `hcitool` subprocesses in `bluez_gatt.py` (and diagnostic probes in `diagnostics.py`) with `stdin=PIPE` kept open until exit and a strict timeout (killing stalled subprocesses and falling back cleanly to BlueZ D-Bus `LEAdvertisement1` on Debian 13 / BlueZ 5.82), and start `WebPortalServer` + mDNS before awaiting `lm_server.start()` in `main.py` so the Web Portal stays reachable even if Bluetooth initialization stalls.

## [2.0.0] - 2026-12-26

### Added
- **BrewByProxy visual branding:** Added the top-level `README.md` hero banner (`docs/assets/brewbyproxy-banner.jpg`) and canonical vector emblem (`docs/assets/brewbyproxy-icon.svg`), served unauthenticated Web Portal favicons and app icons (`/favicon.svg`, `/favicon.ico`, `/apple-touch-icon.png`) with dark `theme-color` metadata in `portal.html` & `unlock.html`, and shipped aligned Home Assistant integration brand icons (`custom_components/brewbyproxy/brand/{icon,icon@2x,dark_icon,dark_icon@2x}.png`).
- **Felicita scale driver (Arc / Incline / Parallel):** `FelicitaBleClient` (`felicita_client.py`) subclasses `BaseScaleClient` and registers `FELICITA_DRIVER` (`SCALE_TYPE=felicita`; found by `auto` scans). It decodes the `0xFFE1` weight frames (weight, unit, battery; `felicita_protocol.py`), estimates flow with `ScaleFlowEstimator`, and sends the Felicita `T` / `R` / `S` / `C` commands for tare and timer. Its `ScaleCapabilities` enable only tare, timer and app release, so the portal and Home Assistant hide every BOOKOO-only control. Frames in a unit other than grams are dropped (never passed to Brew-by-Weight as grams). Generic portal texts (status, toasts, Scan button) now use the active scale's name. Home Assistant's `Scale BBW mode ready`, `Scale mode` and `Scale firmware` entities are unavailable when the scale lacks `modes` / `firmware_check`.
- **Compact connection status in the header (Web Portal):** The `Connection Status` card is replaced by a compact icon capsule next to the title (scale + Linea Mini icons), visible on every tab. Both devices share one state language: white icon + green dot = connected, slowly breathing grey icon = asleep / standby, amber dot = needs attention (no scale paired, or released for the phone app), dim icon = not connected. The scale's display window shows the battery level, and a bolt badge replaces the green dot when it is time to charge (amber below 20 %, pulsing red below 10 %); the exact percentage is in the tooltip and the details. The Linea Mini icon shows animated drips while a shot runs. Animations respect `prefers-reduced-motion`. Clicking it expands the scale and Linea Mini rows plus debug details (scale state, MAC, last-scan RSSI, flow source, Mini state, advertised name, bridge BLE MAC, LM BBW mode, notify transport, standby mode, BLE debug) with a **Copy** button; the open/closed state is remembered per browser. `/api/status` adds `bookoo.rssi`.
- **Developer scale driver guide & screenshot generator:** Added `docs/ADDING_A_SCALE_DRIVER.md` documenting the 3-file `BaseScaleClient` driver blueprint and Brew-by-Weight safety checklist, plus `scripts/capture_screenshots.py` and `.github/workflows/screenshots.yml` for reproducible 5-tab Web Portal screenshots.

### Changed
- **Rebranded & migrated to `BrewByProxy` (`v2.0.0`):**
  - Renamed the repository, Python package (`brewbyproxy`), Debian package (`brewbyproxy_<ver>_all.deb`), systemd unit (`brewbyproxy.service`), config/state paths (`/etc/default/brewbyproxy`, `/var/lib/brewbyproxy`, `/opt/brewbyproxy`), Web Portal titles (`BrewByProxy`), default BLE name (`LMZ-BREWBYPROXY` for fresh installs), and Home Assistant HACS integration (`custom_components/brewbyproxy` + `brewbyproxy-shot-card`).
  - Added automatic mDNS advertisement (`mdns.py` publishing `_http._tcp` **`BrewByProxy`** and `brewbyproxy.local` via Avahi D-Bus) plus automatic legacy hostname migration (`bookoo-bridge` → `brewbyproxy` in `postinst` and `install.sh`, without touching custom hostnames).
  - Added automatic in-place migration from legacy `bookoo-lm-pi` installs (`Replaces`/`Conflicts`/`Provides: bookoo-lm-pi` + `postinst` migration of `state.json`, `auth.json`, `shots.json`, and `/etc/default/bookoo-lm-pi` with `GITHUB_REPO` updated to `BarYamin/BrewByProxy`), automatically cleaning up legacy `/opt/bookoo-lm-pi`, `/var/lib/bookoo-lm-pi`, `/etc/default/bookoo-lm-pi`, and `bookoo-lm-bridge.service` artifacts.
  - Preserved existing saved `ADVERTISE_NAME`, `SCALE_MAC`/`BOOKOO_MAC` env support, and `state.json` schema so migrated Linea Mini & scale pairings continue working seamlessly.

### Fixed
- **Unattended OTA `dpkg` conffile stall (`build-deb.sh`, `ota_updater.py`, `install-deb.sh`):** Shipped `brewbyproxy.env.example` under `/opt/brewbyproxy/` (installing `/etc/default/brewbyproxy` in `postinst` only if missing, instead of as a `DEBIAN/conffiles` entry) and passed `--force-confdef --force-confold` to `apt-get install`, preventing non-interactive `dpkg` conffile prompts from silently aborting OTA upgrades when the env template changes.

## [1.5.35] - 2026-12-26

### Added
- **BrewByProxy migration prep (OTA & installer):** Forward-compatible dual-repo (`BarYamin/bookoo-lm-pi` + `BarYamin/BrewByProxy`, fail-closed) and dual-package (`bookoo-lm-pi_*.deb` + `brewbyproxy_*.deb`) support in `ota_updater.py` and `install-deb.sh` so existing Pis can 1-click OTA-migrate cleanly when the repository and package transition to `BrewByProxy`.

### Changed
- **Modularized BlueZ GATT layer, Web Portal JS & test suite:** Split `bluez_gatt.py` into `bluez_dbus.py` (D-Bus GATT/Advertising schema & payload builders) and `bluez_gatt.py` (`LineaMiniBluezServer`), split `src/bookoo_lm_pi/static/portal.js` into 5 focused fragments (`portal_core.js`, `portal_charts.js`, `portal_scale.js`, `portal_brew.js`, `portal_system.js`) concatenated cleanly at startup into `PORTAL_HTML`, and split the monolithic `tests/test_bridge.py` into 7 domain-focused test modules (`test_protocols_and_ble.py`, `test_bookoo_client.py`, `test_state_machine.py`, `test_shot_tracker.py`, `test_web_server.py`, `test_portal_auth.py`, `test_ota_and_firmware.py`).
- **Vendored `fast-sha256` (`v1.3.0`, Unlicense) for Web Portal auth (`auth.js`):** Replaced our custom pure-JS SHA-256/HMAC/PBKDF2 implementation with the audited, SHA-256-pinned `fast-sha256.min.js` (6.3 KB) fallback for plain LAN HTTP origins, while keeping native `window.crypto.subtle` PBKDF2 in Secure Contexts (HTTPS / `localhost`).
- **Generic multi-scale driver architecture (`scale_base.py`, `scale_registry.py`):** Refactored the BLE scale subsystem into reusable driver-agnostic primitives (`ScaleMeasurement`, `ScaleCapabilities`, `ScaleFlowEstimator`, `ScaleDriver`, `BaseScaleClient`) with a central driver registry (`SCALE_TYPE` / `--scale-type`, defaulting to `bookoo`). Rebuilt `BookooBleClient` as a clean subclass of `BaseScaleClient` (`BOOKOO_DRIVER`) with full backwards compatibility, and wired capability-driven UI/entity gating (`data-cap` in the Web Portal and capability-aware `available` checks across Home Assistant entities) so future third-party scales can plug in cleanly.

### Fixed
- **Target dose progress bar only shown during active brews (`portal_core.js`):** Gated `#doseBarWrap` on active brewing/settling (`active_shot.state` in `brewing`/`settling` or `mini.timer_running`) so the progress bar stays hidden while idle, dosing beans, or placing a cup on the scale.

## [1.5.34] - 2026-12-26

### Added
- **Dedicated `Labs` tab (Web Portal):** Consolidated experimental features into a 5th top-level **`Labs`** tab (`Live` · `Scale` · `Brew` · `Labs` · `System`), housing **Brew-by-Time**, **Platter triple-tap gesture**, and **Touch Guard (`0x10`)**.
- **BOOKOO Mini `v1.5.1+` Touch Guard (`0x10` `touch_guard`):** Decodes the scale's live `touch_guard` state from byte `18` of the `03 0C` firmware packet, lets you toggle accidental short-hold protection from **Labs → Scale Labs** (`POST /api/bookoo/settings {"touch_guard": bool}`) and Home Assistant (`Touch guard (Experimental)` switch).

### Changed
- **Instant event-driven Live SSE whenever BOOKOO is connected:** Wired `WebPortalServer.notify_update()` directly to incoming BOOKOO BLE measurement notifications so `/api/events?live=1` pushes every 10 Hz reading within milliseconds of arrival (even outside active brews, e.g. while dosing or taring), and increased the non-SSE polling fallback (e.g. HA sidebar proxy) from `800 ms` to `150 ms` whenever the scale is connected.
- Two tests that need Linux-only kernel APIs (`AF_UNIX SOCK_SEQPACKET`, `select.epoll`) are skipped on non-Linux hosts.

### Fixed
- **Scale firmware up-to-date indicator:** Replaced the wrapping `"Up to date"` pill next to **Check** with a compact circular green **`✓`** indicator (and `white-space: nowrap` on version pills) so the firmware row stays crisp on narrow mobile screens.
- **Scale never reconnects after a link loss (BlueZ stale `Connected` state):** After a supervision timeout (e.g. the scale falls asleep) or a `bluetoothd` restart under a live link, BlueZ 5.66 can keep the scale's `Device1` marked `Connected`; every reconnect then fails with `failed to discover services, device disconnected`, forever. Before each connect the bridge now asks BlueZ whether it still claims a link the bridge does not hold and removes the stale device object (`Adapter1.RemoveDevice`; the bridge's own binding is kept). Because BlueZ can also keep the stale link internally while `Device1.Connected` already reads `false`, the first `failed to discover services` error removes the device object too (`bluez_recovery.py`).
- **Linea Mini cannot reconnect after a `bluetoothd` restart:** The LM GATT application and advertisement are registered once at startup and are silently dropped when `bluetoothd` restarts (crash, package upgrade, `systemctl restart bluetooth`). A watchdog follows the `org.bluez` bus-name owner; when a new `bluetoothd` appears the bridge shuts down cleanly and exits `75`, and systemd starts a fresh bridge (`bluez_watchdog.py`, `StartLimitIntervalSec=0`). A late `bluetoothd` at boot is not treated as a restart.
- **Installers:** `install.sh` and the `.deb` `postinst` restart `bluetoothd` only while the bridge is stopped (`install.sh` now does it after the venv install, keeping bridge downtime to seconds).

## [1.5.33] - 2026-12-25

### Added
- **Live 10 Hz Extraction Cockpit (Web Portal):** Switched the Web Portal to a persistent `Bookoo-HMAC`-signed SSE stream (`GET /api/events?live=1`, 10 Hz during active brews while keeping Home Assistant's `/api/events` stream lean), added a real-time **Target Dose** progress bar under the weight readout, and added live point-by-point **Weight & Flow SVG curve** rendering (`Live · Brewing` → `Live · Settling` → saved dial-in summary) with a dashed target-dose guide line.
- **BOOKOO Mini `v1.5.1+` Power-On Press Control (`0x27` `fast_startup`):** Auto-queries and lets you toggle **Long press** vs **Short press** power-on directly from the Web Portal **Scale** tab (`POST /api/bookoo/settings`) and Home Assistant (`Short-press power on` switch).

### Changed
- **Modularized Web Portal frontend (`src/bookoo_lm_pi/static/`):** Extracted the embedded HTML, CSS, and JS out of `web_server.py` into standalone `portal.html`, `portal.css`, `portal.js`, `unlock.html`, and `auth.js` package files (cutting `web_server.py` from ~3,590 lines to ~985 lines with zero new dependencies and 100% identical runtime output).

## [1.5.32] - 2026-12-25

### Added
- **BOOKOO Scale Firmware Update Notifications (Mini & Ultra):** Polls BOOKOO's official public version endpoints politely (every 6 hours or on demand, IPv4-first with ETag caching) and compares against the scale's reported `0xFF12` firmware version (persisted across disconnects/reboots). Displays an update banner with English release notes on the Web Portal **Scale** tab (next to **Release BOOKOO (5 min)** for safe updating in the official BOOKOO N app) and exposes a native read-only Home Assistant `update` entity (`Scale firmware`).

### Changed
- **Faster & cleaner BOOKOO BLE connection (`bookoo_client.py`):** Switched bound-scale discovery to event-driven `BleakScanner(detection_callback=...)` (connects the millisecond the scale advertises instead of waiting out the full 3 s scan window), suppressed aggressive 2-minute reconnect spam after intentional power-off (`HCI 0x15` / `SHUTDOWN`), wired up periodic `RESET_STANDBY(0x25)` keepalive every 60 s while the Linea Mini is connected & idle (Mini `v1.4.2+` / Ultra `v4.0.1+`), and skipped the redundant `GET_MODE_CONFIG(0x0F)` poll when Mini `v1.5.1+` already pushes `MODE_INFO` automatically.

### Security
- **Zero-plaintext Challenge-Response & Per-Request `Bookoo-HMAC` auth (Web Portal & Home Assistant):** Replaced plaintext `Authorization: Bearer` tokens and plaintext login/password-change payloads with single-use challenge-response (`GET /api/auth/challenge`) and replay-proof per-request `Bookoo-HMAC` request signing (`METHOD`, `PATH`, `±60 s` timestamp, single-use `nonce`, and `SHA-256(body)`). Browser sessions derive a per-session signing key locally (never sent over the wire) and restrict the `HttpOnly` cookie to the static HTML shell so stolen cookies cannot call `/api/*`. Plaintext `Bearer` and plaintext login are now rejected.

## [1.5.31] - 2026-12-25

### Changed
- **Updated BLE runtime dependencies:** Widened `bleak` (`>=0.22.0,<4.0`) and `dbus-fast` (`>=2.21.0,<6.0`) together (verified on Pi with `bleak 3.1.0` and `dbus-fast 5.2.0`; supersedes Dependabot #4 & #5), updated `.deb` `postinst` to run `pip install --upgrade --upgrade-strategy eager` so OTA upgrades refresh venv dependencies cleanly, and logged installed `bleak`/`dbus-fast` versions at startup.
- **GitHub Actions updated to Node 24:** Bumped `actions/checkout` (`v7.0.1`), `actions/setup-python` (`v7.1.0`), and `actions/upload-artifact` (`v7.0.2`) (Dependabot #1–#3).

## [1.5.30] - 2026-12-24

### Added
- **Home Assistant in-place Reconfigure & automatic Reauth:** Added `reconfigure` (`⋮ → Reconfigure`) and automatic `reauth` (triggered on HTTP `401`) flows to `custom_components/bookoo_lm_pi` so users can update the bridge URL or Portal Password in place without deleting/re-adding the integration or losing entity history.

## [1.5.29] - 2026-12-24

### Added
- **Opt-in Portal Access Lock (Web Portal & Home Assistant):** Set, update, or remove a portal password directly from **System → Portal Access Lock** (no current password needed on first setup; changing or removing requires the current password). Stores only a random-salted `PBKDF2-HMAC-SHA256` digest in root-only `0600` `/var/lib/bookoo-lm-pi/auth.json` (never plaintext), serves a clean dark-mode Unlock page when locked, mints `HttpOnly; SameSite=Strict` session cookies with per-IP brute-force backoff, and accepts `Authorization: Bearer` for Home Assistant (with an optional Portal Password field in the HACS setup flow).
- **Initial first-drop surge metric (`initial_surge_gps`):** Separately captures peak flow during the first `2.0 s` after 1st drop (e.g. Pre-Brew / initial 9-bar gush) in `ShotRecord`, CSV exports, Web Portal (`AVG / PEAK FLOW`), and Home Assistant sensor attributes & `bookoo-shot-card`.

### Changed
- **Steady-state `peak_flow_gps`:** Excludes the first `2.0 s` initial gush window after 1st drop (matching channeling detection) so `peak_flow_gps` reflects true mid/late extraction peak flow instead of being masked by the initial burst. The plotted curve remains unchanged so both phases stay visible.

### Security
- **Fail-closed SHA-256 OTA & installer verification:** Both in-app GitHub Releases OTA (`ota_updater.py`) and `install-deb.sh` now strictly validate HTTPS `github.com/<repo>/releases/download/` URLs and verify the release's `SHA256SUMS.txt` digest before installing.
- **Private OTA staging directory:** Moved OTA `.deb` staging out of world-writable `/tmp` into a `0700` root-owned `/var/lib/bookoo-lm-pi/ota/` directory with `0600` unique files and safe positional shell argument passing.
- **Web Portal CSRF & browser hardening:** Rejects cross-site/cross-origin `POST` requests (`Sec-Fetch-Site` / `Origin` checks while keeping same-origin UI and Home Assistant/API calls working), adds `CSP`, `X-Frame-Options: SAMEORIGIN`, `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer`, and replaces `innerHTML` in shot history rendering with safe DOM nodes.
- **Systemd & supply-chain hardening:** Added `StateDirectoryMode=0700`, `PrivateTmp=yes`, `ProtectHome=yes`, `LockPersonality=yes`, and `RestrictRealtime=yes` to `bookoo-lm-bridge.service`; pinned GitHub Actions to commit SHAs with least-privilege permissions; added `SECURITY.md` and `.github/dependabot.yml`.

## [1.5.28] - 2026-12-23

### Changed
- **Skip redundant brew-start TARE:** When the Linea Mini sends `TARE` at paddle engagement and the BOOKOO is already fresh, stable (`|flow| < 0.05 g/s`), settled, and within `±0.05 g`, the bridge skips the redundant physical `BOOKOO TX TARE` write (avoiding an extra beep and ADC settling delay) while still ACKing the Linea Mini cleanly and preserving duplicate mid-shot tare suppression.
- **Shot history timestamps:** Every entry in the Web Portal shot history list (and the selected-shot **Valve Time / Recorded** stat tile) now displays both the **date and time** in your local timezone, with the full timestamp available on hover.

## [1.5.27] - 2026-12-22

### Added
- **Stable & Beta OTA release channels:** Switch between **Stable** (default, latest full releases) and **Beta** (experimental `-beta.N` prereleases) directly in **System → Software Update (OTA)**, via `--update-channel` / `UPDATE_CHANNEL`, or at install time with `CHANNEL=beta`. Switching back from Beta to Stable supports 1-click rollback.
- **Automated prerelease publishing:** Pushing tags with a hyphen (e.g. `v1.6.0-beta.1`) automatically publishes a GitHub Prerelease without affecting Stable users.

### Removed
- Removed all GitHub PAT / Actions-artifact OTA plumbing (`#ghToken`, `/api/ota/github/token`, `GITHUB_TOKEN`) in favor of 100% tokenless public GitHub Releases OTA.

## [1.5.26] - 2026-12-22

### Added
- **One-line installer (`install-deb.sh`):** Downloads the latest signed release `.deb` and verifies its SHA-256 checksum automatically (`curl -fsSL https://raw.githubusercontent.com/BarYamin/bookoo-lm-pi/main/install-deb.sh | sudo bash`).
- **Complete public README & Web Portal screenshots:** Full setup guide, feature overview, Home Assistant (HACS) integration docs, and 4-tab Web Portal screenshots (`Live`, `Scale`, `Brew & Bridge`, `System`).
- **Automated GitHub Releases workflow:** Builds and publishes `bookoo-lm-pi_<version>_all.deb` and `SHA256SUMS.txt` on every tagged release.

## [1.5.25] - 2026-12-21

### Fixed
- **Home Assistant SSE stability:** Switched the Pi `/api/events` stream to RFC-compliant HTTP/1.1 chunked transfer encoding and updated the HACS coordinator to use a direct `asyncio` TCP stream with cached IPv4 mDNS fallback, resolving 10-second SSE timeouts in Home Assistant Core.

[Unreleased]: https://github.com/BarYamin/BrewByProxy/compare/v1.5.35...HEAD
[1.5.35]: https://github.com/BarYamin/bookoo-lm-pi/compare/v1.5.34...v1.5.35
[1.5.34]: https://github.com/BarYamin/bookoo-lm-pi/compare/v1.5.33...v1.5.34
[1.5.33]: https://github.com/BarYamin/bookoo-lm-pi/compare/v1.5.32...v1.5.33
[1.5.32]: https://github.com/BarYamin/bookoo-lm-pi/compare/v1.5.31...v1.5.32
[1.5.31]: https://github.com/BarYamin/bookoo-lm-pi/compare/v1.5.30...v1.5.31
[1.5.30]: https://github.com/BarYamin/bookoo-lm-pi/compare/v1.5.29...v1.5.30
[1.5.29]: https://github.com/BarYamin/bookoo-lm-pi/compare/v1.5.28...v1.5.29
[1.5.28]: https://github.com/BarYamin/bookoo-lm-pi/compare/v1.5.27...v1.5.28
[1.5.27]: https://github.com/BarYamin/bookoo-lm-pi/compare/v1.5.26...v1.5.27
[1.5.26]: https://github.com/BarYamin/bookoo-lm-pi/compare/v1.5.25...v1.5.26
[1.5.25]: https://github.com/BarYamin/bookoo-lm-pi/releases/tag/v1.5.25
