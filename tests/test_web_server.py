"""Unit tests for the Web Portal HTTP/SSE endpoints, CSV/diagnostics export, CSRF, and static JS."""

from __future__ import annotations

import asyncio
import sys

import pytest

from brewbyproxy.ble import acaia_protocol as acaia
from brewbyproxy.scales.bookoo import themis_protocol as bookoo
from brewbyproxy.ble.bluez_gatt import (
    GATT_CHAR_IFACE,
    GATT_SERVICE_IFACE,
    FastLmzAdvertisement,
    LmzAdvertisement,
    build_lmz_adv_payloads,
    build_lunar_gatt_app,
)
from brewbyproxy.brew.state_machine import BridgeSession


@pytest.mark.asyncio
async def test_web_portal_http_endpoints() -> None:
    import asyncio
    import json

    from brewbyproxy.web.server import PortalCallbacks, WebPortalServer

    state = {
        "bound_mac": None,
        "bound_name": None,
        "advertise_name": "LMZ-BOOKOO",
        "keepalive_when_off": False,
        "ble_debug": False,
        "pairing_remaining_s": 0,
        "tared": False,
        "logs": ["12:00:00 [INFO] Ready"],
    }

    async def fake_scan() -> list[dict[str, object]]:
        return [{"name": "BOOKOO_SC", "address": "AA:BB:CC:12:34:56", "rssi": -55}]

    async def fake_bind(addr: str, name: str) -> None:
        state["bound_mac"] = addr
        state["bound_name"] = name

    async def fake_forget() -> None:
        state["bound_mac"] = None
        state["bound_name"] = None

    async def fake_tare() -> bool:
        state["tared"] = True
        return True

    async def fake_set_name(raw: str) -> str:
        state["advertise_name"] = "LMZ-112233" if raw == "auto" else (raw[:20] or "LMZ-BOOKOO")
        return str(state["advertise_name"])

    async def fake_set_keepalive(enabled: bool) -> bool:
        state["keepalive_when_off"] = enabled
        return enabled

    async def fake_set_ble_debug(enabled: bool) -> bool:
        state["ble_debug"] = enabled
        return enabled

    async def fake_start_pairing() -> int:
        state["pairing_remaining_s"] = 180
        return 180

    async def fake_stop_pairing() -> None:
        state["pairing_remaining_s"] = 0

    async def fake_ota_set_channel(ch: str) -> str:
        state["ota_channel"] = "beta" if ch == "beta" else "stable"
        return str(state["ota_channel"])

    async def fake_ota_check() -> dict[str, object]:
        return {"release_id": 42, "tag_name": "v1.5.27", "version": "1.5.27", "channel": state.get("ota_channel", "stable"), "size_bytes": 32000}

    async def fake_ota_install() -> dict[str, object]:
        return {"ok": True, "version": "1.5.27", "tag_name": "v1.5.27", "status": "installing"}

    def fake_status() -> dict[str, object]:
        return {
            "bookoo": {
                "connected": True,
                "fresh": True,
                "grams": 36.2,
                "flow_gps": 1.8,
                "battery": 88,
                "bound_mac": state["bound_mac"],
                "bound_name": state["bound_name"],
                "scanning": False,
            },
            "mini": {
                "advertising": False,
                "connected": True,
                "lm_bbw": True,
                "streaming": True,
                "stream_hz": 20,
                "advertise_name": state["advertise_name"],
                "static_mac": "B8:27:EB:11:22:33",
                "timer_s": 28.4,
                "timer_running": True,
                "keepalive_when_off": state["keepalive_when_off"],
                "ble_debug": state["ble_debug"],
                "pairing_remaining_s": state["pairing_remaining_s"],
            },
            "logs": list(state["logs"]),
        }

    server = WebPortalServer(
        callbacks=PortalCallbacks(
            get_status=fake_status,
            scan_bookoo=fake_scan,
            bind_bookoo=fake_bind,
            forget_bookoo=fake_forget,
            tare_bookoo=fake_tare,
            set_advertise_name=fake_set_name,
            set_keepalive_when_off=fake_set_keepalive,
            set_ble_debug=fake_set_ble_debug,
            start_pairing=fake_start_pairing,
            stop_pairing=fake_stop_pairing,
            clear_logs=lambda: state["logs"].clear(),
            ota_set_channel=fake_ota_set_channel,
            ota_github_check=fake_ota_check,
            ota_github_install=fake_ota_install,
        ),
        host="127.0.0.1",
        port=0,
    )
    # Start directly on ephemeral loopback port 0
    server._requested_port = 0
    server._server = await asyncio.start_server(server._handle_client, "127.0.0.1", 0)
    port = server._server.sockets[0].getsockname()[1]

    async def http_req(method: str, path: str, body_obj: dict | None = None) -> tuple[int, bytes]:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        raw_body = json.dumps(body_obj).encode("utf-8") if body_obj is not None else b""
        req = (
            f"{method} {path} HTTP/1.1\r\n"
            f"Host: 127.0.0.1\r\n"
            f"Content-Type: application/json\r\n"
            f"Content-Length: {len(raw_body)}\r\n"
            f"\r\n"
        ).encode("ascii") + raw_body
        writer.write(req)
        await writer.drain()
        resp = await reader.read()
        writer.close()
        await writer.wait_closed()
        head, _, body = resp.partition(b"\r\n\r\n")
        status_code = int(head.split(b"\r\n", 1)[0].split(b" ")[1])
        return status_code, body

    try:
        code, html = await http_req("GET", "/")
        assert code == 200 and b"BOOKOO" in html and b"/api/status" in html
        assert b'id="advName"' in html and b"disabled" in html
        assert b'id="advUnlockBtn"' in html and b'id="advNameWarn"' in html
        assert b"Coffee Station to disappear" in html

        code, body = await http_req("GET", "/api/status")
        assert code == 200
        status_json = json.loads(body)
        assert status_json["bookoo"]["grams"] == 36.2
        assert status_json["mini"]["stream_hz"] == 20

        code, body = await http_req("POST", "/api/bookoo/scan")
        assert code == 200 and json.loads(body)["scales"][0]["address"] == "AA:BB:CC:12:34:56"

        code, _ = await http_req("POST", "/api/bookoo/bind", {"address": "AA:BB:CC:12:34:56", "name": "BOOKOO_SC"})
        assert code == 200 and state["bound_mac"] == "AA:BB:CC:12:34:56"

        code, body = await http_req("POST", "/api/bookoo/tare")
        assert code == 200 and json.loads(body)["ok"] is True and state["tared"] is True

        code, body = await http_req(
            "POST",
            "/api/config",
            {"advertise_name": "LMZ-MINI01", "keepalive_when_off": True, "ble_debug": True},
        )
        cfg = json.loads(body)
        assert (
            code == 200
            and cfg["advertise_name"] == "LMZ-MINI01"
            and cfg["keepalive_when_off"] is True
            and cfg["ble_debug"] is True
        )

        # Invalid advertise_name formats must be rejected with 400 Bad Request
        for bad_name in ("", "LMZ-MINI", "LMZ-BREWBYPROXY", "lmz-BBPRXY", "LMZ-12345é", 1234567890):
            code, body = await http_req("POST", "/api/config", {"advertise_name": bad_name})
            assert code == 400, f"expected 400 for {bad_name!r}, got {code}"
            assert "LMZ-XXXXXX" in json.loads(body)["error"]
        assert state["advertise_name"] == "LMZ-MINI01"

        # Explicit "auto" resets to the MAC-postfix default
        code, body = await http_req("POST", "/api/config", {"advertise_name": "auto"})
        assert code == 200 and json.loads(body)["advertise_name"] == "LMZ-112233"
        assert state["advertise_name"] == "LMZ-112233"

        code, body = await http_req("POST", "/api/pairing/start")
        assert code == 200 and json.loads(body)["pairing_remaining_s"] == 180

        code, body = await http_req("POST", "/api/pairing/stop")
        assert code == 200 and json.loads(body)["pairing_remaining_s"] == 0

        code, _ = await http_req("POST", "/api/bookoo/forget")
        assert code == 200 and state["bound_mac"] is None

        code, raw_log = await http_req("GET", "/api/logs.txt")
        assert code == 200 and b"12:00:00 [INFO] Ready" in raw_log

        code, _ = await http_req("POST", "/api/logs/clear")
        assert code == 200 and state["logs"] == []

        # Manual upload and PAT endpoints removed (public GitHub Releases OTA only)
        code, _ = await http_req("POST", "/api/ota/upload")
        assert code == 404
        code, _ = await http_req("POST", "/api/ota/github/token", {"token": "ignored"})
        assert code == 404

        code, body = await http_req("POST", "/api/ota/channel", {"channel": "beta"})
        assert code == 200 and json.loads(body)["channel"] == "beta"

        code, body = await http_req("POST", "/api/ota/github/check")
        assert code == 200 and json.loads(body)["release"]["tag_name"] == "v1.5.27"

        code, body = await http_req("POST", "/api/ota/github/install")
        assert code == 200 and json.loads(body)["status"] == "installing"

        code, _ = await http_req("GET", "/nonexistent")
        assert code == 404
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_web_portal_sse_events_stream() -> None:
    import asyncio
    import json
    import socket

    from brewbyproxy.web.server import PortalCallbacks, WebPortalServer

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]

    state = {
        "grams": 0.0,
        "flow_gps": 0.0,
        "timer_s": 0.0,
        "timer_running": False,
    }

    async def fake_scan() -> list[dict[str, object]]:
        return []

    async def fake_bind(addr: str, name: str) -> None:
        return None

    async def fake_forget() -> None:
        return None

    async def fake_tare() -> bool:
        return True

    async def fake_set_name(name: str) -> str:
        return name

    async def fake_start_pairing() -> int:
        return 180

    async def fake_stop_pairing() -> None:
        return None

    async def fake_set_keepalive(enabled: bool) -> bool:
        return enabled

    def get_status() -> dict[str, object]:
        return {
            "bookoo": {
                "connected": True,
                "fresh": True,
                "grams": state["grams"],
                "flow_gps": state["flow_gps"],
                "battery": 88,
                "bound_mac": "AA:BB:CC:11:22:33",
                "bound_name": "BOOKOO_SC",
                "scanning": False,
            },
            "mini": {
                "advertising": False,
                "connected": True,
                "lm_bbw": True,
                "streaming": True,
                "stream_hz": 20,
                "advertise_name": "LMZ-112233",
                "static_mac": "AA:BB:CC:11:22:33",
                "timer_s": state["timer_s"],
                "timer_running": state["timer_running"],
            },
            "logs": ["should be omitted from SSE"],
        }

    server = WebPortalServer(
        callbacks=PortalCallbacks(
            get_status=get_status,
            scan_bookoo=fake_scan,
            bind_bookoo=fake_bind,
            forget_bookoo=fake_forget,
            tare_bookoo=fake_tare,
            set_advertise_name=fake_set_name,
            start_pairing=fake_start_pairing,
            stop_pairing=fake_stop_pairing,
            set_keepalive_when_off=fake_set_keepalive,
            clear_logs=lambda: None,
        ),
        host="127.0.0.1",
        port=free_port,
    )
    port = await server.start()
    assert port is not None
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET /api/events HTTP/1.1\r\nHost: localhost\r\n\r\n")
        await writer.drain()

        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=3.0)
        assert b"200 OK" in head
        assert b"text/event-stream" in head

        async def read_next_event() -> dict[str, object]:
            while True:
                line = await asyncio.wait_for(reader.readline(), timeout=3.0)
                if line.startswith(b"data:"):
                    return json.loads(line[5:].decode("utf-8"))

        first = await read_next_event()
        assert "logs" not in first
        assert first["bookoo"]["grams"] == 0.0
        assert first["mini"]["advertise_name"] == "LMZ-112233"

        # Mutate live extraction values -> SSE must push immediately (~200 ms)
        state["grams"] = 18.45
        state["flow_gps"] = 2.15
        state["timer_s"] = 12.4
        state["timer_running"] = True

        second = await read_next_event()
        assert second["bookoo"]["grams"] == 18.45
        assert second["bookoo"]["flow_gps"] == 2.15
        assert second["mini"]["timer_running"] is True
        assert second["mini"]["timer_s"] == 12.4

        writer.close()
        await writer.wait_closed()
    finally:
        await server.stop()


