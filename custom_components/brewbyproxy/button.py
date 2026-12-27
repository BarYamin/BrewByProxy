"""Button entities for BrewByProxy scale actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import BrewByProxyConfigEntry
from .const import (
    SCALE_SHUTDOWN_PATH,
    SCALE_TARE_PATH,
    SCALE_TARE_START_PATH,
)
from .coordinator import BrewByProxyCoordinator


@dataclass(frozen=True, kw_only=True)
class BrewByProxyButtonDescription(ButtonEntityDescription):
    """Describes a BrewByProxy button entity."""

    endpoint_path: str
    capability: str | None = None


BUTTON_DESCRIPTIONS: tuple[BrewByProxyButtonDescription, ...] = (
    BrewByProxyButtonDescription(
        key="bookoo_tare",
        translation_key="bookoo_tare",
        name="Tare scale",
        icon="mdi:scale-balance",
        endpoint_path=SCALE_TARE_PATH,
        capability="tare",
    ),
    BrewByProxyButtonDescription(
        key="bookoo_tare_start",
        translation_key="bookoo_tare_start",
        name="Tare & start timer",
        icon="mdi:timer-play-outline",
        endpoint_path=SCALE_TARE_START_PATH,
        capability="timer",
    ),
    BrewByProxyButtonDescription(
        key="bookoo_shutdown",
        translation_key="bookoo_shutdown",
        name="Power off scale",
        icon="mdi:power",
        endpoint_path=SCALE_SHUTDOWN_PATH,
        capability="power_off",
    ),
)


def _scale(data: dict[str, Any] | None) -> dict[str, Any]:
    d = data or {}
    val = d.get("scale") or d.get("bookoo")
    return val if isinstance(val, dict) else {}


def _has_cap(scale: dict[str, Any], cap: str | None) -> bool:
    if not cap:
        return True
    caps = scale.get("capabilities")
    return True if not isinstance(caps, dict) else bool(caps.get(cap, True))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BrewByProxyConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BrewByProxy button entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        BrewByProxyButton(coordinator, entry, desc) for desc in BUTTON_DESCRIPTIONS
    )


class BrewByProxyButton(CoordinatorEntity[BrewByProxyCoordinator], ButtonEntity):
    """Action button forwarded to the BrewByProxy REST API."""

    entity_description: BrewByProxyButtonDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: BrewByProxyCoordinator,
        entry: BrewByProxyConfigEntry,
        description: BrewByProxyButtonDescription,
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
        scale = _scale(self.coordinator.data)
        return (
            super().available
            and bool(scale.get("connected"))
            and _has_cap(scale, self.entity_description.capability)
        )

    async def async_press(self) -> None:
        await self.coordinator.async_post(self.entity_description.endpoint_path)
