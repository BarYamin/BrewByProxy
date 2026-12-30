"""Timemore Black Mirror open-scale BLE protocol (Dot TES017, Basic 3 Link TES016).

Implemented from TIMEMORE's published ``open-scale-protocol`` specification
(https://github.com/TIMEMORE-COFFEE/open-scale-protocol, CC BY 4.0 — Credit: TIMEMORE):

* Custom GATT Service: ``0xFFF0``
* Uplink (Notify): ``0xFFF1``
* Downlink (Write without response): ``0xFFF2``
* Frame format (big-endian multi-byte fields):
  ``[0xA5, 0x5A, opcode, cmd, len_hi, len_lo, *payload, crc_hi, crc_lo]``
  with CRC-16/IBM (init ``0xFFFF``, reflected poly ``0xA001``) over bytes ``0 .. 6+len-1``.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Optional

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from .scale_base import is_virtual_bridge_name

SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb"
NOTIFY_CHAR_UUID = "0000fff1-0000-1000-8000-00805f9b34fb"
WRITE_CHAR_UUID = "0000fff2-0000-1000-8000-00805f9b34fb"

DIS_MODEL_CHAR_UUID = "00002a24-0000-1000-8000-00805f9b34fb"
DIS_FIRMWARE_CHAR_UUID = "00002a26-0000-1000-8000-00805f9b34fb"
LEGACY_WEIGHT_SERVICE_UUID = "0000181d-0000-1000-8000-00805f9b34fb"

FRAME_HEADER = b"\xa5\x5a"
MIN_FRAME_LEN = 8  # 2 header + 1 opcode + 1 cmd + 2 length + 2 crc

OP_NOTIFY = 0x01
OP_READ = 0x02
OP_WRITE = 0x03

CMD_WEIGHT = 0x01
CMD_TIMER = 0x02
CMD_BATTERY = 0x05
CMD_UNIT = 0x06
CMD_POWER_OFF = 0x0B
CMD_TARE = 0x0D
CMD_FIRMWARE = 0x10

TIMER_START = 0x01
TIMER_PAUSE = 0x02
TIMER_RESET = 0x03

UNIT_GRAMS = 0x00
UNIT_OUNCES = 0x01


@dataclass(frozen=True)
class TimemoreFrame:
    """One decoded Timemore open-scale-protocol frame."""

    opcode: int
    cmd: int
    payload: bytes


@dataclass(frozen=True)
class TimemoreWeightReading:
    """Decoded ``0x01`` Weight / Flow / Timer notification."""

    grams: float
    flow_gps: float
    timer_ms: int
    overload: bool = False


@dataclass(frozen=True)
class TimemoreBatteryReading:
    """Decoded ``0x05`` Battery status notification/response."""

    bars: int
    percent: int


def crc16_ibm(data: bytes) -> int:
    """Computes CRC-16/IBM (Modbus variant: init 0xFFFF, reflected poly 0xA001)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def build_frame(opcode: int, cmd: int, payload: bytes = b"") -> bytes:
    """Builds a framed ``0xA55A`` packet with big-endian length and CRC-16/IBM."""
    body = FRAME_HEADER + struct.pack(">BBH", opcode & 0xFF, cmd & 0xFF, len(payload)) + payload
    crc = crc16_ibm(body)
    return body + struct.pack(">H", crc)


def encode_tare() -> bytes:
    return build_frame(OP_WRITE, CMD_TARE)


def encode_power_off() -> bytes:
    return build_frame(OP_WRITE, CMD_POWER_OFF)


def encode_timer_start() -> bytes:
    return build_frame(OP_WRITE, CMD_TIMER, bytes([TIMER_START]))


def encode_timer_stop() -> bytes:
    return build_frame(OP_WRITE, CMD_TIMER, bytes([TIMER_PAUSE]))


def encode_timer_reset() -> bytes:
    return build_frame(OP_WRITE, CMD_TIMER, bytes([TIMER_RESET]))


def encode_set_unit_grams() -> bytes:
    return build_frame(OP_WRITE, CMD_UNIT, bytes([UNIT_GRAMS]))


def encode_read_battery() -> bytes:
    return build_frame(OP_READ, CMD_BATTERY)