def test_portal_html_offloads_dhms_uptime_and_tracks_client_subscribed() -> None:
    from brewbyproxy.web.server import PORTAL_HTML, WebPortalServer

    assert "function fmtUptime(totalSec)" in PORTAL_HTML
    assert "syncUptime(d.version, d.uptime_s);" in PORTAL_HTML
    assert "setInterval(renderUptime, 1000);" in PORTAL_HTML
    assert "Client subscribed (awaiting IDENTIFY...)" in PORTAL_HTML

    k1 = WebPortalServer._event_change_key({"bookoo": {}, "mini": {"connected": False, "client_subscribed": False}})
    k2 = WebPortalServer._event_change_key({"bookoo": {}, "mini": {"connected": False, "client_subscribed": True}})
    assert k1 != k2


@pytest.mark.asyncio
async def test_web_portal_bookoo_controls_endpoints_and_ui() -> None:
    import json
    import socket
    from brewbyproxy.web.server import PORTAL_HTML, PortalCallbacks, WebPortalServer

    assert "Scale Controls" in PORTAL_HTML
    assert "Release Scale (5 min)" in PORTAL_HTML
    assert "/api/scale/settings" in PORTAL_HTML
    assert "/api/scale/shutdown" in PORTAL_HTML
    assert "/api/scale/release" in PORTAL_HTML

    events: list[tuple[str, object]] = []

    async def fake_scan() -> list[dict[str, object]]:
        return []

    async def fake_bind(_a: str, _n: str) -> None:
        return None

    async def fake_forget() -> None:
        return None

    async def fake_tare() -> bool:
        return True

    async def fake_tare_start() -> bool:
        events.append(("tare_start", True))
        return True

    async def fake_beep(level: int) -> bool:
        events.append(("beep", level))
        return True

    async def fake_auto_off(minutes: int) -> bool:
        events.append(("auto_off", minutes))
        return True

    async def fake_smoothing(enabled: bool) -> bool:
        events.append(("smoothing", enabled))
        return True

    async def fake_shutdown() -> bool:
        events.append(("shutdown", True))
        return True

    async def fake_release(dur: float) -> int:
        events.append(("release", int(dur)))
        return int(dur)

    async def fake_resume() -> None:
        events.append(("resume", True))

    async def fake_set_name(n: str) -> str:
        return n

    async def fake_set_keepalive(v: bool) -> bool:
        return v

    async def fake_start_pairing() -> int:
        return 180

    async def fake_stop_pairing() -> None:
        return None

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]

    server = WebPortalServer(
        callbacks=PortalCallbacks(
            get_status=lambda: {"bookoo": {"connected": True}, "mini": {}, "logs": []},
            scan_bookoo=fake_scan,
            bind_bookoo=fake_bind,
            forget_bookoo=fake_forget,
            tare_bookoo=fake_tare,
            tare_start_bookoo=fake_tare_start,
            set_bookoo_beep=fake_beep,
            set_bookoo_auto_off=fake_auto_off,
            set_bookoo_smoothing=fake_smoothing,
            shutdown_bookoo=fake_shutdown,
            release_bookoo=fake_release,
            resume_bookoo=fake_resume,
            set_advertise_name=fake_set_name,
            set_keepalive_when_off=fake_set_keepalive,
            start_pairing=fake_start_pairing,
            stop_pairing=fake_stop_pairing,
            clear_logs=lambda: None,
        ),
        host="127.0.0.1",
        port=free_port,
    )
    port = await server.start()
    assert port is not None

    async def post_json(path: str, payload: dict[str, object] | None = None) -> tuple[str, dict[str, object]]:
        body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        req = (
            f"POST {path} HTTP/1.1\r\nHost: localhost\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
        ).encode("ascii") + body
        writer.write(req)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(), timeout=3.0)
        writer.close()
        await writer.wait_closed()
        head, resp_body = raw.split(b"\r\n\r\n", 1)
        status_line = head.split(b"\r\n", 1)[0].decode("ascii")
        return status_line, json.loads(resp_body.decode("utf-8"))

    try:
        st, d = await post_json(
            "/api/bookoo/settings",
            {"flow_smoothing": False, "buzzer_level": 2, "standby_minutes": 15},
        )
        assert "200 OK" in st and d["ok"] is True

        st, d = await post_json("/api/bookoo/settings", {})
        assert "400 Bad Request" in st

        st, d = await post_json("/api/bookoo/tare-start")
        assert "200 OK" in st and d["ok"] is True

        st, d = await post_json("/api/bookoo/shutdown")
        assert "200 OK" in st and d["ok"] is True

        st, d = await post_json("/api/bookoo/release", {"duration_s": 300})
        assert "200 OK" in st and d["released_remaining_s"] == 300

        st, d = await post_json("/api/bookoo/resume")
        assert "200 OK" in st and d["released_remaining_s"] == 0

        assert events == [
            ("smoothing", False),
            ("beep", 2),
            ("auto_off", 15),
            ("tare_start", True),
            ("shutdown", True),
            ("release", 300),
            ("resume", True),
        ]

        # SSE change key reacts to scale setting & release state transitions
        k1 = WebPortalServer._event_change_key({"bookoo": {"flow_smoothing": True, "released_remaining_s": 0}, "mini": {}})
        k2 = WebPortalServer._event_change_key({"bookoo": {"flow_smoothing": False, "released_remaining_s": 0}, "mini": {}})
        k3 = WebPortalServer._event_change_key({"bookoo": {"flow_smoothing": False, "released_remaining_s": 299}, "mini": {}})
        assert k1 != k2 and k2 != k3
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_web_portal_shots_endpoints_and_sse_change_key() -> None:
    from brewbyproxy.web.server import PORTAL_HTML, PortalCallbacks, WebPortalServer

    shots_store = [
        {
            "id": "2026-12-10T07:48:14Z",
            "started_at": "2026-12-10T07:48:14Z",
            "final_weight_g": 35.3,
            "valve_cut_g": 33.8,
            "drip_tail_g": 1.5,
            "first_drop_s": 3.9,
            "valve_time_s": 27.4,
            "extraction_time_s": 23.5,
            "avg_flow_gps": 1.5,
            "peak_flow_gps": 2.15,
            "dial_in_tag": "balanced",
            "dial_in_label": "Balanced",
            "dial_in_hint": "Steady extraction.",
            "channeling_detected": False,
            "curve": [[0.0, 0.0, 0.0], [4.0, 0.3, 0.4], [27.4, 33.8, 2.15]],
        }
    ]
    cleared = [False]

    async def _noop(*_a, **_kw):
        return None

    async def _ret_str(x):
        return x

    async def _ret_bool(x=True):
        return bool(x)

    async def _ret_int():
        return 180

    async def _ret_list():
        return []

    server = WebPortalServer(
        callbacks=PortalCallbacks(
            get_status=lambda: {"bookoo": {}, "mini": {}, "last_shot": shots_store[0] if shots_store else None},
            scan_bookoo=_ret_list,
            bind_bookoo=_noop,
            forget_bookoo=_noop,
            tare_bookoo=_ret_bool,
            set_advertise_name=_ret_str,
            set_keepalive_when_off=_ret_bool,
            start_pairing=_ret_int,
            stop_pairing=_noop,
            clear_logs=lambda: None,
            get_shots=lambda: list(shots_store),
            clear_shots=lambda: (shots_store.clear(), cleared.__setitem__(0, True)),
        ),
        port=0,
    )

    assert "Last Shot &amp; Dial-In" in PORTAL_HTML
    assert "shotCurve" in PORTAL_HTML
    status, _, body = await server._dispatch("GET", "/api/shots", b"")
    assert status == "200 OK"
    assert b'"final_weight_g": 35.3' in body

    status_svg, ctype_svg, body_svg = await server._dispatch("GET", "/api/shots/latest.svg", b"")
    assert status_svg == "200 OK"
    assert ctype_svg.startswith("image/svg+xml")
    assert b"<svg" in body_svg and b"35.3g" in body_svg and b"Balanced" in body_svg

    k1 = WebPortalServer._event_change_key({"bookoo": {}, "mini": {}, "last_shot": None})
    k2 = WebPortalServer._event_change_key({"bookoo": {}, "mini": {}, "last_shot": shots_store[0]})
    assert k1 != k2

    status_c, _, _ = await server._dispatch("POST", "/api/shots/clear", b"")
    assert status_c == "200 OK"
    assert cleared[0] is True
    assert shots_store == []


