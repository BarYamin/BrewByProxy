#!/usr/bin/env python3
"""Render realistic BrewByProxy Web Portal README screenshots via headless Chromium."""
from __future__ import annotations

import asyncio
import math
import socket
import sys
from pathlib import Path

from playwright.async_api import async_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from brewbyproxy import __version__  # noqa: E402
from brewbyproxy.scales.bookoo.themis_client import BOOKOO_CAPABILITIES  # noqa: E402
from brewbyproxy.web.server import PortalCallbacks, WebPortalServer  # noqa: E402


def _make_demo_curve() -> list[list[float]]:
    """Builds a smooth, realistic 36.1 g / 24.7 s espresso weight + flow curve."""
    pts: list[list[float]] = []
    # 0..3.8s pre-infusion (0 g)
    for t_tenths in range(0, 38, 4):
        pts.append([round(t_tenths / 10.0, 2), 0.0, 0.0])
    # 3.8..28.5s active extraction -> 35.1 g cut, then 28.5..31.0s +1.0 g drip tail -> 36.1 g
    grams = 0.0
    for i in range(0, 273):
        t = 3.8 + i * 0.1
        if t <= 28.5:
            dt_ext = t - 3.8
            if dt_ext < 1.8:
                flow = 2.1 * math.sin((dt_ext / 1.8) * (math.pi / 2.0))
            elif dt_ext < 5.0:
                flow = 2.1 - 0.72 * ((dt_ext - 1.8) / 3.2)
            else:
                flow = 1.38 + 0.34 * ((dt_ext - 5.0) / 19.7)
        else:
            dt_drip = t - 28.5
            flow = max(0.0, 0.9 * math.exp(-dt_drip * 1.35))
        grams += flow * 0.1
        pts.append([round(t, 2), round(grams, 2), round(flow, 2)])
    # Normalize so cut ~ 35.1 g and final = 36.1 g
    scale = 36.1 / max(grams, 1.0)
    return [[t, round(g * scale, 2), round(f * scale, 2)] for t, g, f in pts]


def _build_demo_shots() -> list[dict]:
    curve = _make_demo_curve()
    return [
        {
            "id": "shot-1",
            "started_at": "2026-12-26T08:14:00Z",
            "brew_mode": "bbw",
            "final_weight_g": 36.1,
            "valve_cut_g": 35.1,
            "drip_tail_g": 1.0,
            "first_drop_s": 3.8,
            "valve_time_s": 28.5,
            "extraction_time_s": 24.7,
            "avg_flow_gps": 1.46,
            "peak_flow_gps": 1.92,
            "initial_surge_gps": 2.1,
            "target_dose_g": 36.0,
            "yield_error_g": 0.1,
            "dial_in_tag": "balanced",
            "dial_in_label": "Balanced",
            "dial_in_hint": "Steady extraction (1.46 g/s avg, 1.92 g/s peak).",
            "channeling_detected": False,
            "flow_source": "scale",
            "curve": curve,
        },
        {
            "id": "shot-2",
            "started_at": "2026-12-26T07:52:00Z",
            "brew_mode": "bbw",
            "final_weight_g": 35.9,
            "valve_cut_g": 34.8,
            "drip_tail_g": 1.1,
            "first_drop_s": 4.1,
            "valve_time_s": 29.4,
            "extraction_time_s": 25.3,
            "avg_flow_gps": 1.42,
            "peak_flow_gps": 1.85,
            "initial_surge_gps": 1.9,
            "target_dose_g": 36.0,
            "yield_error_g": -0.1,
            "dial_in_tag": "balanced",
            "dial_in_label": "Balanced",
            "dial_in_hint": "Steady extraction (1.42 g/s avg, 1.85 g/s peak).",
            "channeling_detected": False,
            "flow_source": "scale",
            "curve": curve,
        },
        {
            "id": "shot-3",
            "started_at": "2026-12-25T08:30:00Z",
            "brew_mode": "bbw",
            "final_weight_g": 36.4,
            "valve_cut_g": 35.3,
            "drip_tail_g": 1.1,
            "first_drop_s": 3.2,
            "valve_time_s": 24.8,
            "extraction_time_s": 21.6,
            "avg_flow_gps": 1.69,
            "peak_flow_gps": 2.24,
            "initial_surge_gps": 2.4,
            "target_dose_g": 36.0,
            "yield_error_g": 0.4,
            "dial_in_tag": "fast",
            "dial_in_label": "Fast",
            "dial_in_hint": "Fast extraction — consider grinding slightly finer.",
            "channeling_detected": False,
            "flow_source": "scale",
            "curve": curve,
        },
    ]


