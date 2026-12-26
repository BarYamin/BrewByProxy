"""Felicita Arc / Incline / Parallel BLE protocol (service 0xFFE0, one characteristic 0xFFE1).

Weight notifications on 0xFFE1 (verified with btmon on a Felicita Arc against the scale display):

    [0]=0x01 [1]=0x02 [2]=sign '+'/'-' [3..8]=6 ASCII digits in 0.01 g [9..10]=unit (" g")
    [15]=raw battery level

Commands are single ASCII bytes written to the same characteristic: T(are), R (timer start),
S (timer stop), C (timer reset). Layout and commands match the published implementations
(Beanconqueror, pyfelicita, ESP32Arduino-BLEScale).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from .scale_base import is_virtual_bridge_name

SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
CHAR_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"

CMD_TARE = b"T"
CMD_TIMER_START = b"R"
CMD_TIMER_STOP = b"S"
CMD_TIMER_RESET = b"C"

# Raw battery byte range that matched the official Felicita app (Apollo2 issue #14).
BATTERY_RAW_EMPTY = 136
BATTERY_RAW_FULL = 159  # a fully charged Felicita Arc reports 159-160; 160 clamps to 100


@dataclass(frozen=True)
class FelicitaReading:
    grams: float
    unit: Optional[str]
    battery_percent: Optional[int]


def battery_percent_from_raw(raw: int) -> int:
    span = BATTERY_RAW_FULL - BATTERY_RAW_EMPTY
    pct = round((raw - BATTERY_RAW_EMPTY) * 100 / span)
    return max(0, min(100, pct))


def parse_frame(data: bytes) -> Optional[FelicitaReading]:
    """Decodes one FFE1 notification; None if it is not a weight frame."""
    if len(data) < 9 or data[0] != 0x01 or data[1] != 0x02 or data[2] not in (0x2B, 0x2D):
        return None
    digits = data[3:9]
    if not all(0x30 <= b <= 0x39 for b in digits):
        return None
    centigrams = int(digits.decode("ascii"))
    grams = (-centigrams if data[2] == 0x2D else centigrams) / 100.0
    unit: Optional[str] = None
    if len(data) >= 11:
        unit = bytes(data[9:11]).decode("ascii", errors="replace").strip().lower() or None
    battery: Optional[int] = None
    if len(data) >= 16:
        battery = battery_percent_from_raw(data[15])
    return FelicitaReading(grams=grams, unit=unit, battery_percent=battery)


def is_felicita_advertisement(
    device: BLEDevice,
    adv: AdvertisementData,
    bound_mac: Optional[str] = None,
) -> bool:
    """True for the bound MAC, or (unbound) any device whose name contains FELICITA."""
    name = (adv.local_name or device.name or "").strip().upper()
    if is_virtual_bridge_name(name):
        return False  # never bind to a virtual Acaia scale, including this bridge itself
    addr = (device.address or "").upper()
    if bound_mac:
        return addr == bound_mac.upper()
    return "FELICITA" in name