def test_portal_html_inline_javascript_has_valid_syntax() -> None:
    import re
    import shutil
    import subprocess
    from brewbyproxy.web.server import PORTAL_HTML

    match = re.search(r"<script>(.*?)</script>", PORTAL_HTML, re.S)
    assert match is not None
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    proc = subprocess.run([node, "--check"], input=match.group(1), text=True, capture_output=True)
    assert proc.returncode == 0, f"PORTAL_HTML JS syntax error:\n{proc.stderr}"

    from pathlib import Path

    card_js = Path(__file__).resolve().parent.parent / "custom_components" / "brewbyproxy" / "www" / "brewbyproxy-shot-card.js"
    assert card_js.exists()
    proc_card = subprocess.run([node, "--check", str(card_js)], text=True, capture_output=True)
    assert proc_card.returncode == 0, f"brewbyproxy-shot-card.js syntax error:\n{proc_card.stderr}"


@pytest.mark.asyncio
async def test_diagnostics_export_and_log_download_ui() -> None:
    import json
    from brewbyproxy.system.diagnostics import build_diagnostics_bundle
    from brewbyproxy.web.server import PORTAL_HTML, PortalCallbacks, WebPortalServer

    bundle = build_diagnostics_bundle(
        status={
            "bookoo": {"connected": True, "grams": 0.0, "battery": 80},
            "mini": {"connected": True, "advertise_name": "LMZ-112233", "notify_transport": "direct-fd"},
            "logs": ["12:00:00 [INFO] Bridge running"],
        },
        uptime_s=420,
        adapter="hci0",
        notify_eagain_count=0,
        state_file_data={"advertise_name": "LMZ-112233", "github_token": "ghp_secret_test", "mqtt_password": "pw"},
        recent_shots=[],
        bluetooth_probe={"adapter": "hci0", "bluetoothd_version": "5.66"},
        note="Testing diagnostics export",
    )
    serialized = json.dumps(bundle)
    assert "ghp_secret_test" not in serialized
    assert bundle["state_file"]["github_token"] == "[REDACTED]"
    assert bundle["state_file"]["mqtt_password"] == "[REDACTED]"
    assert bundle["tester_note"] == "Testing diagnostics export"

    assert "Diagnostics Export" in PORTAL_HTML
    assert "downloadDiagnostics()" in PORTAL_HTML
    assert "downloadLogs()" in PORTAL_HTML

    seen_notes: list[str] = []

    async def _fake_diag(note: str) -> dict[str, object]:
        seen_notes.append(note)
        return {"ok": True, "tester_note": note}

    async def _noop(*_a, **_kw):
        return True

    cb = PortalCallbacks(
        get_status=lambda: {"bookoo": {}, "mini": {}, "logs": ["line1", "line2"]},
        scan_bookoo=lambda: asyncio.sleep(0, result=[]),
        bind_bookoo=_noop,
        forget_bookoo=_noop,
        tare_bookoo=_noop,
        set_advertise_name=_noop,
        set_keepalive_when_off=_noop,
        start_pairing=lambda: asyncio.sleep(0, result=180),
        stop_pairing=_noop,
        clear_logs=lambda: None,
        get_diagnostics=_fake_diag,
    )
    srv = WebPortalServer(callbacks=cb, host="127.0.0.1", port=0)
    st, _, raw = await srv._dispatch("GET", "/api/diagnostics?note=pi%20dump", b"")
    assert st == "200 OK"
    assert json.loads(raw.decode("utf-8"))["tester_note"] == "pi dump"
    assert seen_notes == ["pi dump"]