def encode_read_unit() -> bytes:
    return build_frame(OP_READ, CMD_UNIT)


def encode_read_firmware() -> bytes:
    return build_frame(OP_READ, CMD_FIRMWARE)


def extract_frames(raw: bytes) -> list[TimemoreFrame]:
    """Extracts one or more ``0xA55A`` frames from a BLE notification chunk.

    Per Timemore's spec §3, the trailing 2-byte CRC field may be reserved on
    some scale notifications, so we validate header, opcode, and exact byte
    bounds without rejecting notifications whose CRC is zeroed.
    """
    frames: list[TimemoreFrame] = []
    n = len(raw)
    offset = 0
    while offset <= n - MIN_FRAME_LEN:
        if raw[offset] != 0xA5 or raw[offset + 1] != 0x5A:
            offset += 1
            continue
        opcode = raw[offset + 2]
        cmd = raw[offset + 3]
        data_len = (raw[offset + 4] << 8) | raw[offset + 5]
        frame_end = offset + 6 + data_len + 2
        if frame_end > n:
            break
        payload = bytes(raw[offset + 6 : offset + 6 + data_len])
        frames.append(TimemoreFrame(opcode=opcode, cmd=cmd, payload=payload))
        offset = frame_end
    return frames


def parse_weight_payload(payload: bytes) -> Optional[TimemoreWeightReading]:
    """Decodes a ``0x01`` Weight/Flow/Timer payload (8 or 9 bytes)."""
    if len(payload) < 8:
        return None
    raw_weight, raw_flow, raw_timer_s = struct.unpack(">ihH", payload[:8])
    overload = bool(payload[8]) if len(payload) >= 9 else False
    return TimemoreWeightReading(
        grams=raw_weight / 10.0,
        flow_gps=raw_flow / 10.0,
        timer_ms=raw_timer_s * 1000,
        overload=overload,
    )


def parse_battery_payload(payload: bytes) -> Optional[TimemoreBatteryReading]:
    """Decodes a ``0x05`` Battery payload (bars, percent)."""
    if len(payload) < 2:
        return None
    return TimemoreBatteryReading(
        bars=int(payload[0]),
        percent=max(0, min(100, int(payload[1]))),
    )


def parse_unit_payload(payload: bytes) -> Optional[str]:
    """Decodes a ``0x06`` Weight Unit payload (``0`` -> ``'g'``, ``1`` -> ``'oz'``)."""
    if len(payload) < 1:
        return None
    if payload[0] == UNIT_GRAMS:
        return "g"
    if payload[0] == UNIT_OUNCES:
        return "oz"
    return None


def _normalized_service_uuids(adv: AdvertisementData) -> set[str]:
    out: set[str] = set()
    for u in getattr(adv, "service_uuids", None) or ():
        s = str(u).strip().lower()
        if len(s) == 4:
            s = f"0000{s}-0000-1000-8000-00805f9b34fb"
        out.add(s)
    return out


def is_timemore_advertisement(
    device: BLEDevice,
    adv: AdvertisementData,
    bound_mac: Optional[str] = None,
) -> bool:
    """Matches Timemore open-scale-protocol devices (Dot TES017 / Basic 3 Link TES016).

    Deliberately excludes legacy ``0x181D`` Timemore scales (different protocol)
    and unrelated devices containing 'Dot' (such as smart speakers) unless they
    advertise the ``0xFFF0`` scale service or explicit Timemore/TES model markers.
    """
    name = (adv.local_name or device.name or "").strip().upper()
    if is_virtual_bridge_name(name):
        return False
    addr = (device.address or "").upper()
    if bound_mac:
        return addr == bound_mac.upper()

    uuids = _normalized_service_uuids(adv)
    has_fff0 = SERVICE_UUID in uuids
    if LEGACY_WEIGHT_SERVICE_UUID in uuids and not has_fff0:
        return False

    if "TES017" in name or "TES016" in name:
        return True
    if "TIMEMORE" in name and any(tok in name for tok in ("DOT", "BASIC", "LINK")):
        return True
    if has_fff0 and any(tok in name for tok in ("TIMEMORE", "DOT", "BASIC3", "BASIC 3")):
        return True
    return False