def _build_demo_status(shots: list[dict]) -> dict:
    last_shot = {k: v for k, v in shots[0].items() if k != "curve"}
    return {
        "bookoo": {
            "scale_type": "bookoo",
            "display_name": "BOOKOO",
            "capabilities": BOOKOO_CAPABILITIES.to_dict(),
            "connected": True,
            "fresh": True,
            "grams": 36.10,
            "flow_gps": 0.0,
            "battery": 86,
            "bound_mac": "AA:BB:CC:11:22:33",
            "bound_name": "BOOKOO_SC 123456",
            "scanning": False,
            "rssi": -54,
            "cmd_notify_subscribed": True,
            "model": "mini",
            "firmware_version": "1.5.1",
            "firmware_raw": 151,
            "serial_number": "SN2400123456",
            "current_mode": 2,
            "current_mode_label": "Timing",
            "bbw_compatible_mode": True,
            "enabled_modes_mask": 0x02,
            "auto_compatible_mode": True,
            "flow_smoothing": False,
            "buzzer_level": 1,
            "standby_minutes": 10,
            "tap_gestures_enabled": True,
            "auto_tare_on_cup": True,
            "fast_startup": True,
            "touch_guard": False,
            "released_remaining_s": 0,
            "firmware_update": {
                "model": "mini",
                "installed_version": "1.5.1",
                "latest_version": "1.5.1",
                "update_available": False,
                "checking": False,
                "last_checked_ago_s": 420,
            },
        },
        "mini": {
            "connected": True,
            "advertising": True,
            "client_subscribed": True,
            "streaming": True,
            "stream_hz": 20,
            "lm_bbw": True,
            "notify_transport": "direct_fd",
            "advertise_name": "LMZ-112233",
            "default_advertise_name": "LMZ-112233",
            "advertise_name_is_custom": False,
            "static_mac": "B8:27:EB:11:22:33",
            "timer_s": 28.5,
            "timer_running": False,
            "target_dose_g": 36.0,
            "pairing_remaining_s": 0,
            "keepalive_when_off": True,
            "auto_shutdown_on_standby": True,
            "ready_chime_enabled": True,
            "timer_start_on_first_drop": False,
            "first_drop_threshold_g": 0.2,
            "brew_by_time_enabled": False,
            "brew_by_time_sec": 28.0,
            "brew_by_time_from_first_drop": True,
            "brew_by_time": {
                "ready": True,
                "reference_shots": 19,
                "min_reference_shots": 3,
                "status_text": "Ready (19 real BBW shots · ~0.51s lead, 1.8 g/s cutoff)",
            },
            "ble_debug": False,
        },
        "ota": {
            "github_repo": "BarYamin/BrewByProxy",
            "channel": "stable",
            "checking": False,
            "update_available": False,
            "current_version": __version__,
            "latest_version": __version__,
            "poll_interval_s": 900,
            "last_checked_ago_s": 42,
            "last_error": None,
            "release": {"tag_name": f"v{__version__}"},
        },
        "active_shot": None,
        "last_shot": last_shot,
        "logs": [
            "08:10:02 [INFO] BrewByProxy running (adapter=hci0, name=LMZ-112233, scale=BOOKOO)",
            "08:10:02 [INFO] Avahi mDNS active: _http._tcp 'BrewByProxy' + brewbyproxy.local -> 192.168.0.122:80",
            "08:12:41 [INFO] BOOKOO connected & streaming weight (AA:BB:CC:11:22:33)",
            "08:12:41 [INFO] BOOKOO 0xFF12 FW_INFO: model=mini, version=1.5.1 · MODE: Timing",
            "08:12:45 [INFO] BLE 1E4D AcquireNotify granted (MTU=512, direct SOCK_SEQPACKET fd)",
            "08:12:46 [INFO] Linea Mini active target dose: 36.0g (20 Hz)",
            "08:12:46 [INFO] Ready chime (BBW): 1 beep(s) at BOOKOO volume 1",
            "08:13:54 [INFO] Auto-tare: glass settled (+152.4g) -> sending TARE to BOOKOO",
        ],
    }


async def main() -> None:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else (REPO_ROOT / "docs" / "screenshots")
    out_dir.mkdir(parents=True, exist_ok=True)
    shots = _build_demo_shots()
    status = _build_demo_status(shots)

    async def _noop(*_a, **_kw):
        return True

    cb = PortalCallbacks(
        get_status=lambda: status,
        scan_bookoo=lambda: asyncio.sleep(0, result=[]),
        bind_bookoo=_noop,
        forget_bookoo=_noop,
        tare_bookoo=_noop,
        set_advertise_name=_noop,
        set_keepalive_when_off=_noop,
        start_pairing=lambda: asyncio.sleep(0, result=180),
        stop_pairing=_noop,
        clear_logs=lambda: None,
        get_shots=lambda: shots,
    )
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    free_port = sock.getsockname()[1]
    sock.close()

    srv = WebPortalServer(callbacks=cb, host="127.0.0.1", port=free_port)
    srv._started_at -= 4321  # displays "up 1h 12m 01s" in connection details & System tab
    port = await srv.start()
    assert port is not None
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            page = await browser.new_page(viewport={"width": 620, "height": 900}, device_scale_factor=2)
            await page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
            await page.wait_for_selector("#shotCurve path", timeout=10000)
            await page.wait_for_timeout(400)

            for tab_id, filename in (
                ("live", "portal-live.png"),
                ("scale", "portal-scale.png"),
                ("brew", "portal-brew.png"),
                ("labs", "portal-labs.png"),
                ("system", "portal-system.png"),
            ):
                await page.evaluate(f"switchTab('{tab_id}')")
                await page.wait_for_timeout(200)
                await page.screenshot(path=str(out_dir / filename), full_page=True)
                print(f"Captured {filename}")

            await browser.close()
    finally:
        await srv.stop()


if __name__ == "__main__":
    asyncio.run(main())
