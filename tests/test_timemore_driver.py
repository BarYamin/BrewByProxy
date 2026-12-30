"""Tests for the Timemore Black Mirror open-scale BLE driver (Dot TES017 & Basic 3 Link TES016)."""

from __future__ import annotations

import asyncio
import json
import struct
from types import SimpleNamespace

import pytest

from brewbyproxy.ble import acaia_protocol as acaia
from brewbyproxy.ble import recovery as bluez_recovery
from brewbyproxy.scales import registry as scale_registry
from brewbyproxy.scales.timemore import open_scale_client as timemore_client
from brewbyproxy.scales.timemore import open_scale_protocol as timemore
from brewbyproxy.brew.state_machine import BridgeSession
from brewbyproxy.scales.timemore.open_scale_client import TIMEMORE_CAPABILITIES, TIMEMORE_DRIVER, TimemoreBleClient

TIMEMORE_MAC = "AA:BB:CC:DD:EE:17"
BOOKOO_MAC = "AA:BB:CC:DD:EE:02"


def _adv(name: str, mac: str = TIMEMORE_MAC, rssi: int = -55, uuids: tuple[str, ...] = ()):
    return (
        SimpleNamespace(name=name, address=mac),
        SimpleNamespace(local_name=name, rssi=rssi, service_uuids=list(uuids)),
    )


def _weight_frame(
    grams_tenths: int,
    flow_tenths: int = 0,
    timer_s: int = 0,
    overload: int | None = 0,
    *,
    zero_crc: bool = False,
) -> bytes:
    if overload is None:
        payload = struct.pack(">ihH", grams_tenths, flow_tenths, timer_s)
    else:
        payload = struct.pack(">ihHB", grams_tenths, flow_tenths, timer_s, overload)
    frame = timemore.build_frame(timemore.OP_NOTIFY, timemore.CMD_WEIGHT, payload)
    if zero_crc:
        return frame[:-2] + b"\x00\x00"
    return frame


def _battery_frame(bars: int, percent: int) -> bytes:
    return timemore.build_frame(timemore.OP_NOTIFY, timemore.CMD_BATTERY, bytes([bars, percent]))


def _unit_frame(unit_code: int) -> bytes:
    return timemore.build_frame(timemore.OP_NOTIFY, timemore.CMD_UNIT, bytes([unit_code]))


def _make_client(tmp_path) -> tuple[TimemoreBleClient, BridgeSession]:
    session = BridgeSession()
    client = TimemoreBleClient(session=session, adapter="hci0", state_file=tmp_path / "state.json")
    client._client = SimpleNamespace(is_connected=True, writes=[])

    async def _write(uuid, data, response=False):
        client._client.writes.append((uuid, bytes(data), response))

    client._client.write_gatt_char = _write
    return client, session


def _drain(client: TimemoreBleClient) -> list[tuple[str, bytes]]:
    out = []
    while not client._cmd_queue.empty():
        label, payload, _ = client._cmd_queue.get_nowait()
        out.append((label, payload))
    return out


# ---- protocol codec ---------------------------------------------------------------------------


def test_crc16_ibm_and_command_frames() -> None:
    # Standard Modbus/IBM CRC-16 check vector: b"123456789" -> 0x4B37
    assert timemore.crc16_ibm(b"123456789") == 0x4B37

    tare = timemore.encode_tare()
    assert tare[:6] == b"\xa5\x5a\x03\x0d\x00\x00"
    assert len(tare) == 8
    assert struct.unpack(">H", tare[-2:])[0] == timemore.crc16_ibm(tare[:-2])

    power_off = timemore.encode_power_off()
    assert power_off[:6] == b"\xa5\x5a\x03\x0b\x00\x00"
    assert struct.unpack(">H", power_off[-2:])[0] == timemore.crc16_ibm(power_off[:-2])

    start = timemore.encode_timer_start()
    stop = timemore.encode_timer_stop()
    reset = timemore.encode_timer_reset()
    assert start[:7] == b"\xa5\x5a\x03\x02\x00\x01\x01"
    assert stop[:7] == b"\xa5\x5a\x03\x02\x00\x01\x02"
    assert reset[:7] == b"\xa5\x5a\x03\x02\x00\x01\x03"

    set_g = timemore.encode_set_unit_grams()
    assert set_g[:7] == b"\xa5\x5a\x03\x06\x00\x01\x00"