@pytest.mark.asyncio
async def test_shots_csv_export_endpoint_and_ui() -> None:
    from brewbyproxy.web.server import PORTAL_HTML, PortalCallbacks, WebPortalServer

    assert "downloadShotsCsv()" in PORTAL_HTML
    assert "Export CSV" in PORTAL_HTML

    sample_shots = [
        {
            "started_at": "2026-12-14T06:16:28Z",
            "brew_mode": "bbw",
            "final_weight_g": 35.9,
            "target_dose_g": 36.0,
            "yield_error_g": -0.1,
            "valve_cut_g": 34.9,
            "drip_tail_g": 1.0,
            "first_drop_s": 3.72,
            "valve_time_s": 27.9,
            "extraction_time_s": 24.18,
            "avg_flow_gps": 1.48,
            "peak_flow_gps": 1.87,
            "initial_surge_gps": 3.7,
            "dial_in_tag": "balanced",
            "dial_in_label": "Balanced",
            "channeling_detected": False,
            "flow_source": "10hz_reg",
        }
    ]

    async def _noop(*_a, **_kw):
        return True

    cb = PortalCallbacks(
        get_status=lambda: {"bookoo": {}, "mini": {}, "logs": []},
        scan_bookoo=lambda: asyncio.sleep(0, result=[]),
        bind_bookoo=_noop,
        forget_bookoo=_noop,
        tare_bookoo=_noop,
        set_advertise_name=_noop,
        set_keepalive_when_off=_noop,
        start_pairing=lambda: asyncio.sleep(0, result=180),
        stop_pairing=_noop,
        clear_logs=lambda: None,
        get_shots=lambda: sample_shots,
    )
    srv = WebPortalServer(callbacks=cb, host="127.0.0.1", port=0)
    st, ct, raw = await srv._dispatch("GET", "/api/shots.csv", b"")
    assert st == "200 OK"
    assert ct.startswith("text/csv")
    lines = raw.decode("utf-8").splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("started_at,brew_mode,final_weight_g,")
    assert "2026-12-14T06:16:28Z,bbw,35.9,36.0,-0.1,34.9,1.0,3.72,27.9,24.18,1.48,1.87,3.7,balanced,Balanced,False,10hz_reg" == lines[1]


@pytest.mark.asyncio
async def test_web_portal_csrf_protection_and_security_headers() -> None:
    from brewbyproxy.web.server import PortalCallbacks, WebPortalServer

    async def _noop(*_a, **_kw):
        return True

    cb = PortalCallbacks(
        get_status=lambda: {"bookoo": {}, "mini": {}, "logs": []},
        scan_bookoo=lambda: asyncio.sleep(0, result=[]),
        bind_bookoo=_noop,
        forget_bookoo=_noop,
        tare_bookoo=_noop,
        set_advertise_name=_noop,
        set_keepalive_when_off=_noop,
        start_pairing=lambda: asyncio.sleep(0, result=180),
        stop_pairing=_noop,
        clear_logs=lambda: None,
    )
    srv = WebPortalServer(callbacks=cb, host="127.0.0.1", port=0)

    # Cross-site browser POSTs are blocked (403 Forbidden)
    st, _, _ = await srv._dispatch(
        "POST", "/api/bookoo/forget", b"",
        headers={"host": "bookoo-bridge.local", "sec-fetch-site": "cross-site", "origin": "https://evil.example"},
    )
    assert st == "403 Forbidden"

    st, _, _ = await srv._dispatch(
        "POST", "/api/bookoo/forget", b"",
        headers={"host": "bookoo-bridge.local", "origin": "https://evil.example"},
    )
    assert st == "403 Forbidden"

    st, _, _ = await srv._dispatch(
        "POST", "/api/bookoo/forget", b"",
        headers={"host": "bookoo-bridge.local", "origin": "null"},
    )
    assert st == "403 Forbidden"

    # Same-origin browser POSTs and non-browser API clients (HA / curl) succeed
    st, _, _ = await srv._dispatch(
        "POST", "/api/bookoo/tare", b"",
        headers={"host": "bookoo-bridge.local", "sec-fetch-site": "same-origin", "origin": "http://bookoo-bridge.local"},
    )
    assert st == "200 OK"

    st, _, _ = await srv._dispatch(
        "POST", "/api/bookoo/tare", b"",
        headers={"host": "192.168.0.122"},
    )
    assert st == "200 OK"

    # Live HTTP response includes security headers + CSP on HTML
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]
    live_srv = WebPortalServer(callbacks=cb, host="127.0.0.1", port=free_port)
    port = await live_srv.start()
    assert port == free_port
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(4096), timeout=3.0)
        head = raw.split(b"\r\n\r\n", 1)[0].decode("iso-8859-1")
        assert "X-Content-Type-Options: nosniff" in head
        assert "X-Frame-Options: SAMEORIGIN" in head
        assert "Referrer-Policy: no-referrer" in head
        assert "Content-Security-Policy:" in head
        writer.close()
        await writer.wait_closed()
    finally:
        await live_srv.stop()


async def test_live_10hz_cockpit_active_shot_snapshot_and_sse_isolation(tmp_path) -> None:
    import json
    import socket
    from brewbyproxy.brew.shot_tracker import ShotTracker
    from brewbyproxy.web.server import PORTAL_HTML, PortalCallbacks, WebPortalServer

    now = [100.0]
    tracker = ShotTracker(shots_file=tmp_path / "shots.json", clock=lambda: now[0])
    assert tracker.active_shot_snapshot() is None

    # Open valve and feed samples -> active_shot_snapshot streams live curve
    tracker.on_valve_open(0.2, brew_mode="bbw", target_dose_g=36.0)
    tracker.on_sample(0.0, 0.0)
    now[0] += 3.5
    tracker.on_sample(0.3, 0.4)
    now[0] += 5.0
    tracker.on_sample(8.2, 1.65)

    snap_brew = tracker.active_shot_snapshot()
    assert snap_brew is not None
    assert snap_brew["state"] == "brewing"
    assert snap_brew["target_dose_g"] == 36.0
    assert snap_brew["first_drop_s"] == 3.5
    assert snap_brew["valve_time_s"] is None
    assert snap_brew["current_weight_g"] == 8.2
    assert len(snap_brew["curve"]) >= 2

    # Close valve -> settling state includes valve_time_s & valve_cut_g
    now[0] += 15.0
    tracker.on_sample(35.0, 1.7)
    tracker.on_valve_close()
    now[0] += 0.8
    tracker.on_sample(35.6, 0.5)
    snap_settle = tracker.active_shot_snapshot()
    assert snap_settle is not None
    assert snap_settle["state"] == "settling"
    assert snap_settle["valve_cut_g"] == 35.0
    assert snap_settle["valve_time_s"] == 23.5

    # Verify /api/events omits active_shot (keeps HA lean) while /api/events?live=1 includes it
    async def _noop(*_a, **_kw):
        return True

    cb = PortalCallbacks(
        get_status=lambda: {
            "bookoo": {"connected": True, "fresh": True, "grams": 35.6, "flow_gps": 0.5, "battery": 85},
            "mini": {"connected": True, "timer_s": 23.5, "timer_running": False, "target_dose_g": 36.0},
            "active_shot": tracker.active_shot_snapshot(),
            "last_shot": None,
            "logs": ["log-line"],
        },
        scan_bookoo=lambda: asyncio.sleep(0, result=[]),
        bind_bookoo=_noop,
        forget_bookoo=_noop,
        tare_bookoo=_noop,
        set_advertise_name=_noop,
        set_keepalive_when_off=_noop,
        start_pairing=lambda: asyncio.sleep(0, result=180),
        stop_pairing=_noop,
        clear_logs=lambda: None,
    )

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]
    srv = WebPortalServer(callbacks=cb, host="127.0.0.1", port=free_port)
    await srv.start()
    try:
        async def _read_first_sse_json(req_path: str) -> dict:
            r, w = await asyncio.open_connection("127.0.0.1", free_port)
            w.write(f"GET {req_path} HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n".encode())
            await w.drain()
            try:
                while True:
                    line = await asyncio.wait_for(r.readline(), timeout=3.0)
                    if line.startswith(b"data:"):
                        return json.loads(line[5:].decode("utf-8").strip())
            finally:
                w.close()
                await w.wait_closed()

        ha_ev = await _read_first_sse_json("/api/events")
        assert "active_shot" not in ha_ev
        assert "logs" not in ha_ev

        live_ev = await _read_first_sse_json("/api/events?live=1")
        assert "active_shot" in live_ev and live_ev["active_shot"]["state"] == "settling"
        assert "logs" not in live_ev
    finally:
        await srv.stop()

    assert "doseBarWrap" in PORTAL_HTML
    assert "if (doseWrap && inActiveBrew && d.mini.connected" in PORTAL_HTML
    assert "renderLiveExtraction(" in PORTAL_HTML
    assert "startLiveStream(" in PORTAL_HTML


