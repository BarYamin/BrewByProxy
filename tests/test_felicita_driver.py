"""Tests for the Felicita scale driver: frame decoding, registry wiring, commands and the BLE stream."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Optional

import pytest

from brewbyproxy.ble import acaia_protocol as acaia
from brewbyproxy.ble import recovery as bluez_recovery
from brewbyproxy.scales.felicita import client as felicita_client
from brewbyproxy.scales import base as scale_base
from brewbyproxy.scales import registry as scale_registry
from brewbyproxy.scales.felicita import protocol as felicita
from brewbyproxy.scales.bookoo.themis_client import BookooBleClient
from brewbyproxy.scales.felicita.client import FELICITA_CAPABILITIES, FELICITA_DRIVER, FelicitaBleClient
from brewbyproxy.brew.state_machine import BridgeSession

FELICITA_MAC = "E0:FF:F1:41:05:11"
BOOKOO_MAC = "E4:31:B9:1E:6A:58"


def felicita_frame(centigrams: int, battery_raw: Optional[int] = None, unit: bytes = b"g ") -> bytes:
    sign = b"-" if centigrams < 0 else b"+"
    body = b"\x01\x02" + sign + f"{abs(centigrams):06d}".encode() + unit
    if battery_raw is None:
        return body + b"\r\n"
    return body + b"\x00\x00\x00\x00" + bytes([battery_raw]) + b"\r\n"  # 18 bytes, battery at [15]


def _adv(name: Optional[str], address: str, rssi: int = -60):
    return (
        SimpleNamespace(name=name, address=address),
        SimpleNamespace(local_name=name, service_uuids=[], rssi=rssi),
    )


# ---- protocol ---------------------------------------------------------------------------------


def test_parse_frame_weight_sign_unit_and_battery() -> None:
    r = felicita.parse_frame(felicita_frame(1500, battery_raw=160))
    assert r is not None and r.grams == 15.0 and r.unit == "g" and r.battery_percent == 100
    neg = felicita.parse_frame(felicita_frame(-150))
    assert neg is not None and neg.grams == -1.5 and neg.battery_percent is None
    short = felicita.parse_frame(bytes([1, 2, ord("+")]) + b"001500" + b"\r\n")  # weight only
    assert short is not None and short.grams == 15.0


@pytest.mark.parametrize(
    "data",
    [b"", b"\x01\x02+00150", b"\x01\x02*001500", b"\x01\x02+0015a0", b"\x03\x0b+001500"],
)
def test_parse_frame_rejects_non_weight_frames(data: bytes) -> None:
    assert felicita.parse_frame(data) is None


def test_battery_scaling_is_clamped() -> None:
    assert felicita.battery_percent_from_raw(120) == 0
    assert felicita.battery_percent_from_raw(136) == 0
    assert felicita.battery_percent_from_raw(146) == 43
    assert felicita.battery_percent_from_raw(159) == 100  # both values seen right after charging
    assert felicita.battery_percent_from_raw(160) == 100
    assert felicita.battery_percent_from_raw(200) == 100


def test_advertisement_matching_excludes_virtual_scales() -> None:
    assert felicita.is_felicita_advertisement(*_adv("FELICITA", FELICITA_MAC))
    assert felicita.is_felicita_advertisement(*_adv("Felicita Arc", "AA:BB:CC:DD:EE:FF"))
    assert not felicita.is_felicita_advertisement(*_adv("LUNAR-C", "AA:BB:CC:DD:EE:FF"))
    assert not felicita.is_felicita_advertisement(*_adv("LMZ-FELICITA", "AA:BB:CC:DD:EE:FF"))
    assert not felicita.is_felicita_advertisement(*_adv("BOOKOO_SC", "AA:BB:CC:DD:EE:FF"))
    assert felicita.is_felicita_advertisement(*_adv(None, FELICITA_MAC.lower()), bound_mac=FELICITA_MAC)
    assert not felicita.is_felicita_advertisement(*_adv("FELICITA", "11:22:33:44:55:66"), bound_mac=FELICITA_MAC)


# ---- registry & capabilities ------------------------------------------------------------------


def test_felicita_driver_is_registered_without_bookoo_only_capabilities() -> None:
    assert scale_registry.get_driver("felicita") is FELICITA_DRIVER
    assert "felicita" in scale_registry.scale_type_choices()
    assert scale_registry.scale_type_choices()[0] == "auto"
    assert FELICITA_DRIVER.client_cls is FelicitaBleClient
    assert FelicitaBleClient.CAPABILITIES is FELICITA_CAPABILITIES
    caps = FELICITA_CAPABILITIES.to_dict()
    assert {k for k, v in caps.items() if v} == {"tare", "timer", "release_for_app"}
    assert scale_registry.detect_advertisement_driver(*_adv("FELICITA", FELICITA_MAC)) is FELICITA_DRIVER
    assert scale_registry.detect_advertisement_driver(*_adv("BOOKOO_SC 1", BOOKOO_MAC)).scale_type == "bookoo"
    assert scale_registry.detect_advertisement_driver(*_adv("LUNAR-C", "AA:AA:AA:AA:AA:01")) is None


def test_auto_resolves_felicita_from_state_and_legacy_state_stays_bookoo(tmp_path) -> None:
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"bookoo_mac": FELICITA_MAC, "scale_type": "felicita"}), encoding="utf-8")
    assert scale_registry.resolve_scale_type("auto", state) == "felicita"
    assert "felicita" in scale_registry.resolve_scan_types("auto", "felicita")
    assert "bookoo" in scale_registry.resolve_scan_types("auto", "felicita")
    assert scale_registry.resolve_scan_types("felicita", "felicita") == ("felicita",)
    # A Felicita bound before scale types existed has no scale_type: pin SCALE_TYPE=felicita then.
    state.write_text(json.dumps({"bookoo_mac": FELICITA_MAC}), encoding="utf-8")
    assert scale_registry.resolve_scale_type("auto", state) == "bookoo"
    assert scale_registry.resolve_scale_type("felicita", state) == "felicita"


async def test_bookoo_backend_scan_finds_felicita_and_bind_switches_backend(monkeypatch, tmp_path) -> None:
    found = {
        FELICITA_MAC: _adv("FELICITA", FELICITA_MAC, rssi=-50),
        BOOKOO_MAC: _adv("BOOKOO_SC 123456", BOOKOO_MAC, rssi=-70),
        "AA:AA:AA:AA:AA:01": _adv("LUNAR-C", "AA:AA:AA:AA:AA:01", rssi=-30),
    }

    class _FakeScanner:
        @staticmethod
        async def discover(**_kwargs):
            return found

    from brewbyproxy.scales.bookoo import themis_client as bookoo_client

    monkeypatch.setattr(scale_base, "BleakScanner", _FakeScanner)
    monkeypatch.setattr(bookoo_client, "BleakScanner", _FakeScanner)
    state = tmp_path / "state.json"
    client = BookooBleClient(BridgeSession(), state_file=state, scan_types=("bookoo", "felicita"))
    switches: list[str] = []
    client.on_scale_type_changed = switches.append

    results = await client.scan_nearby()
    assert [(r["address"], r["type"], r["display_name"]) for r in results] == [
        (FELICITA_MAC, "felicita", "Felicita"),
        (BOOKOO_MAC, "bookoo", "BOOKOO"),
    ]
    await client.bind_scale(FELICITA_MAC, "FELICITA")
    assert json.loads(state.read_text(encoding="utf-8"))["scale_type"] == "felicita"
    assert switches == ["felicita"]


# ---- commands ---------------------------------------------------------------------------------


class FakeBleakClient:
    is_connected = True

    def __init__(self) -> None:
        self.writes: list[tuple[str, bytes, bool]] = []

    async def write_gatt_char(self, uuid: str, payload: bytes, response: bool = False) -> None:
        self.writes.append((uuid, payload, response))


def make_client(tmp_path) -> tuple[FelicitaBleClient, BridgeSession]:
    session = BridgeSession()
    client = FelicitaBleClient(session=session, adapter="hci0", state_file=tmp_path / "state.json")
    client._client = FakeBleakClient()
    return client, session


def drain(client: FelicitaBleClient) -> list[tuple[str, bytes]]:
    items = []
    while not client._cmd_queue.empty():
        label, payload, _delay = client._cmd_queue.get_nowait()
        items.append((label, payload))
    return items


async def test_tare_and_timer_commands_map_to_felicita_bytes(tmp_path) -> None:
    client, _ = make_client(tmp_path)
    assert await client.send_tare(force=True)
    assert await client.send_tare_and_start()
    await client.send_timer(acaia.TimerAction.START, reset_before_start=True, now=100.0)
    await client.send_timer(acaia.TimerAction.STOP)
    await client.send_timer(acaia.TimerAction.RESET)
    assert drain(client) == [
        ("TARE", b"T"),
        ("TARE", b"T"),
        ("TIMER_START", b"R"),
        ("TIMER_RESET", b"C"),
        ("TIMER_START", b"R"),
        ("TIMER_STOP", b"S"),
        ("TIMER_RESET", b"C"),
    ]


async def test_bookoo_only_controls_are_refused_and_offline_commands_skipped(tmp_path) -> None:
    client, _ = make_client(tmp_path)
    for refused in (
        client.send_shutdown(),
        client.send_beep_level(3),
        client.send_flow_smoothing(False),
        client.send_auto_off_minutes(10),
        client.send_touch_guard(True),
        client.request_mode_config(),
        client.send_switch_mode(1),
        client.ensure_compatible_mode(),
    ):
        assert await refused is False
    assert drain(client) == []
    client._client = None
    assert not await client.send_tare(force=True)
    assert drain(client) == []


async def test_writer_writes_ffe1_paces_timer_and_resets_flow_on_tare(tmp_path) -> None:
    client, _ = make_client(tmp_path)
    fake = client._client
    client._flow.feed(0.0, 10.0)
    client._running = True
    task = asyncio.create_task(client._writer_loop())
    try:
        await client.send_tare_and_start()
        for _ in range(50):
            if len(fake.writes) == 2:
                break
            await asyncio.sleep(0.05)
    finally:
        client._running = False
        task.cancel()
    assert fake.writes == [(felicita.CHAR_UUID, b"T", False), (felicita.CHAR_UUID, b"R", False)]
    assert client._last_write_at - client._last_tare_written_at >= scale_base.POST_TARE_QUIET_SEC - 0.05
    assert client._flow.feed(1.0, 0.0) == 0.0 and len(client._flow._samples) == 1


def test_measurement_estimates_flow_and_keeps_battery_when_unknown(tmp_path) -> None:
    client, session = make_client(tmp_path)
    session.set_battery_percent(77)
    m = client._measurement_from_frame(felicita_frame(1830), now=1.0)
    assert m is not None and m.grams == 18.3 and m.battery_percent == 77 and m.flow_gps == 0.0
    client._handle_measurement(m)
    assert session.weight_grams == 18.3 and session.is_weight_fresh()
    for i in range(1, 5):  # 2 g/s at 10 Hz
        m = client._measurement_from_frame(felicita_frame(1830 + 20 * i, battery_raw=146), now=1.0 + i / 10)
    assert m.battery_percent == 43 and m.flow_gps == pytest.approx(2.0, abs=0.01)
    assert client._measurement_from_frame(b"\x00\x01garbage", now=2.0) is None
    assert client._measurement_from_frame(felicita_frame(65, unit=b"oz"), now=2.1) is None  # never oz as g


def test_unit_warning_repeats_after_grams_and_after_reconnect(tmp_path, caplog) -> None:
    client, _ = make_client(tmp_path)

    def oz_warnings() -> int:
        return sum("unit 'oz'" in r.getMessage() for r in caplog.records)

    with caplog.at_level("WARNING", logger=felicita_client.log.name):
        client._measurement_from_frame(felicita_frame(65, unit=b"oz"), now=1.0)
        client._measurement_from_frame(felicita_frame(65, unit=b"oz"), now=1.1)
        assert oz_warnings() == 1  # once per switch, not per frame
        assert client._measurement_from_frame(felicita_frame(1830), now=1.2) is not None
        client._measurement_from_frame(felicita_frame(65, unit=b"oz"), now=1.3)
        assert oz_warnings() == 2  # back to grams, then oz again
        client._reset_link_state()  # reconnect
        client._measurement_from_frame(felicita_frame(65, unit=b"oz"), now=1.4)
        assert oz_warnings() == 3  # a reconnect in oz warns again


def test_home_assistant_gates_mode_and_firmware_entities_on_capabilities() -> None:
    from pathlib import Path

    ha = Path(__file__).resolve().parents[1] / "custom_components" / "brewbyproxy"
    binary = (ha / "binary_sensor.py").read_text(encoding="utf-8")
    sensor = (ha / "sensor.py").read_text(encoding="utf-8")
    bbw = binary[binary.index('key="scale_bbw_compatible"'):]
    assert 'capability="modes"' in bbw[: bbw.index("),")]
    for key, cap in (("scale_mode", "modes"), ("scale_firmware", "firmware_check")):
        block = sensor[sensor.index(f'key="{key}"'):]
        assert f'capability="{cap}"' in block[: block.index("),")]
    for src in (binary, sensor):
        assert "def available(self) -> bool:" in src and 'get("capabilities")' in src
    for cap in ("modes", "firmware_check"):
        assert FELICITA_CAPABILITIES.to_dict()[cap] is False


# ---- connect cycle ----------------------------------------------------------------------------


async def test_connect_runs_bluez_precheck(monkeypatch) -> None:
    calls = []

    async def fake_clear(adapter, address):
        calls.append(("precheck", adapter, address))
        return False

    monkeypatch.setattr(bluez_recovery, "clear_stale_connection", fake_clear)
    client = FelicitaBleClient(BridgeSession(), adapter="hci0")

    async def once(device, *, direct=False):
        calls.append(("felicita", device))

    monkeypatch.setattr(client, "_connect_and_stream_once", once)
    await client._connect_and_stream(FELICITA_MAC)
    assert calls == [("precheck", "hci0", FELICITA_MAC), ("felicita", FELICITA_MAC)]


async def test_stream_decodes_notifications_and_handles_disconnect(monkeypatch, tmp_path) -> None:
    session = BridgeSession()
    client = FelicitaBleClient(session=session, adapter="hci0", state_file=tmp_path / "state.json")
    client._running = True
    live_updates: list[int] = []
    client.on_live_update = lambda: live_updates.append(1)

    class _StreamClient:
        def __init__(self, device, disconnected_callback, adapter, timeout) -> None:
            self.is_connected = True
            self._on_disconnect = disconnected_callback
            props = ["read", "write", "notify"]  # no write-without-response: writes need a response
            self.services = SimpleNamespace(
                get_characteristic=lambda uuid: SimpleNamespace(properties=props) if uuid == felicita.CHAR_UUID else None
            )

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def start_notify(self, uuid, callback) -> None:
            assert uuid == felicita.CHAR_UUID
            callback(None, bytearray(felicita_frame(2150, battery_raw=150)))
            callback(None, bytearray(b"\x00garbage"))
            self.is_connected = False
            self._on_disconnect(self)

    monkeypatch.setattr(felicita_client, "BleakClient", _StreamClient)
    await asyncio.wait_for(client._connect_and_stream_once(FELICITA_MAC), timeout=2.0)
    assert client._write_with_response is True
    assert session.battery_percent == 61
    assert client._prefer_direct_reconnect is True  # unexpected drop after data: hot reconnect
    assert client._client is None and not session.is_weight_fresh()
    assert live_updates


async def test_power_off_at_the_scale_skips_hot_reconnect(monkeypatch, tmp_path) -> None:
    session = BridgeSession()
    client = FelicitaBleClient(session=session, adapter="hci0", state_file=tmp_path / "state.json")
    client._running = True
    client._hci_monitor = SimpleNamespace(
        recent_disconnect_for=lambda addr: SimpleNamespace(reason_code=0x15, reason_name="Remote Device Power Off")
    )
    client._prefer_direct_reconnect = True
    client._unexpected_drop_at = 1.0

    class _StreamClient:
        def __init__(self, device, disconnected_callback, adapter, timeout) -> None:
            self.is_connected = True
            self._on_disconnect = disconnected_callback
            self.services = SimpleNamespace(get_characteristic=lambda uuid: SimpleNamespace(properties=["notify", "write"]))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def start_notify(self, uuid, callback) -> None:
            callback(None, bytearray(felicita_frame(2150, battery_raw=150)))
            self.is_connected = False
            self._on_disconnect(self)

    monkeypatch.setattr(felicita_client, "BleakClient", _StreamClient)
    await asyncio.wait_for(client._connect_and_stream_once(FELICITA_MAC), timeout=2.0)
    assert client._prefer_direct_reconnect is False and client._unexpected_drop_at is None