def test_extract_frames_handles_concatenated_noise_and_zero_crc() -> None:
    f1 = _weight_frame(362, 18, 27, 0, zero_crc=True)
    f2 = _battery_frame(4, 85)
    f3 = _unit_frame(timemore.UNIT_GRAMS)
    raw = b"\x00\xff" + f1 + f2 + f3 + b"\xa5\x5a\x01\x01\x00\x09\x00"  # trailing truncated frame

    frames = timemore.extract_frames(raw)
    assert [(f.opcode, f.cmd) for f in frames] == [
        (timemore.OP_NOTIFY, timemore.CMD_WEIGHT),
        (timemore.OP_NOTIFY, timemore.CMD_BATTERY),
        (timemore.OP_NOTIFY, timemore.CMD_UNIT),
    ]
    w = timemore.parse_weight_payload(frames[0].payload)
    assert w == timemore.TimemoreWeightReading(grams=36.2, flow_gps=1.8, timer_ms=27000, overload=False)
    b = timemore.parse_battery_payload(frames[1].payload)
    assert b == timemore.TimemoreBatteryReading(bars=4, percent=85)
    assert timemore.parse_unit_payload(frames[2].payload) == "g"


def test_parse_negative_weight_8byte_payload_and_overload() -> None:
    neg = timemore.extract_frames(_weight_frame(-125, -5, 12, overload=None))[0]
    r_neg = timemore.parse_weight_payload(neg.payload)
    assert r_neg == timemore.TimemoreWeightReading(grams=-12.5, flow_gps=-0.5, timer_ms=12000, overload=False)

    ov = timemore.extract_frames(_weight_frame(12500, 0, 0, overload=1))[0]
    r_ov = timemore.parse_weight_payload(ov.payload)
    assert r_ov is not None and r_ov.overload is True


# ---- advertisement matching & registry --------------------------------------------------------


def test_timemore_advertisement_matching_avoids_false_positives() -> None:
    # Matches Dot & Basic 3 Link by model / Timemore name / FFF0 service
    assert timemore.is_timemore_advertisement(*_adv("TIMEMORE_Dot"))
    assert timemore.is_timemore_advertisement(*_adv("TES017-1234"))
    assert timemore.is_timemore_advertisement(*_adv("TES016"))
    assert timemore.is_timemore_advertisement(*_adv("TIMEMORE Basic 3 Link"))
    assert timemore.is_timemore_advertisement(*_adv("Dot", uuids=(timemore.SERVICE_UUID,)))
    assert timemore.is_timemore_advertisement(*_adv("Basic3", uuids=("fff0",)))

    # Must NOT match Echo Dot, legacy 0x181D Timemore Scale, virtual LMZ/Lunar bridges, or other scales
    assert not timemore.is_timemore_advertisement(*_adv("Echo Dot-4A2"))
    assert not timemore.is_timemore_advertisement(
        *_adv("TIMEMORE SCALE", uuids=(timemore.LEGACY_WEIGHT_SERVICE_UUID,))
    )
    assert not timemore.is_timemore_advertisement(*_adv("TIMEMORE SCALE"))
    assert not timemore.is_timemore_advertisement(*_adv("LMZ-BREWBYPROXY", uuids=(timemore.SERVICE_UUID,)))
    assert not timemore.is_timemore_advertisement(*_adv("BOOKOO_SC 123456"))
    assert not timemore.is_timemore_advertisement(*_adv("FELICITA"))

    # Bound MAC always matches (except virtual bridge names)
    assert timemore.is_timemore_advertisement(*_adv("Renamed", TIMEMORE_MAC), bound_mac=TIMEMORE_MAC)
    assert not timemore.is_timemore_advertisement(*_adv("Renamed", BOOKOO_MAC), bound_mac=TIMEMORE_MAC)


def test_timemore_driver_registered_with_expected_capabilities(tmp_path) -> None:
    assert scale_registry.get_driver("timemore") is TIMEMORE_DRIVER
    assert "timemore" in scale_registry.scale_type_choices()
    assert TIMEMORE_DRIVER.client_cls is TimemoreBleClient
    caps = TIMEMORE_CAPABILITIES.to_dict()
    assert {k for k, v in caps.items() if v} == {
        "tare",
        "timer",
        "power_off",
        "auto_shutdown_on_standby",
        "native_flow",
        "native_timer",
        "release_for_app",
    }
    assert scale_registry.detect_advertisement_driver(*_adv("TIMEMORE_Dot", TIMEMORE_MAC)) is TIMEMORE_DRIVER

    state = tmp_path / "state.json"
    state.write_text(json.dumps({"scale_mac": TIMEMORE_MAC, "scale_type": "timemore"}), encoding="utf-8")
    assert scale_registry.resolve_scale_type("auto", state) == "timemore"
    assert scale_registry.resolve_scan_types("timemore", "timemore") == ("timemore",)