def test_web_portal_static_assets_packaged_and_valid_js() -> None:
    import hashlib
    import shutil
    import subprocess
    from brewbyproxy.web import server as ws

    expected = {
        "portal.html",
        "portal.css",
        "unlock.html",
        "auth.js",
        "fast-sha256.min.js",
        *ws._PORTAL_JS_PARTS,
    }
    actual = {p.name for p in ws._STATIC_DIR.iterdir() if p.is_file()}
    assert expected.issubset(actual)
    # Pin vendored fast-sha256 v1.3.0 (dchest/fast-sha256-js@3aef11eb8222f819dc255996d86ba976f205dca2)
    vendor_bytes = (ws._STATIC_DIR / "fast-sha256.min.js").read_bytes()
    assert (
        hashlib.sha256(vendor_bytes).hexdigest()
        == "ba93f4e2e21d8908a1306d49c0d90056f43d2b1f5eb45ec0a1d0371ea849a050"
    )
    assert b"</script" not in vendor_bytes.lower()
    assert "/* __PORTAL_CSS__ */" not in ws.PORTAL_HTML
    assert "/* __PORTAL_JS__ */" not in ws.PORTAL_HTML
    assert "/* __AUTH_JS__ */" not in ws.PORTAL_HTML
    assert "/* __AUTH_JS__ */" not in ws.UNLOCK_HTML
    assert "<title>BrewByProxy</title>" in ws.PORTAL_HTML
    assert '<h1 id="portalTitle">BrewByProxy</h1>' in ws.PORTAL_HTML
    assert "<title>Unlock · BrewByProxy</title>" in ws.UNLOCK_HTML
    assert "<h1>BrewByProxy</h1>" in ws.UNLOCK_HTML

    node = shutil.which("node")
    if node:
        for js_name in ("fast-sha256.min.js", "auth.js", *ws._PORTAL_JS_PARTS):
            proc = subprocess.run([node, "--check", str(ws._STATIC_DIR / js_name)], text=True, capture_output=True)
            assert proc.returncode == 0, f"{js_name} syntax error:\n{proc.stderr}"


@pytest.mark.asyncio
async def test_live_sse_wakes_immediately_when_scale_connected() -> None:
    """Live SSE (/api/events?live=1) wakes immediately via notify_update() even when not brewing."""
    import json
    import socket
    import time
    from brewbyproxy.web.server import PortalCallbacks, WebPortalServer

    state = {"grams": 0.0}

    async def _noop(*_a, **_kw):
        return True

    cb = PortalCallbacks(
        get_status=lambda: {
            "bookoo": {"connected": True, "fresh": True, "grams": state["grams"], "flow_gps": 0.0, "battery": 90},
            "mini": {"connected": False, "timer_running": False},
            "logs": [],
        },
        scan_bookoo=lambda: asyncio.sleep(0, result=[]),
        bind_bookoo=_noop,
        forget_bookoo=_noop,
        tare_bookoo=_noop,
        set_advertise_name=_noop,
        set_keepalive_when_off=_noop,
        start_pairing=lambda: asyncio.sleep(0, result=180),
        stop_pairing=_noop,
        clear_logs=lambda: None,
    )
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        free_port = sock.getsockname()[1]
    srv = WebPortalServer(callbacks=cb, host="127.0.0.1", port=free_port)
    port = await srv.start()
    assert port is not None
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET /api/events?live=1 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        await writer.drain()

        async def _read_event() -> dict:
            while True:
                line = await asyncio.wait_for(reader.readline(), timeout=2.0)
                if line.startswith(b"data: "):
                    return json.loads(line[6:].decode())

        first = await _read_event()
        assert first["bookoo"]["grams"] == 0.0

        # Mutate scale weight while NOT brewing and trigger notify_update(); must push well under 80 ms
        await asyncio.sleep(0.01)
        state["grams"] = 18.42
        t0 = time.monotonic()
        srv.notify_update()
        second = await _read_event()
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        assert second["bookoo"]["grams"] == 18.42
        assert elapsed_ms < 80.0

        writer.close()
        await writer.wait_closed()
    finally:
        await srv.stop()


