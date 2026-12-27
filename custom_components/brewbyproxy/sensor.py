"""Read-only real-time sensors for the BrewByProxy integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, PERCENTAGE, UnitOfMass, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import BrewByProxyConfigEntry
from .coordinator import BrewByProxyCoordinator


@dataclass(frozen=True, kw_only=True)
class BrewByProxySensorDescription(SensorEntityDescription):
    """Describes a BrewByProxy sensor entity."""

    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    # ScaleCapabilities flag the entity needs; unavailable when the active scale lacks it.
    capability: str | None = None


def _scale(data: dict[str, Any]) -> dict[str, Any]:
    val = data.get("scale") or data.get("bookoo")
    return val if isinstance(val, dict) else {}


def _mini(data: dict[str, Any]) -> dict[str, Any]:
    val = data.get("mini")
    return val if isinstance(val, dict) else {}


def _last_shot(data: dict[str, Any]) -> dict[str, Any]:
    val = data.get("last_shot")
    return val if isinstance(val, dict) else {}


def _last_shot_float(data: dict[str, Any], field: str, digits: int = 1) -> float | None:
    raw = _last_shot(data).get(field)
    if raw is None:
        return None
    try:
        return round(float(raw), digits)
    except (TypeError, ValueError):
        return None


def _last_shot_yield_attrs(data: dict[str, Any]) -> dict[str, Any] | None:
    shot = _last_shot(data)
    if not shot:
        return None
    return {
        "started_at": shot.get("started_at"),
        "valve_cut_g": shot.get("valve_cut_g"),
        "drip_tail_g": shot.get("drip_tail_g"),
        "first_drop_s": shot.get("first_drop_s"),
        "extraction_time_s": shot.get("extraction_time_s"),
        "valve_time_s": shot.get("valve_time_s"),
        "avg_flow_gps": shot.get("avg_flow_gps"),
        "peak_flow_gps": shot.get("peak_flow_gps"),
        "initial_surge_gps": shot.get("initial_surge_gps"),
        "dial_in_tag": shot.get("dial_in_tag"),
        "dial_in_label": shot.get("dial_in_label"),
        "dial_in_hint": shot.get("dial_in_hint"),
        "channeling_detected": shot.get("channeling_detected"),
        "brew_mode": shot.get("brew_mode"),
        "target_dose_g": shot.get("target_dose_g"),
        "yield_error_g": shot.get("yield_error_g"),
        "flow_source": shot.get("flow_source"),
        "curve": shot.get("curve") or [],
    }


def _bbt_readiness_value(data: dict[str, Any]) -> str | None:
    bbt = _mini(data).get("brew_by_time")
    if not isinstance(bbt, dict):
        return None
    refs = int(bbt.get("reference_shots") or 0)
    req = int(bbt.get("min_reference_shots") or 3)
    if bbt.get("ready"):
        return f"Ready ({refs} BBW shots)"
    return f"Learning ({refs}/{req} BBW shots)"


def _bbt_readiness_attrs(data: dict[str, Any]) -> dict[str, Any] | None:
    bbt = _mini(data).get("brew_by_time")
    if not isinstance(bbt, dict):
        return None
    return {
        "experimental": True,
        "ready": bool(bbt.get("ready")),
        "reference_shots": bbt.get("reference_shots", 0),
        "min_reference_shots": bbt.get("min_reference_shots", 3),
        "learned_lead_time_s": bbt.get("learned_lead_time_s"),
        "learned_cut_flow_gps": bbt.get("learned_cut_flow_gps"),
        "learned_drip_tail_g": bbt.get("learned_drip_tail_g"),
        "target_dose_g": _mini(data).get("target_dose_g"),
        "status_text": bbt.get("status_text"),
        "disclaimer": bbt.get("disclaimer"),
    }


def _last_shot_time_attrs(data: dict[str, Any]) -> dict[str, Any] | None:
    shot = _last_shot(data)
    if not shot:
        return None
    return {
        "started_at": shot.get("started_at"),
        "first_drop_s": shot.get("first_drop_s"),
        "valve_time_s": shot.get("valve_time_s"),
    }


def _last_shot_diag_attrs(data: dict[str, Any]) -> dict[str, Any] | None:
    shot = _last_shot(data)
    if not shot:
        return None
    return {
        "started_at": shot.get("started_at"),
        "tag": shot.get("dial_in_tag"),
        "hint": shot.get("dial_in_hint"),
        "channeling_detected": shot.get("channeling_detected"),
        "avg_flow_gps": shot.get("avg_flow_gps"),
        "peak_flow_gps": shot.get("peak_flow_gps"),
        "initial_surge_gps": shot.get("initial_surge_gps"),
        "final_weight_g": shot.get("final_weight_g"),
        "extraction_time_s": shot.get("extraction_time_s"),
        "first_drop_s": shot.get("first_drop_s"),
    }


def _battery_value(data: dict[str, Any]) -> int | None:
    scale = _scale(data)
    if not scale.get("connected"):
        return None
    raw = scale.get("battery")
    return int(raw) if raw is not None else None


def _scale_mode_value(data: dict[str, Any]) -> str | None:
    scale = _scale(data)
    if not scale.get("connected"):
        return None
    label = scale.get("current_mode_label")
    if label:
        return str(label)
    raw = scale.get("current_mode")
    return f"Mode {raw}" if raw is not None else None


def _scale_mode_attrs(data: dict[str, Any]) -> dict[str, Any]:
    scale = _scale(data)
    return {
        "current_mode": scale.get("current_mode"),
        "enabled_modes_mask": scale.get("enabled_modes_mask"),
        "bbw_compatible_mode": scale.get("bbw_compatible_mode"),
        "flow_submode": scale.get("flow_submode"),
        "ratio_submode": scale.get("ratio_submode"),
        "model": scale.get("model"),
    }


def _scale_firmware_value(data: dict[str, Any]) -> str | None:
    scale = _scale(data)
    ver = scale.get("firmware_version")
    if ver:
        return str(ver)
    fw = scale.get("firmware_update")
    if isinstance(fw, dict) and fw.get("installed_version"):
        return str(fw["installed_version"])
    return None


def _scale_firmware_attrs(data: dict[str, Any]) -> dict[str, Any]:
    scale = _scale(data)
    fw = scale.get("firmware_update")
    fw_dict = fw if isinstance(fw, dict) else {}
    return {
        "model": scale.get("model") or fw_dict.get("model"),
        "serial_number": scale.get("serial_number"),
        "firmware_raw": scale.get("firmware_raw") or fw_dict.get("installed_raw"),
        "firmware_capability": scale.get("firmware_capability"),
        "cmd_rx_source": scale.get("cmd_rx_source"),
        "ultra": scale.get("ultra"),
        "latest_version": fw_dict.get("latest_version"),
        "update_available": fw_dict.get("update_available"),
        "last_checked_ago_s": fw_dict.get("last_checked_ago_s"),
        "update_source": fw_dict.get("source"),
    }


def _version_attrs(data: dict[str, Any]) -> dict[str, Any]:
    scale = _scale(data)
    mini = _mini(data)
    return {
        "uptime_s": data.get("uptime_s"),
        "static_mac": mini.get("static_mac"),
        "stream_hz": mini.get("stream_hz"),
        "bound_mac": scale.get("bound_mac"),
        "bound_name": scale.get("bound_name"),
    }


SENSOR_DESCRIPTIONS: tuple[BrewByProxySensorDescription, ...] = (
    BrewByProxySensorDescription(
        key="weight",
        translation_key="weight",
        name="Weight",
        icon="mdi:scale",
        device_class=SensorDeviceClass.WEIGHT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfMass.GRAMS,
        suggested_display_precision=2,
        value_fn=lambda d: round(float(_scale(d).get("grams", 0.0)), 2),
    ),
    BrewByProxySensorDescription(
        key="flow_rate",
        translation_key="flow_rate",
        name="Flow rate",
        icon="mdi:waves-arrow-right",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="g/s",
        suggested_display_precision=2,
        value_fn=lambda d: round(float(_scale(d).get("flow_gps", 0.0)), 2),
    ),
    BrewByProxySensorDescription(
        key="shot_timer",
        translation_key="shot_timer",
        name="Shot timer",
        icon="mdi:timer-outline",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=1,
        value_fn=lambda d: round(float(_mini(d).get("timer_s", 0.0)), 1),
    ),
    BrewByProxySensorDescription(
        key="bookoo_battery",
        translation_key="bookoo_battery",
        name="Scale battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=_battery_value,
    ),
    BrewByProxySensorDescription(
        key="bridge_version",
        translation_key="bridge_version",
        name="Bridge version",
        icon="mdi:tag-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.get("version"),
        attrs_fn=_version_attrs,
    ),
    BrewByProxySensorDescription(
        key="advertise_name",
        translation_key="advertise_name",
        name="Advertise name",
        icon="mdi:bluetooth",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _mini(d).get("advertise_name"),
    ),
    BrewByProxySensorDescription(
        key="last_shot_yield",
        translation_key="last_shot_yield",
        name="Last shot yield",
        icon="mdi:cup-water",
        device_class=SensorDeviceClass.WEIGHT,
        native_unit_of_measurement=UnitOfMass.GRAMS,
        suggested_display_precision=1,
        value_fn=lambda d: _last_shot_float(d, "final_weight_g", 1),
        attrs_fn=_last_shot_yield_attrs,
    ),
    BrewByProxySensorDescription(
        key="last_shot_time",
        translation_key="last_shot_time",
        name="Last shot time",
        icon="mdi:timer-check-outline",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=1,
        value_fn=lambda d: _last_shot_float(d, "extraction_time_s", 1),
        attrs_fn=_last_shot_time_attrs,
    ),
    BrewByProxySensorDescription(
        key="last_shot_diagnosis",
        translation_key="last_shot_diagnosis",
        name="Last shot diagnosis",
        icon="mdi:coffee-outline",
        value_fn=lambda d: _last_shot(d).get("dial_in_label"),
        attrs_fn=_last_shot_diag_attrs,
    ),
    BrewByProxySensorDescription(
        key="bbt_readiness",
        translation_key="bbt_readiness",
        name="Brew-by-Time readiness (Experimental)",
        icon="mdi:flask-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_bbt_readiness_value,
        attrs_fn=_bbt_readiness_attrs,
    ),
    BrewByProxySensorDescription(
        key="scale_mode",
        translation_key="scale_mode",
        name="Scale mode",
        icon="mdi:tune-variant",
        capability="modes",
        value_fn=_scale_mode_value,
        attrs_fn=_scale_mode_attrs,
    ),
    BrewByProxySensorDescription(
        key="scale_firmware",
        translation_key="scale_firmware",
        name="Scale firmware",
        icon="mdi:chip",
        capability="firmware_check",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_scale_firmware_value,
        attrs_fn=_scale_firmware_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BrewByProxyConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BrewByProxy read-only sensor entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        BrewByProxySensor(coordinator, entry, desc) for desc in SENSOR_DESCRIPTIONS
    )


class BrewByProxySensor(CoordinatorEntity[BrewByProxyCoordinator], SensorEntity):
    """Read-only sensor backed by the BrewByProxy SSE stream."""

    entity_description: BrewByProxySensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: BrewByProxyCoordinator,
        entry: BrewByProxyConfigEntry,
        description: BrewByProxySensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        uid_prefix = coordinator.static_mac or entry.entry_id
        self._attr_unique_id = f"{uid_prefix}_{description.key}"

    @property
    def device_info(self):
        return self.coordinator.device_info

    @property
    def available(self) -> bool:
        cap = self.entity_description.capability
        if cap is None or not super().available:
            return super().available
        caps = _scale(self.coordinator.data or {}).get("capabilities")
        return True if not isinstance(caps, dict) else bool(caps.get(cap, True))

    @property
    def native_value(self) -> Any:
        if not self.coordinator.data:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self.coordinator.data or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
