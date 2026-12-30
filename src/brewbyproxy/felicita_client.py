"""Felicita Arc / Incline / Parallel scale driver built on BaseScaleClient.

Everything radio-agnostic (pairing & ``state.json``, discovery/reconnect, BlueZ stale-link recovery,
release window, command debouncing & pacing, auto-tare, 1st-drop timer start) comes from
``BaseScaleClient``. This module only adds the Felicita specifics: one notify/write characteristic
(0xFFE1), the ASCII weight frame decoder, single-byte commands, and a software flow estimate (the
scale reports neither flow nor a timer value).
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

from . import acaia_protocol as acaia
from . import felicita_protocol as felicita
from .scale_base import (
    DIRECT_CONNECT_TIMEOUT_SEC,
    BaseScaleClient,
    ScaleCapabilities,
    ScaleDriver,
    ScaleFlowEstimator,
    ScaleMeasurement,
)

if TYPE_CHECKING:
    from .state_machine import BridgeSession

log = logging.getLogger(__name__)

FELICITA_CAPABILITIES = ScaleCapabilities(
    tare=True,
    timer=True,  # R / S / C drive the timer on the scale display
    native_flow=False,  # flow is estimated from the weight slope (ScaleFlowEstimator)
    native_timer=False,  # weight frames carry no timer value
    release_for_app=True,
)

_TIMER_COMMANDS = {
    acaia.TimerAction.START: felicita.CMD_TIMER_START,
    acaia.TimerAction.STOP: felicita.CMD_TIMER_STOP,
    acaia.TimerAction.RESET: felicita.CMD_TIMER_RESET,
}


class FelicitaBleClient(BaseScaleClient):
    """Auto-reconnecting Felicita driver (weight, battery, tare and timer)."""

    SCALE_TYPE = "felicita"
    DISPLAY_NAME = "Felicita"
    SCALE_LABEL = "Felicita Scale"
    CAPABILITIES = FELICITA_CAPABILITIES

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
        self._flow = ScaleFlowEstimator()
        self._write_with_response = False
        self._warned_unit: Optional[str] = None

    # ---- BaseScaleClient protocol hooks ---------------------------------------------------

    def matches_advertisement(
        self,
        device: BLEDevice,
        adv: AdvertisementData,
        bound_mac: Optional[str] = None,
    ) -> bool:
        return felicita.is_felicita_advertisement(device, adv, bound_mac=bound_mac)

    def _encode_tare(self) -> Optional[bytes]:
        return felicita.CMD_TARE

    def _encode_timer(self, action: acaia.TimerAction) -> Optional[bytes]:
        return _TIMER_COMMANDS.get(action)

    async def _write_command(self, client: BleakClient, label: str, payload: bytes) -> None:
        await client.write_gatt_char(felicita.CHAR_UUID, payload, response=self._write_with_response)
        log.info("Felicita TX %s (%r)", label, payload)

    def _on_command_written(self, label: str, payload: bytes, written_at: float) -> None:
        super()._on_command_written(label, payload, written_at)
        if label in ("TARE", "AUTO_TARE"):
            self._flow.reset()  # the weight steps to 0: not a flow

    # ---- measurements ---------------------------------------------------------------------

    def _measurement_from_frame(self, raw: bytes, now: float) -> Optional[ScaleMeasurement]:
        reading = felicita.parse_frame(raw)
        if reading is None:
            return None
        if reading.unit is not None and reading.unit != "g":
            # oz values must never reach Brew-by-Weight as grams: drop the frame (weight goes stale).
            if reading.unit != self._warned_unit:
                self._warned_unit = reading.unit
                log.warning("Felicita reports unit %r: ignoring weight until the scale is switched to grams", reading.unit)
            return None
        self._warned_unit = None  # warn again if the scale is switched away from grams later
        battery = reading.battery_percent
        return ScaleMeasurement(
            grams=reading.grams,
            timer_ms=0,
            battery_percent=self._session.battery_percent if battery is None else battery,
            flow_gps=round(self._flow.feed(now, reading.grams), 2),
        )

    def _reset_link_state(self) -> None:
        self._warned_unit = None
        self._last_scale_timer_ms = None
        self._scale_timer_advanced_at = 0.0
        self._last_tare_tx_at = 0.0
        self._last_tare_written_at = 0.0
        self._last_timer_start_tx_at = 0.0
        self._last_write_at = 0.0
        self._flow.reset()

    async def _connect_and_stream_once(self, device: BLEDevice | str, *, direct: bool = False) -> None:
        disconnected = asyncio.Event()
        connected_ready = False
        connected_at: Optional[float] = None
        rx_frames = 0
        addr = device.address if isinstance(device, BLEDevice) else str(device)
        label_name = (device.name if isinstance(device, BLEDevice) else None) or self._bound_name or "Felicita"

        def _on_disconnect(_: BleakClient) -> None:
            if not connected_ready:
                log.debug("Ignoring transient pre-ready Felicita disconnect callback (%s)", addr)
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
            log.info("Felicita disconnected (%s, %s)", addr, ", ".join(details))
            if self._is_intentional_poweroff(hci_reason, now=now_disc):
                # Switched off at the scale: no hot reconnect, wait quietly for it to advertise again.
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
            m = self._measurement_from_frame(bytes(data), time.monotonic())
            if m is None:
                log.debug("Felicita RX (not a weight frame): %s", bytes(data).hex(" "))
                return
            rx_frames += 1
            if self._handle_measurement(m):
                asyncio.create_task(self.send_timer(acaia.TimerAction.START, reset_before_start=False))

        self._reset_link_state()
        rssi_note = f", rssi={self._last_rssi}dBm" if self._last_rssi is not None and not direct else ""
        log.info("Connecting to Felicita '%s' (%s%s%s)...", label_name, addr, ", direct" if direct else "", rssi_note)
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
            char = client.services.get_characteristic(felicita.CHAR_UUID)
            if char is None:
                raise RuntimeError(f"Felicita characteristic {felicita.CHAR_UUID} not found on {addr}")
            self._write_with_response = "write-without-response" not in char.properties
            self._client = client
            await client.start_notify(felicita.CHAR_UUID, _on_notify)
            rec_note = f", recovered in {reconnected_after:.1f}s" if reconnected_after is not None else ""
            log.info(
                "Felicita connected%s & streaming weight (%s%s)",
                " via direct fallback" if direct else "",
                addr,
                rec_note,
            )
            while self._running and not disconnected.is_set() and not self.is_link_paused() and client.is_connected:
                await asyncio.sleep(0.5)
            if not disconnected.is_set():
                reason = "stopping" if not self._running else "released or link lost"
                log.info("Felicita stream ended (%s, reason=%s, rx=%d frames)", addr, reason, rx_frames)
        self._client = None


FELICITA_DRIVER = ScaleDriver(
    scale_type=FelicitaBleClient.SCALE_TYPE,
    display_name=FelicitaBleClient.DISPLAY_NAME,
    default_label=FelicitaBleClient.SCALE_LABEL,
    capabilities=FELICITA_CAPABILITIES,
    client_cls=FelicitaBleClient,
    matches_advertisement=felicita.is_felicita_advertisement,
)

__all__ = ["FELICITA_CAPABILITIES", "FELICITA_DRIVER", "FelicitaBleClient"]
