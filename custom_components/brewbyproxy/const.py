"""Constants for the BrewByProxy Home Assistant integration."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "brewbyproxy"
DEFAULT_HOST = "http://brewbyproxy.local"
CONF_ACCESS_TOKEN = "access_token"

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.SELECT,
    Platform.NUMBER,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.IMAGE,
    Platform.UPDATE,
]

STATUS_PATH = "/api/status"
EVENTS_PATH = "/api/events"
AUTH_CHALLENGE_PATH = "/api/auth/challenge"
CONFIG_PATH = "/api/config"
SHOTS_PATH = "/api/shots"
SHOT_CURVE_SVG_PATH = "/api/shots/latest.svg"
CARD_JS_VERSION = "2.0.0"
SCALE_TARE_PATH = "/api/scale/tare"
SCALE_TARE_START_PATH = "/api/scale/tare-start"
SCALE_SETTINGS_PATH = "/api/scale/settings"
SCALE_SHUTDOWN_PATH = "/api/scale/shutdown"
SCALE_RELEASE_PATH = "/api/scale/release"
SCALE_RESUME_PATH = "/api/scale/resume"
SCALE_MODE_SWITCH_PATH = "/api/scale/mode/switch"
SCALE_MODE_VISIBILITY_PATH = "/api/scale/mode/visibility"
SCALE_ULTRA_PATH = "/api/scale/ultra"
SCALE_FW_CHECK_PATH = "/api/scale/firmware/check"

# Backwards-compatible aliases
BOOKOO_TARE_PATH = SCALE_TARE_PATH
BOOKOO_TARE_START_PATH = SCALE_TARE_START_PATH
BOOKOO_SETTINGS_PATH = SCALE_SETTINGS_PATH
BOOKOO_SHUTDOWN_PATH = SCALE_SHUTDOWN_PATH
BOOKOO_RELEASE_PATH = SCALE_RELEASE_PATH
BOOKOO_RESUME_PATH = SCALE_RESUME_PATH
BOOKOO_MODE_SWITCH_PATH = SCALE_MODE_SWITCH_PATH
BOOKOO_MODE_VISIBILITY_PATH = SCALE_MODE_VISIBILITY_PATH
BOOKOO_ULTRA_PATH = SCALE_ULTRA_PATH
BOOKOO_FW_CHECK_PATH = SCALE_FW_CHECK_PATH

HTTP_TIMEOUT_SECONDS = 10
SSE_SOCK_READ_TIMEOUT_SECONDS = 45
SSE_RECONNECT_MIN_SECONDS = 2
SSE_RECONNECT_MAX_SECONDS = 30
FALLBACK_POLL_SECONDS = 2
SSE_RETRY_AFTER_404_SECONDS = 300