@pytest.mark.asyncio
async def test_brand_favicons_and_ha_brand_assets(tmp_path) -> None:
    """Favicon/app icons are served unauthenticated and HA brand PNGs are present and valid."""
    from pathlib import Path
    from brewbyproxy.web import server as ws
    from brewbyproxy.web.auth import PortalAuthManager, derive_pbkdf2
    from brewbyproxy.web.server import PortalCallbacks, WebPortalServer

    auth = PortalAuthManager(tmp_path, iterations=10_000)
    salt = b"\x11" * 16
    digest = derive_pbkdf2("secret-pass", salt, iterations=10_000)
    auth.set_verifier(
        new_salt_hex=salt.hex(),
        new_digest_hex=digest.hex(),
        new_iterations=10_000,
        client_nonce="a" * 32,
    )

    async def _noop(*_a, **_kw):
        return True

    cb = PortalCallbacks(
        get_status=lambda: {"bookoo": {}, "mini": {}, "logs": []},
        scan_bookoo=lambda: asyncio.sleep(0, result=[]),
        bind_bookoo=_noop,
        forget_bookoo=_noop,
        tare_bookoo=_noop,
        set_advertise_name=_noop,
        set_keepalive_when_off=_noop,
        start_pairing=lambda: asyncio.sleep(0, result=180),
        stop_pairing=_noop,
        clear_logs=lambda: None,
    )
    srv = WebPortalServer(callbacks=cb, auth=auth)

    st, ct, raw, hdrs = await srv._dispatch_full("GET", "/favicon.svg", b"")
    assert st == "200 OK" and "image/svg+xml" in ct and b"<svg" in raw
    assert any("public" in h for h in hdrs)

    st, ct, raw, _ = await srv._dispatch_full("GET", "/favicon.ico", b"")
    assert st == "200 OK" and ct == "image/x-icon" and raw[:4] == b"\x00\x00\x01\x00"

    st, ct, raw, _ = await srv._dispatch_full("GET", "/apple-touch-icon.png", b"")
    assert st == "200 OK" and ct == "image/png" and raw[:8] == b"\x89PNG\r\n\x1a\n"

    for html in (ws.PORTAL_HTML, ws.UNLOCK_HTML):
        assert 'href="/favicon.svg"' in html
        assert 'href="/favicon.ico"' in html
        assert 'href="/apple-touch-icon.png"' in html

    repo_root = Path(__file__).resolve().parents[1]
    assert (repo_root / "docs" / "assets" / "brewbyproxy-banner.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert b"<svg" in (repo_root / "docs" / "assets" / "brewbyproxy-icon.svg").read_bytes()
    brand_dir = repo_root / "custom_components" / "brewbyproxy" / "brand"
    for fname in ("icon.png", "icon@2x.png", "dark_icon.png", "dark_icon@2x.png"):
        assert (brand_dir / fname).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

def test_header_connection_strip_markup_and_debug_rows() -> None:
    """Connection status lives in a compact header strip; details (with debug rows) expand on click."""
    import json
    import re
    import shutil
    import subprocess
    from brewbyproxy import main
    from brewbyproxy.web import server as ws
    from brewbyproxy.scales.base import BaseScaleClient

    html = ws.PORTAL_HTML
    header = html[html.index("<header>"):html.index("</header>")]
    for el_id in ("connStrip", "bkDev", "bkLvl", "bkBadge", "lmDev", "lmBadge"):
        assert f'id="{el_id}"' in header
    assert 'aria-controls="connDetails"' in header
    assert re.search(r'<div class="card conn-card" id="connDetails" hidden>', html)
    for el_id in ("bkDot", "bkTitle", "bkSub", "pairShortcut", "lmDot", "lmTitle", "lmSub", "connDebug", "ver"):
        assert html.count(f'id="{el_id}"') == 1
    assert "<h2>Connection Status</h2>" not in html
    assert "syncConnStrip(d);" in html and "restoreConnDetails();" in html
    # Phones keep the status capsule on the title row: no header wrap, title truncates
    css = (ws._STATIC_DIR / "portal.css").read_text(encoding="utf-8")
    assert "flex-wrap: nowrap" in css[css.index("  header {"):css.index("}", css.index("  header {"))]
    assert "text-overflow: ellipsis" in css
    # Sleep/standby breathe the same way for both devices; motion respects reduced-motion
    assert ".conn-dev[data-state=wait] { color: var(--muted); animation: connBreath" in css
    assert "prefers-reduced-motion" in css

    # Every field the debug rows show must wake the SSE stream when it changes
    base = {"bookoo": {"scanning": False, "rssi": -60}, "mini": {"notify_transport": "a", "keepalive_when_off": True, "ble_debug": False}}
    key = ws.WebPortalServer._event_change_key(base)
    for section, field, value in (
        ("bookoo", "scanning", True), ("bookoo", "rssi", -70), ("mini", "notify_transport", "b"),
        ("mini", "keepalive_when_off", False), ("mini", "ble_debug", True),
    ):
        changed = {k: dict(v) for k, v in base.items()}
        changed[section][field] = value
        assert ws.WebPortalServer._event_change_key(changed) != key, field

    # /api/status exposes the scale's last scan RSSI for the debug rows
    assert isinstance(BaseScaleClient.last_rssi, property)
    import inspect

    assert '"rssi": bookoo_client.last_rssi' in inspect.getsource(main.run_daemon)

    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    core = (ws._STATIC_DIR / "portal_core.js").read_text(encoding="utf-8")
    fn = core[core.index("function connDebugRows(d) {"):core.index("function syncConnStrip(d) {")]
    status = {
        "bookoo": {
            "display_name": "Felicita", "scale_type": "felicita", "connected": False, "fresh": False,
            "bound_mac": "E0:FF:F1:41:05:11", "bound_name": "FELICITA", "rssi": None, "battery": 61,
            "released_remaining_s": 0, "capabilities": {"native_flow": False, "modes": False},
        },
        "mini": {"connected": True, "streaming": True, "stream_hz": 10, "advertise_name": "LUNAR-C"},
    }
    script = (
        "let _scaleBrand='BOOKOO', _scaleType='bookoo';"
        "const fmtCountdown = s => `${s}s`;"
        f"{fn}\nconsole.log(JSON.stringify(Object.fromEntries(connDebugRows({json.dumps(status)}))));"
    )
    proc = subprocess.run([node, "-e", script], text=True, capture_output=True)
    assert proc.returncode == 0, proc.stderr
    rows = json.loads(proc.stdout)
    assert rows["Scale"] == "Felicita (felicita)"
    assert rows["Scale state"] == "waiting for scale"
    assert rows["Scale RSSI"] == "—"
    assert rows["Flow source"] == "estimated from weight"
    assert rows["Mini state"] == "connected, streaming 10 Hz"
    assert "0xFF12 notify" not in rows  # BOOKOO-only row hidden by capabilities

    fn = core[core.index("function connStripState(d) {"):core.index("function syncConnStrip(d) {")]
    cases = {
        "asleep": status,
        "ok": {"bookoo": {**status["bookoo"], "connected": True, "fresh": True, "battery": 61}, "mini": {"connected": True}},
        "low": {"bookoo": {**status["bookoo"], "connected": True, "fresh": True, "battery": 18}, "mini": {"advertising": True}},
        "crit": {"bookoo": {**status["bookoo"], "connected": True, "fresh": True, "battery": 7},
                 "mini": {"connected": True, "timer_running": True}},
        "unpaired": {"bookoo": {"bound_mac": None}, "mini": {}},
        "released": {"bookoo": {**status["bookoo"], "released_remaining_s": 120}, "mini": {}},
        "stale": {"bookoo": {**status["bookoo"], "connected": True, "fresh": False}, "mini": {}},
    }
    script = f"let _scaleBrand='Felicita';{fn}\nconst c={json.dumps(cases)};" \
        "console.log(JSON.stringify(Object.fromEntries(Object.entries(c).map(([k,v])=>[k,connStripState(v)]))));"
    proc = subprocess.run([node, "-e", script], text=True, capture_output=True)
    assert proc.returncode == 0, proc.stderr
    st = json.loads(proc.stdout)
    assert (st["asleep"]["bk"], st["asleep"]["lm"], st["asleep"]["level"]) == ("wait", "ok", None)
    assert (st["ok"]["bk"], st["ok"]["batt"], st["ok"]["level"]) == ("ok", "", 61)
    assert st["ok"]["bkTip"] == "Felicita connected – battery 61%"
    assert (st["low"]["batt"], st["low"]["lm"], st["low"]["bkTip"]) == ("low", "wait", "Charge the Felicita soon – 18%")
    assert (st["crit"]["batt"], st["crit"]["brewing"]) == ("crit", True)
    assert st["crit"]["bkTip"] == "Charge the Felicita now – 7%"
    assert (st["unpaired"]["bk"], st["unpaired"]["lm"], st["unpaired"]["bkTip"]) == ("alert", "off", "No scale paired")
    assert (st["released"]["bk"], st["released"]["bkTip"]) == ("alert", "Felicita released for the phone app")
    assert st["asleep"]["bkTip"] == "Felicita asleep or out of range"
    assert (st["stale"]["bk"], st["stale"]["bkTip"]) == ("wait", "Felicita connected, waiting for weight")

    # Bug reports: the copied text starts with the version/uptime line.
    copy_fn = core[core.index("async function copyConnDebug() {"):core.index("restoreConnDetails();")]
    assert "Version: ${ver}" in copy_fn
    # The phone h1 size must come after the base h1 rule (same specificity: the later rule wins).
    css = (ws._STATIC_DIR / "portal.css").read_text(encoding="utf-8")
    assert css.index("h1 { font-size: 1.25rem") < css.index("h1 { font-size: 1.05rem")


def test_portal_exits_live_mode_cleanly_after_empty_flush() -> None:
    from brewbyproxy.web.server import PORTAL_HTML

    assert "loadShots(" not in PORTAL_HTML
    assert "const exitedLive = _liveRenderMode;" in PORTAL_HTML
    assert "renderSelectedShot();" in PORTAL_HTML
    assert "fetchShotHistory();" in PORTAL_HTML


@pytest.mark.asyncio
async def test_smart_flush_filter_config_sse_and_js_visibility() -> None:
    import json
    import shutil
    import subprocess
    from brewbyproxy.web import server as ws

    assert 'id="smartFlushFilterCheck"' in ws.PORTAL_HTML
    assert "toggleSmartFlushFilter(" in ws.PORTAL_HTML
    assert "function isLiveShotVisible(d)" in ws.PORTAL_HTML
    assert "function isBrewProgressVisible(d)" in ws.PORTAL_HTML

    toggled: list[bool] = []

    async def fake_set_sff(enabled: bool) -> bool:
        toggled.append(enabled)
        return enabled

    server = ws.WebPortalServer(
        callbacks=ws.PortalCallbacks(
            get_status=lambda: {"bookoo": {}, "mini": {}, "logs": []},
            scan_bookoo=lambda: None,  # type: ignore[arg-type]
            bind_bookoo=lambda _a, _n: None,  # type: ignore[arg-type]
            forget_bookoo=lambda: None,  # type: ignore[arg-type]
            tare_bookoo=lambda: None,  # type: ignore[arg-type]
            set_advertise_name=lambda n: n,  # type: ignore[arg-type]
            set_keepalive_when_off=lambda v: v,  # type: ignore[arg-type]
            start_pairing=lambda: 180,  # type: ignore[arg-type]
            stop_pairing=lambda: None,  # type: ignore[arg-type]
            clear_logs=lambda: None,
            set_smart_flush_filter=fake_set_sff,
        )
    )
    status, _ct, raw = await server._dispatch(
        "POST", "/api/config", json.dumps({"smart_flush_filter": True}).encode("utf-8")
    )
    assert status == "200 OK"
    assert json.loads(raw.decode("utf-8"))["smart_flush_filter"] is True
    assert toggled == [True]

    base = {
        "bookoo": {"cup_present": False},
        "mini": {"smart_flush_filter": False},
        "active_shot": {"state": "brewing", "elapsed_s": 1.0, "cup_present": False, "first_drop_s": None, "curve": []},
    }
    k0 = ws.WebPortalServer._event_change_key(base)
    for patch in (
        {"bookoo": {"cup_present": True}},
        {"mini": {"smart_flush_filter": True}},
        {"active_shot": {**base["active_shot"], "cup_present": True}},
        {"active_shot": {**base["active_shot"], "first_drop_s": 3.4}},
    ):
        cand = {**base, **patch}
        assert ws.WebPortalServer._event_change_key(cand) != k0

    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    core = (ws._STATIC_DIR / "portal_core.js").read_text(encoding="utf-8")
    helpers = core[core.index("function isLiveShotVisible(d) {"):core.index("function applyStatus(d) {")]
    conn_fn = core[core.index("function connStripState(d) {"):core.index("function syncConnStrip(d) {")]
    cases = {
        "filter_off_flush": {
            "bookoo": {"connected": True, "fresh": True, "battery": 80},
            "mini": {"connected": True, "timer_running": True, "smart_flush_filter": False},
            "active_shot": {"state": "brewing", "cup_present": False, "first_drop_s": None},
        },
        "filter_on_flush": {
            "bookoo": {"connected": True, "fresh": True, "battery": 80},
            "mini": {"connected": True, "timer_running": True, "smart_flush_filter": True},
            "active_shot": {"state": "brewing", "cup_present": False, "first_drop_s": None},
        },
        "filter_on_cup": {
            "bookoo": {"connected": True, "fresh": True, "battery": 80},
            "mini": {"connected": True, "timer_running": True, "smart_flush_filter": True},
            "active_shot": {"state": "brewing", "cup_present": True, "first_drop_s": None},
        },
        "filter_on_first_drop": {
            "bookoo": {"connected": True, "fresh": True, "battery": 80},
            "mini": {"connected": True, "timer_running": True, "smart_flush_filter": True},
            "active_shot": {"state": "brewing", "cup_present": False, "first_drop_s": 3.5},
        },
        "filter_on_offline_bbt": {
            "bookoo": {"connected": False, "fresh": False, "battery": 80},
            "mini": {"connected": True, "timer_running": True, "smart_flush_filter": True, "brew_by_time_active": True},
            "active_shot": None,
        },
    }
    script = (
        f"let _scaleBrand='BOOKOO';\n{conn_fn}\n{helpers}\n"
        f"const c={json.dumps(cases)};\n"
        "const out={}; for (const [k,v] of Object.entries(c)) {"
        " out[k]={live:isLiveShotVisible(v), prog:isBrewProgressVisible(v), strip:connStripState(v).brewing};"
        "}\nconsole.log(JSON.stringify(out));"
    )
    proc = subprocess.run([node, "-e", script], text=True, capture_output=True)
    assert proc.returncode == 0, proc.stderr
    res = json.loads(proc.stdout)
    assert res["filter_off_flush"] == {"live": True, "prog": True, "strip": True}
    assert res["filter_on_flush"] == {"live": False, "prog": False, "strip": False}
    assert res["filter_on_cup"] == {"live": True, "prog": True, "strip": True}
    assert res["filter_on_first_drop"] == {"live": True, "prog": True, "strip": True}
    assert res["filter_on_offline_bbt"] == {"live": False, "prog": True, "strip": True}


def test_first_session_new_feature_badges_and_no_sticky_labs_dot() -> None:
    import json
    import shutil
    import subprocess
    from brewbyproxy.web import server as ws

    assert 'id="labsTabDot"' not in ws.PORTAL_HTML
    assert 'data-new-dot="labs"' in ws.PORTAL_HTML
    assert 'id="smartFlushFilterRow"' in ws.PORTAL_HTML
    assert ".new-pill" in ws.PORTAL_HTML
    assert ws.PORTAL_HTML.index('id="shotCurve"') < ws.PORTAL_HTML.index('class="shot-grid"')

    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    core = (ws._STATIC_DIR / "portal_core.js").read_text(encoding="utf-8")
    snippet = core[core.index("const SEEN_FEATURES_KEY"):core.index("function renderNewFeatureIndicators()")]
    script = f"""
{snippet}
function mkStore() {{
  const m = new Map();
  return {{
    getItem: k => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)),
  }};
}}
const f1 = [{{ id: 'smart_flush_filter', tab: 'labs', el: 'smartFlushFilterRow' }}];

// 1. Brand-new install (no prior state, not existing install) -> no NEW badges, seeded silently
const lsFresh = mkStore(), ssFresh = mkStore();
const rFresh = resolveSessionNewFeatures(f1, lsFresh, ssFresh, '2.0.2-beta.2', false);

// 2. Existing install upgrading -> shows NEW badge in session 1, persists across reload in session 1,
//    and disappears in session 2 (new sessionStorage)
const lsUpg = mkStore(), ssUpg1 = mkStore();
const rUpg1 = resolveSessionNewFeatures(f1, lsUpg, ssUpg1, '2.0.2-beta.2', true);
const rUpg1Reload = resolveSessionNewFeatures(f1, lsUpg, ssUpg1, '2.0.2-beta.2', true);
const ssUpg2 = mkStore();
const rUpg2 = resolveSessionNewFeatures(f1, lsUpg, ssUpg2, '2.0.2-beta.2', true);

// 3. Future update adds a 2nd feature -> only the new one appears in session 3, cleared in session 4
const f2 = [...f1, {{ id: 'future_toggle', tab: 'brew', el: 'futureRow' }}];
const ssUpg3 = mkStore();
const rUpg3 = resolveSessionNewFeatures(f2, lsUpg, ssUpg3, '2.1.0', true);
const ssUpg4 = mkStore();
const rUpg4 = resolveSessionNewFeatures(f2, lsUpg, ssUpg4, '2.1.0', true);

console.log(JSON.stringify({{ rFresh, rUpg1, rUpg1Reload, rUpg2, rUpg3, rUpg4 }}));
"""
    proc = subprocess.run([node, "-e", script], text=True, capture_output=True)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["rFresh"] == []
    assert out["rUpg1"] == ["smart_flush_filter"]
    assert out["rUpg1Reload"] == ["smart_flush_filter"]
    assert out["rUpg2"] == []
    assert out["rUpg3"] == ["future_toggle"]
    assert out["rUpg4"] == []


def test_ota_release_notes_portal_rendering_and_xss_safety() -> None:
    import json
    import shutil
    import subprocess
    from brewbyproxy.web import server as ws

    assert 'id="ghNotesWrap"' in ws.PORTAL_HTML
    assert 'id="ghNotesBody"' in ws.PORTAL_HTML
    assert "renderOtaReleaseNotes(" in ws.PORTAL_HTML

    k1 = ws.WebPortalServer._event_change_key({"ota": {"latest_version": "2.0.2", "update_available": True, "release": {"release_notes": None}}})
    k2 = ws.WebPortalServer._event_change_key({"ota": {"latest_version": "2.0.2", "update_available": True, "release": {"release_notes": "### Fixed\n- Bug"}}})
    assert k1 != k2

    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    core = (ws._STATIC_DIR / "portal_core.js").read_text(encoding="utf-8")
    snippet = core[core.index("function appendSafeInlineMarkdown"):core.index("function applyStatus(d)")]
    script = f"""
const document = {{
  createElement(tag) {{
    const el = {{ tag, className: '', style: {{}}, children: [], attrs: {{}},
      appendChild(c) {{ this.children.push(c); return c; }},
      set textContent(v) {{ this.children = v ? [{{ text: String(v) }}] : []; }},
    }};
    return el;
  }},
  createTextNode(t) {{ return {{ text: String(t) }}; }},
}};
{snippet}
const root = document.createElement('div');
renderOtaReleaseNotes(
  root,
  '### Added\\n- **Smart Flush**: uses `cup_present` and <script>alert(1)</script>\\n### Fixed\\n- Stuck view',
  'https://github.com/BarYamin/BrewByProxy/releases/tag/v2.0.2'
);
const evil = document.createElement('div');
renderOtaReleaseNotes(evil, '- Safe item', 'javascript:alert(1)');
console.log(JSON.stringify({{ root, evil }}));
"""
    proc = subprocess.run([node, "-e", script], text=True, capture_output=True)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    tags = [c["tag"] for c in out["root"]["children"]]
    assert tags == ["div", "ul", "div", "ul", "a"]
    assert out["root"]["children"][-1]["href"] == "https://github.com/BarYamin/BrewByProxy/releases/tag/v2.0.2"
    # No <script> element created; malicious tag stays literal text node
    li_children = out["root"]["children"][1]["children"][0]["children"]
    assert any(c.get("tag") == "strong" for c in li_children)
    assert any(c.get("tag") == "code" for c in li_children)
    assert any("<script>alert(1)</script>" in c.get("text", "") for c in li_children)
    assert all(c.get("tag") != "script" for c in li_children)
    # Non-GitHub link rejected
    assert all(c.get("tag") != "a" for c in out["evil"]["children"])


@pytest.mark.asyncio
async def test_canonical_scale_routes_and_legacy_bookoo_aliases() -> None:
    import json
    from brewbyproxy.web import server as ws

    called: list[str] = []

    async def fake_tare() -> bool:
        called.append("tare")
        return True

    async def fake_release(dur: float) -> int:
        called.append(f"release:{int(dur)}")
        return int(dur)

    server = ws.WebPortalServer(
        callbacks=ws.PortalCallbacks(
            get_status=lambda: {"scale": {"connected": True}, "bookoo": {"connected": True}, "mini": {}, "logs": []},
            scan_bookoo=lambda: None,  # type: ignore[arg-type]
            bind_bookoo=lambda _a, _n: None,  # type: ignore[arg-type]
            forget_bookoo=lambda: None,  # type: ignore[arg-type]
            tare_bookoo=fake_tare,
            release_bookoo=fake_release,
            set_advertise_name=lambda n: n,  # type: ignore[arg-type]
            set_keepalive_when_off=lambda v: v,  # type: ignore[arg-type]
            start_pairing=lambda: 180,  # type: ignore[arg-type]
            stop_pairing=lambda: None,  # type: ignore[arg-type]
            clear_logs=lambda: None,
        )
    )
    st1, _, raw1 = await server._dispatch("POST", "/api/scale/tare", b"")
    st2, _, raw2 = await server._dispatch("POST", "/api/bookoo/tare", b"")
    st3, _, raw3 = await server._dispatch("POST", "/api/scale/release", json.dumps({"duration_s": 120}).encode())
    st4, _, raw4 = await server._dispatch("POST", "/api/bookoo/release", json.dumps({"duration_s": 60}).encode())
    assert (st1, st2, st3, st4) == ("200 OK", "200 OK", "200 OK", "200 OK")
    assert json.loads(raw1)["ok"] is True and json.loads(raw2)["ok"] is True
    assert json.loads(raw3)["released_remaining_s"] == 120
    assert json.loads(raw4)["released_remaining_s"] == 60
    assert called == ["tare", "tare", "release:120", "release:60"]

    # _event_change_key reads canonical "scale" when "bookoo" is absent
    k_a = ws.WebPortalServer._event_change_key({"scale": {"grams": 10.0}, "mini": {}})
    k_b = ws.WebPortalServer._event_change_key({"scale": {"grams": 12.5}, "mini": {}})
    assert k_a != k_b


@pytest.mark.asyncio
async def test_bluetooth_comms_toggle_pauses_ble_and_gates_scan_and_pairing(tmp_path) -> None:
    import json
    from brewbyproxy.web import server as ws
    from brewbyproxy.scales.base import UnboundScaleClient
    from brewbyproxy.brew.state_machine import BridgeSession

    # 1. BridgeSession suppresses advertising & keepalive when bluetooth_enabled is False
    session = BridgeSession()
    session.keepalive_when_off = True
    session.start_pairing(180.0)
    assert session.should_advertise() is True
    assert session.should_emit_zero_keepalive() is True
    session.bluetooth_enabled = False
    assert session.should_advertise() is False
    assert session.should_emit_zero_keepalive() is False

    # 2. BaseScaleClient disconnects, marks link paused, and refuses scans while Bluetooth is off
    disconnected_calls: list[bool] = []

    class _FakeClient:
        is_connected = True

        async def disconnect(self) -> None:
            disconnected_calls.append(True)

    scale = UnboundScaleClient(session=session, state_file=tmp_path / "state.json")
    scale._client = _FakeClient()  # type: ignore[assignment]
    assert scale.is_link_paused() is False
    assert await scale.set_bluetooth_enabled(False) is False
    assert disconnected_calls == [True]
    assert scale.is_link_paused() is True
    with pytest.raises(RuntimeError, match="Bluetooth comms are turned off"):
        await scale.scan_nearby()
    assert await scale.set_bluetooth_enabled(True) is True
    assert scale.is_link_paused() is False

    # 3. WebPortalServer dispatches POST /api/config bluetooth_enabled and returns 409 on scan/pairing when off
    bt_state = [True]

    async def fake_set_bt(val: bool) -> bool:
        bt_state[0] = bool(val)
        return bt_state[0]

    async def fake_scan():
        if not bt_state[0]:
            raise RuntimeError("Bluetooth comms are turned off (enable in System tab to scan)")
        return []

    async def fake_start_pairing() -> int:
        if not bt_state[0]:
            raise RuntimeError("Bluetooth comms are turned off (enable in System tab)")
        return 180

    server = ws.WebPortalServer(
        callbacks=ws.PortalCallbacks(
            get_status=lambda: {"mini": {"bluetooth_enabled": bt_state[0]}},
            scan_bookoo=fake_scan,
            bind_bookoo=lambda _a, _n: None,  # type: ignore[arg-type]
            forget_bookoo=lambda: None,  # type: ignore[arg-type]
            tare_bookoo=lambda: True,  # type: ignore[arg-type]
            set_advertise_name=lambda n: n,  # type: ignore[arg-type]
            set_keepalive_when_off=lambda v: v,  # type: ignore[arg-type]
            start_pairing=fake_start_pairing,
            stop_pairing=lambda: None,  # type: ignore[arg-type]
            clear_logs=lambda: None,
            set_bluetooth_enabled=fake_set_bt,
        )
    )
    status, _ct, raw = await server._dispatch(
        "POST", "/api/config", json.dumps({"bluetooth_enabled": False}).encode("utf-8")
    )
    assert status == "200 OK"
    assert json.loads(raw.decode("utf-8"))["bluetooth_enabled"] is False

    st_scan, _ct, raw_scan = await server._dispatch("POST", "/api/scale/scan", b"")
    assert st_scan == "409 Conflict"
    assert "Bluetooth comms are turned off" in json.loads(raw_scan.decode("utf-8"))["error"]

    st_pair, _ct, raw_pair = await server._dispatch("POST", "/api/pairing/start", b"")
    assert st_pair == "409 Conflict"
    assert "Bluetooth comms are turned off" in json.loads(raw_pair.decode("utf-8"))["error"]

    # 4. SSE change key detects bluetooth_enabled transitions & Portal HTML exposes toggle
    assert ws.WebPortalServer._event_change_key({"mini": {"bluetooth_enabled": True}}) != (
        ws.WebPortalServer._event_change_key({"mini": {"bluetooth_enabled": False}})
    )
    assert 'id="btEnabledCheck"' in ws.PORTAL_HTML
    assert 'id="btStatusBadge"' in ws.PORTAL_HTML
    assert "toggleBluetoothEnabled(" in ws.PORTAL_HTML
    assert "bluetooth_toggle" in ws.PORTAL_HTML
