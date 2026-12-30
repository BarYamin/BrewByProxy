# Adding a New BLE Scale Driver

**BrewByProxy** uses a modular scale driver architecture built on `BaseScaleClient` (`src/brewbyproxy/scales/base.py`) and `scales/registry.py`, with one subpackage per brand under `src/brewbyproxy/scales/<brand>/` so a brand can host multiple scale/protocol implementations side by side. Adding support for another BLE espresso scale typically takes **~120–220 lines of focused code** — you only implement the scale's BLE framing and command encoding while inheriting all radio-agnostic bridge plumbing for free.

---

## What `BaseScaleClient` Already Handles for You

Every subclass of `BaseScaleClient` automatically gets:

- **Pairing & persistence:** Portal scan picker, `state.json` bound MAC/name/scale-type persistence, and automatic backend switching when a user pairs a different scale type under `SCALE_TYPE=auto`.
- **Resilient BLE lifecycle:** Event-driven discovery scans, direct-connect fallback when discovery misses, BlueZ stale-connection cleanup (`ble/recovery.py`), and HCI disconnect reason logging.
- **5-minute Official App Release:** Temporarily disconnects and pauses auto-reconnect so users can open the manufacturer's app.
- **Command queue, debouncing & pacing:** Duplicate `TARE` / `TIMER_START` suppression, `POST_TARE_QUIET_SEC` spacing before timer commands, and `MIN_WRITE_SPACING_SEC` write throttling.
- **Smart Brew-by-Weight behaviors:** Auto-tare on cup settle, 1st-drop timer start, battery persistence + Home Assistant updates, and live SSE triggers via `_handle_measurement(ScaleMeasurement(...))`.
- **Software flow estimation:** `ScaleFlowEstimator` (least-squares rolling slope in `g/s`) for scales that do not report native flow rate.
- **Capability-driven UI & HA gating:** Web Portal controls (`data-cap`) and Home Assistant entities automatically show or hide based on the driver's `ScaleCapabilities`.

---

## The 3-File Driver Blueprint

### 1. Pure Protocol Module — `src/brewbyproxy/scales/<brand>/<model>_protocol.py`

Keep BLE frame parsing, command bytes, and advertisement matching pure and easy to unit-test without BlueZ/hardware:

