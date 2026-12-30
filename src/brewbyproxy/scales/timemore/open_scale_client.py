"""Timemore Black Mirror (Dot TES017 / Basic 3 Link TES016) driver on BaseScaleClient.

Uses TIMEMORE's published ``open-scale-protocol`` (service ``0xFFF0``, notify
``0xFFF1``, write ``0xFFF2``). All radio-agnostic plumbing (binding, ``state.json``,
BlueZ stale-link recovery, release window, command debouncing/pacing, auto-tare,
1st-drop timer start) is inherited from ``BaseScaleClient``.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional, Sequence

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from ...ble import acaia_protocol as acaia
from ..base import (
    DIRECT_CONNECT_TIMEOUT_SEC,
    BaseScaleClient,
    ScaleCapabilities,
    ScaleDriver,
    ScaleMeasurement,
)

from . import open_scale_protocol as timemore

if TYPE_CHECKING:
    from ...brew.state_machine import BridgeSession

log = logging.getLogger(__name__)

TIMEMORE_CAPABILITIES = ScaleCapabilities(
    tare=True,
    timer=True,
    power_off=True,
    auto_shutdown_on_standby=True,
    native_flow=True,
    native_timer=True,
    release_for_app=True,
)

_TIMER_COMMANDS = {
    acaia.TimerAction.START: timemore.encode_timer_start,
    acaia.TimerAction.STOP: timemore.encode_timer_stop,
    acaia.TimerAction.RESET: timemore.encode_timer_reset,
}


class TimemoreBleClient(BaseScaleClient):
    """Auto-reconnecting Timemore Black Mirror Dot / Basic 3 Link scale driver."""

    SCALE_TYPE = "timemore"
    DISPLAY_NAME = "Timemore"
    SCALE_LABEL = "Timemore Scale"
    CAPABILITIES = TIMEMORE_CAPABILITIES

    def __init__(
        self,
        session: BridgeSession,
        adapter: str = "hci0",
        pinned_mac: Optional[str] = None,
        state_file: Optional[Path] = None,
        on_battery_changed: Optional[Callable[[int], None]] = None,
        hci_monitor: Optional[Any] = None,
        scan_types: Optional[Sequence[str]] = None,
    ) -> None:
        super().__init__(
            session=session,
            adapter=adapter,
            pinned_mac=pinned_mac,
            state_file=state_file,
            on_battery_changed=on_battery_changed,
            hci_monitor=hci_monitor,
            scan_types=scan_types,
        )
        self._write_with_response = False
        self._current_unit: str = "g"
        self._warned_unit: Optional[str] = None
        self._warned_overload: bool = False
        self._battery_percent: Optional[int] = None

    # ---- BaseScaleClient protocol hooks ---------------------------------------------------

    def matches_advertisement(
        self,
        device: BLEDevice,
        adv: AdvertisementData,
        bound_mac: Optional[str] = None,
    ) -> bool:
        return timemore.is_timemore_advertisement(device, adv, bound_mac=bound_mac)

    def _encode_tare(self) -> Optional[bytes]:
        return timemore.encode_tare()

    def _encode_timer(self, action: acaia.TimerAction) -> Optional[bytes]:
        builder = _TIMER_COMMANDS.get(action)
        return builder() if builder is not None else None

    async def send_shutdown(self) -> bool:
        """Remotely powers off / sleeps the Timemore scale (Cmd 0x0B)."""
        queued = self._enqueue("SHUTDOWN", timemore.encode_power_off(), 0.0)
        if queued:
            self._shutdown_requested_at = time.monotonic()
        return queued

    async def _write_command(self, client: BleakClient, label: str, payload: bytes) -> None:
        await client.write_gatt_char(
            timemore.WRITE_CHAR_UUID,
            payload,
            response=self._write_with_response,
        )
        log.info("Timemore TX %s (%s)", label, payload.hex(" "))

    # ---- incoming frames ------------------------------------------------------------------

    def _process_notification(self, raw: bytes) -> list[ScaleMeasurement]:
        """Processes all frames in one 0xFFF1 notification, returning valid weight measurements."""
        measurements: list[ScaleMeasurement] = []
        for frame in timemore.extract_frames(raw):
            if frame.opcode not in (timemore.OP_NOTIFY, timemore.OP_READ):
                continue

            if frame.cmd == timemore.CMD_BATTERY:
                batt = timemore.parse_battery_payload(frame.payload)
                if batt is not None:
                    self._battery_percent = batt.percent
                    prev_batt = self._session.battery_percent
                    self._session.set_battery_percent(batt.percent)
                    if batt.percent != self._persisted_battery:
                        self._persisted_battery = batt.percent
                        self._save_battery(batt.percent)
                    if batt.percent != prev_batt and self.on_battery_changed is not None:
                        self.on_battery_changed(batt.percent)
                continue

            if frame.cmd == timemore.CMD_UNIT:
                unit = timemore.parse_unit_payload(frame.payload)
                if unit is not None:
                    self._current_unit = unit
                    if unit == "g":
                        self._warned_unit = None
                    elif unit != self._warned_unit:
                        self._warned_unit = unit
                        log.warning(
                            "Timemore reports unit %r: ignoring weight until switched back to grams",
                            unit,
                        )
                continue

            if frame.cmd == timemore.CMD_FIRMWARE:
                fw_str = frame.payload.decode("ascii", errors="replace").strip("\x00 \r\n")
                if fw_str:
                    log.info("Timemore firmware version: %s", fw_str)
                continue

            if frame.cmd == timemore.CMD_WEIGHT:
                reading = timemore.parse_weight_payload(frame.payload)
                if reading is None:
                    continue
                if reading.overload:
                    if not self._warned_overload:
                        self._warned_overload = True
                        log.warning("Timemore reports overload: ignoring weight frame")
                    continue
                self._warned_overload = False

                if self._current_unit != "g":
                    if self._current_unit != self._warned_unit:
                        self._warned_unit = self._current_unit
                        log.warning(
                            "Timemore reports unit %r: ignoring weight until switched back to grams",
                            self._current_unit,
                        )
                    continue

                battery = (
                    self._battery_percent
                    if self._battery_percent is not None
                    else self._session.battery_percent
                )
                measurements.append(
                    ScaleMeasurement(
                        grams=round(reading.grams, 2),
                        timer_ms=reading.timer_ms,
                        battery_percent=battery,
                        flow_gps=round(reading.flow_gps, 2),
                    )
                )
        return measurements

    def _reset_link_state(self) -> None:
        self._current_unit = "g"
        self._warned_unit = None
        self._warned_overload = False
        self._last_scale_timer_ms = None
        self._scale_timer_advanced_at = 0.0
        self._last_tare_tx_at = 0.0
        self._last_tare_written_at = 0.0
        self._last_timer_start_tx_at = 0.0
        self._last_write_at = 0.0

    async def _read_device_info(self, client: BleakClient) -> None:
        """Best-effort log of Device Information Service model & firmware strings."""
        parts: list[str] = []
        for label, uuid in (
            ("model", timemore.DIS_MODEL_CHAR_UUID),
            ("fw", timemore.DIS_FIRMWARE_CHAR_UUID),
        ):
            if client.services.get_characteristic(uuid) is None:
                continue
            try:
                val = bytes(await client.read_gatt_char(uuid)).decode("utf-8", errors="replace").strip("\x00 \r\n")
                if val:
                    parts.append(f"{label}={val}")
            except Exception:
                pass
        if parts:
            log.info("Timemore Device Info: %s", ", ".join(parts))

    async def _connect_and_stream_once(self, device: BLEDevice | str, *, direct: bool = False) -> None:
        disconnected = asyncio.Event()
        connected_ready = False
        connected_at: Optional[float] = None
        rx_frames = 0
        addr = device.address if isinstance(device, BLEDevice) else str(device)
        label_name = (device.name if isinstance(device, BLEDevice) else None) or self._bound_name or "Timemore"

        def _on_disconnect(_: BleakClient) -> None:
            if not connected_ready:
                log.debug("Ignoring transient pre-ready Timemore disconnect callback (%s)", addr)
                return
            details = [f"rx={rx_frames} frames"]
            if connected_at is not None:
                details.append(f"dur={max(0.0, time.monotonic() - connected_at):.1f}s")
            if self._last_rssi is not None:
                details.append(f"last_rssi={self._last_rssi}dBm")
            hci_evt = self._hci_monitor.recent_disconnect_for(addr) if self._hci_monitor is not None else None
            hci_reason = hci_evt.reason_code if hci_evt is not None else None
            if hci_evt is not None:
                details.append(f"hci=0x{hci_evt.reason_code:02X} ({hci_evt.reason_name})")
            now_disc = time.monotonic()
            log.info("Timemore disconnected (%s, %s)", addr, ", ".join(details))
            if self._is_intentional_poweroff(hci_reason, now=now_disc):
                self._prefer_direct_reconnect = False
                self._unexpected_drop_at = None
                self._reconnect_attempt_num = 0
                self._scan_misses = 0
                self._shutdown_requested_at = 0.0
            elif rx_frames > 0 and self._running and not self.is_link_paused():
                self._prefer_direct_reconnect = True
                self._last_direct_connect_at = 0.0
                self._unexpected_drop_at = now_disc
                self._reconnect_attempt_num = 0
                self._scan_pause_logged_until = 0.0
            self._reset_link_state()
            self._session.mark_scale_disconnected()
            if self.on_live_update is not None:
                self.on_live_update()
            disconnected.set()

        def _on_notify(_: object, data: bytearray) -> None:
            nonlocal rx_frames
            raw = bytes(data)
            measurements = self._process_notification(raw)
            if not measurements:
                log.debug("Timemore RX (control/non-weight): %s", raw.hex(" "))
                return
            for m in measurements:
                rx_frames += 1
                if self._handle_measurement(m):
                    asyncio.create_task(self.send_timer(acaia.TimerAction.START, reset_before_start=False))

        self._reset_link_state()
        rssi_note = f", rssi={self._last_rssi}dBm" if self._last_rssi is not None and not direct else ""
        log.info("Connecting to Timemore '%s' (%s%s%s)...", label_name, addr, ", direct" if direct else "", rssi_note)
        async with BleakClient(
            device,
            disconnected_callback=_on_disconnect,
            adapter=self._adapter,
            timeout=DIRECT_CONNECT_TIMEOUT_SEC if direct else 10.0,
        ) as client:
            disconnected.clear()
            connected_ready = True
            connected_at = time.monotonic()
            reconnected_after = connected_at - self._unexpected_drop_at if self._unexpected_drop_at is not None else None
            self._scan_misses = 0
            self._prefer_direct_reconnect = False
            self._unexpected_drop_at = None
            self._reconnect_attempt_num = 0
            self._scan_pause_logged_until = 0.0

            notify_char = client.services.get_characteristic(timemore.NOTIFY_CHAR_UUID)
            write_char = client.services.get_characteristic(timemore.WRITE_CHAR_UUID)
            if notify_char is None or write_char is None:
                raise RuntimeError(
                    f"Timemore characteristics ({timemore.NOTIFY_CHAR_UUID} / {timemore.WRITE_CHAR_UUID}) not found on {addr}"
                )
            self._write_with_response = "write-without-response" not in write_char.properties
            self._client = client
            await client.start_notify(timemore.NOTIFY_CHAR_UUID, _on_notify)
            await self._read_device_info(client)

            # Ensure grams unit for Brew-by-Weight safety and fetch initial battery & unit state.
            self._enqueue("SET_UNIT_GRAMS", timemore.encode_set_unit_grams(), 0.0)
            self._enqueue("READ_BATTERY", timemore.encode_read_battery(), 0.0)
            self._enqueue("READ_UNIT", timemore.encode_read_unit(), 0.0)

            rec_note = f", recovered in {reconnected_after:.1f}s" if reconnected_after is not None else ""
            log.info(
                "Timemore connected%s & streaming weight (%s%s)",
                " via direct fallback" if direct else "",
                addr,
                rec_note,
            )
            while self._running and not disconnected.is_set() and not self.is_link_paused() and client.is_connected:
                await asyncio.sleep(0.5)
            if not disconnected.is_set():
                reason = "stopping" if not self._running else "released or link lost"
                log.info("Timemore stream ended (%s, reason=%s, rx=%d frames)", addr, reason, rx_frames)
        self._client = None


TIMEMORE_DRIVER = ScaleDriver(
    scale_type=TimemoreBleClient.SCALE_TYPE,
    display_name=TimemoreBleClient.DISPLAY_NAME,
    default_label=TimemoreBleClient.SCALE_LABEL,
    capabilities=TIMEMORE_CAPABILITIES,
    client_cls=TimemoreBleClient,
    matches_advertisement=timemore.is_timemore_advertisement,
)

__all__ = ["TIMEMORE_CAPABILITIES", "TIMEMORE_DRIVER", "TimemoreBleClient"]