# ---- client notifications & commands ----------------------------------------------------------


@pytest.mark.asyncio
async def test_client_commands_and_shutdown(tmp_path) -> None:
    client, _ = _make_client(tmp_path)
    assert await client.send_tare(force=True)
    await client.send_timer(acaia.TimerAction.START, reset_before_start=True)
    await client.send_timer(acaia.TimerAction.STOP)
    await client.send_timer(acaia.TimerAction.RESET)
    assert await client.send_shutdown()
    assert client._shutdown_requested_at > 0.0

    assert _drain(client) == [
        ("TARE", timemore.encode_tare()),
        ("TIMER_RESET", timemore.encode_timer_reset()),
        ("TIMER_START", timemore.encode_timer_start()),
        ("TIMER_STOP", timemore.encode_timer_stop()),
        ("TIMER_RESET", timemore.encode_timer_reset()),
        ("SHUTDOWN", timemore.encode_power_off()),
    ]


def test_client_drops_oz_and_overload_and_tracks_battery(tmp_path, caplog) -> None:
    client, session = _make_client(tmp_path)

    # Battery + valid gram measurement
    ms = client._process_notification(_battery_frame(4, 82) + _weight_frame(185, 21, 14, 0))
    assert len(ms) == 1
    assert ms[0].grams == 18.5
    assert ms[0].flow_gps == 2.1
    assert ms[0].timer_ms == 14000
    assert ms[0].battery_percent == 82
    assert session.battery_percent == 82

    # Switch to oz -> weight frames dropped, warning logged once
    with caplog.at_level("WARNING", logger=timemore_client.log.name):
        assert client._process_notification(_unit_frame(timemore.UNIT_OUNCES) + _weight_frame(10, 0, 0, 0)) == []
        assert client._process_notification(_weight_frame(12, 0, 0, 0)) == []
        assert sum("unit 'oz'" in r.getMessage() for r in caplog.records) == 1

    # Switch back to grams -> weight resumes
    ms_back = client._process_notification(_unit_frame(timemore.UNIT_GRAMS) + _weight_frame(200, 15, 16, 0))
    assert len(ms_back) == 1 and ms_back[0].grams == 20.0

    # Overload frame dropped
    assert client._process_notification(_weight_frame(15000, 0, 17, 1)) == []


@pytest.mark.asyncio
async def test_connect_streams_notifications_and_sends_init_commands(monkeypatch, tmp_path) -> None:
    session = BridgeSession()
    client = TimemoreBleClient(session=session, adapter="hci0", state_file=tmp_path / "state.json")
    client._running = True
    seen_flows: list[float] = []
    client.on_live_update = lambda: seen_flows.append(session.flow_gps)

    class _FakeBleak:
        def __init__(self, device, disconnected_callback, adapter, timeout) -> None:
            self.is_connected = True
            self._on_disconnect = disconnected_callback
            self.notify_cb = None
            self.services = SimpleNamespace(
                get_characteristic=lambda uuid: SimpleNamespace(
                    properties=["notify"] if uuid == timemore.NOTIFY_CHAR_UUID else ["write-without-response"]
                )
                if uuid in (timemore.NOTIFY_CHAR_UUID, timemore.WRITE_CHAR_UUID, timemore.DIS_MODEL_CHAR_UUID)
                else None
            )

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def read_gatt_char(self, uuid):
            return b"TES017"

        async def start_notify(self, uuid, cb):
            assert uuid == timemore.NOTIFY_CHAR_UUID
            self.notify_cb = cb
            cb(None, bytearray(_battery_frame(4, 91) + _weight_frame(360, 20, 25, 0)))
            asyncio.get_running_loop().call_later(0.05, lambda: self._on_disconnect(self))

    monkeypatch.setattr(timemore_client, "BleakClient", _FakeBleak)
    monkeypatch.setattr(bluez_recovery, "clear_stale_connection", lambda *_a, **_kw: asyncio.sleep(0))

    await client._connect_and_stream(TIMEMORE_MAC)
    assert session.weight_grams == 36.0
    assert 2.0 in seen_flows
    assert session.flow_gps == 0.0  # cleared on disconnect
    assert session.battery_percent == 91
    queued = _drain(client)
    assert [lbl for lbl, _ in queued] == ["SET_UNIT_GRAMS", "READ_BATTERY", "READ_UNIT"]