- Define `SERVICE_UUID` / characteristic UUIDs and command byte builders (`CMD_TARE`, timer start/stop/reset, etc.).
- Implement `parse_frame(data: bytes) -> Optional[<Scale>Reading]` returning grams, unit (if present in the frame), optional timer/flow/battery.
- Implement `is_<scale>_advertisement(device, adv, bound_mac=None) -> bool`:
  - **Always guard against self-binding** to BrewByProxy's own virtual La Marzocco/Acaia peripheral (`is_virtual_bridge_name(name)` rejects `LMZ-`, `LUNAR-`, `ACAIA`).
  - *(Exception: for a standard non-LM Acaia driver, reject `LMZ-` and compare against the bridge's own static MAC instead of blocking `LUNAR-` / `ACAIA`.)*
  - Match by exact `bound_mac` when paired; when unbound, match on reliable scale name/service UUIDs (avoid matching solely on generic UART UUIDs like `0xFFE0` or `0xFFF0` without checking the advertised name).

### 2. Driver Client — `src/brewbyproxy/scales/<brand>/<model>_client.py`

Subclass `BaseScaleClient`, declare `ScaleCapabilities`, and export `<SCALE>_DRIVER` (and re-export it from `src/brewbyproxy/scales/<brand>/__init__.py`):

```python
from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from ...ble import acaia_protocol as acaia
from ..base import (
    DIRECT_CONNECT_TIMEOUT_SEC,
    BaseScaleClient,
    ScaleCapabilities,
    ScaleDriver,
    ScaleFlowEstimator,
    ScaleMeasurement,
)
from . import mymodel_protocol as proto

log = logging.getLogger(__name__)

MYSCALE_CAPABILITIES = ScaleCapabilities(
    tare=True,
    timer=True,
    native_flow=False,   # True if the scale reports flow natively
    native_timer=False,  # True if weight frames include a ticking timer
    release_for_app=True,
)


class MyScaleBleClient(BaseScaleClient):
    SCALE_TYPE = "myscale"
    DISPLAY_NAME = "MyScale"
    SCALE_LABEL = "MyScale Espresso Scale"
    CAPABILITIES = MYSCALE_CAPABILITIES

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._flow = ScaleFlowEstimator()
        self._write_with_response = False
        self._warned_unit: Optional[str] = None

    def matches_advertisement(
        self, device: BLEDevice, adv: AdvertisementData, bound_mac: Optional[str] = None
    ) -> bool:
        return proto.is_myscale_advertisement(device, adv, bound_mac=bound_mac)

    def _encode_tare(self) -> Optional[bytes]:
        return proto.CMD_TARE

    def _encode_timer(self, action: acaia.TimerAction) -> Optional[bytes]:
        return proto.TIMER_COMMANDS.get(action)

    async def _write_command(self, client: BleakClient, label: str, payload: bytes) -> None:
        await client.write_gatt_char(proto.WRITE_CHAR_UUID, payload, response=self._write_with_response)

    def _on_command_written(self, label: str, payload: bytes, written_at: float) -> None:
        super()._on_command_written(label, payload, written_at)
        if label in ("TARE", "AUTO_TARE"):
            self._flow.reset()  # avoid fake negative flow spikes when weight zeroes

    def _measurement_from_frame(self, raw: bytes, now: float) -> Optional[ScaleMeasurement]:
        reading = proto.parse_frame(raw)
        if reading is None:
            return None
        # CRITICAL: Never feed oz/lb weights into Brew-by-Weight as grams!
        if reading.unit is not None and reading.unit != "g":
            if reading.unit != self._warned_unit:
                self._warned_unit = reading.unit
                log.warning("%s reports unit %r: ignoring weight until switched to grams", self.DISPLAY_NAME, reading.unit)
            return None
        self._warned_unit = None
        battery = self._session.battery_percent if reading.battery_percent is None else reading.battery_percent
        return ScaleMeasurement(
            grams=reading.grams,
            timer_ms=reading.timer_ms or 0,
            battery_percent=battery,
            flow_gps=round(self._flow.feed(now, reading.grams), 2),
        )

    async def _connect_and_stream_once(self, device: BLEDevice | str, *, direct: bool = False) -> None:
        # Connect with BleakClient, inspect characteristic properties for write-without-response,
        # subscribe to notifications, pass each ScaleMeasurement to self._handle_measurement(m),
        # and handle _on_disconnect (checking self._is_intentional_poweroff(hci_reason, now=now_disc)).
        ...


MYSCALE_DRIVER = ScaleDriver(
    scale_type=MyScaleBleClient.SCALE_TYPE,
    display_name=MyScaleBleClient.DISPLAY_NAME,
    default_label=MyScaleBleClient.SCALE_LABEL,
    capabilities=MYSCALE_CAPABILITIES,
    client_cls=MyScaleBleClient,
    matches_advertisement=proto.is_myscale_advertisement,
)
```

For complete reference implementations, inspect `src/brewbyproxy/scales/base.py`, `src/brewbyproxy/scales/bookoo/`, `src/brewbyproxy/scales/felicita/`, and `src/brewbyproxy/scales/timemore/`.

### 3. Register the Driver & Add Tests

1. Register `<SCALE>_DRIVER` in `_ensure_builtins_loaded()` inside `src/brewbyproxy/scales/registry.py` (2 lines).
2. Add focused unit tests in `tests/test_<scale>_driver.py` covering:
   - Weight frame parsing (positive, negative, zero, malformed/short frames, battery clamping).
   - Non-gram unit rejection (`oz`/`lb` frames dropped; warning resets when returning to grams).
   - Advertisement filtering (bound MAC, unbound match, virtual bridge rejection).
   - Registry lookup, `ScaleCapabilities`, command encoding, `ScaleFlowEstimator` reset on tare, and BLE stream connect/disconnect + intentional power-off handling.

---

## Brew-by-Weight Safety & Quality Checklist

Before opening a PR for a new scale driver, please verify:

- [ ] **Non-gram unit safety:** If the scale can switch to `oz` or `lb`, drop non-gram frames with a deduplicated warning so ounces can never over-extract a Brew-by-Weight shot.
- [ ] **Reset flow estimator on tare:** Call `self._flow.reset()` in `_on_command_written` for `TARE` / `AUTO_TARE` when `native_flow=False`.
- [ ] **Write mode detection:** Check `"write-without-response" not in char.properties` on the GATT write characteristic instead of hardcoding `response=False` or `response=True`.
- [ ] **Quiet intentional power-off:** In `_on_disconnect`, check `self._is_intentional_poweroff(hci_reason, now=now_disc)` so turning off the scale (`HCI 0x15`) clears hot-reconnect state instead of spamming reconnect attempts for 120 s.
- [ ] **Accurate `ScaleCapabilities`:** Only enable flags the hardware genuinely supports — every disabled flag cleanly hides unsupported controls in the Web Portal and marks unsupported HA entities unavailable.
- [ ] **Hardware-verified:** Drivers should be tested on a real scale (live pairing, tare, timer, Brew-by-Weight shot, and power-off/reconnect). Please note the exact scale model and firmware version tested in your PR description!
- [ ] **Target `beta`:** Open PRs against the **`beta`** branch and confirm `pytest -v` passes.

---

## Great Community Scale Candidates

If you own one of these scales and want to contribute a hardware-tested driver, their BLE protocols are well documented in the open-source espresso community (Beanconqueror, Decent `de1app`, `pyacaia`, `ESP32Arduino-BLEScale`):

| Scale Family | Protocol Notes | BBW Fit |
|---|---|---|
| **Standard (Non-LM) Acaia** (Lunar, Lunar 2021, Pyxis, Pearl / Pearl S) | `0xEF 0xDD` framing already in `acaia_protocol.py`; Classic (`0x1820`/`0x2A80`) & Lunar 2021/Pyxis (`49535343-...`) UUIDs. Remember to filter bridge's own MAC / `LMZ-` without blocking `LUNAR-`/`ACAIA`. | Excellent (10 Hz) |
| **Decent Scale / Half Decent Scale** | Official open-source protocol (`0xFFF0` / `0xFFF4` notify / `0x36F5` write, 7-byte XOR frames). | Excellent (10 Hz) |
| **Timemore** (Open Scale Protocol: Basic 3 Link / Dot / TES017) | Official Open Scale Protocol (`0xFFF0` / `0xFFF1` / `0xFFF2`, `0xA55A` + CRC-16, native weight + flow + timer). | Excellent (10 Hz, native flow) |
| **Eureka Precisa** | 11-byte binary notifications on `0xFFF0` / `0xFFF1` / `0xFFF2` (weight, tare, timer). | Very good |
| **DiFluid Microbalance / Ti** | Binary protocol on `0x00EE`; pair with `ScaleFlowEstimator` for smooth flow curves. | Good |
