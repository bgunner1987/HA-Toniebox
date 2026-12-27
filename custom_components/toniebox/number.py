"""Number platform — all writable integer settings of a Toniebox."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import is_tng_box
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .entity import BoxEntity, OptimisticEntity, async_add_item_entities
from .models import Toniebox

# Send one action at a time to the Tonie Cloud / ICI broker.
PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class BoxNumberDescription(NumberEntityDescription):
    """A number of a Toniebox; the key is the last part of the unique id."""

    # Name of the setting in the PATCH request
    api_key: str
    value_fn: Callable[[Toniebox], int | None]


# Ring and bedtime settings: boxes with the "tngSettings" feature only
TNG_NUMBERS: tuple[BoxNumberDescription, ...] = (
    BoxNumberDescription(
        key="lightring_brightness",
        translation_key="lightring_brightness",
        entity_category=EntityCategory.CONFIG,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        api_key="lightringBrightness",
        value_fn=lambda box: box.get("lightring_brightness"),
    ),
    BoxNumberDescription(
        key="bedtime_lightring_brightness",
        translation_key="bedtime_lightring_brightness",
        entity_category=EntityCategory.CONFIG,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        api_key="bedtimeLightringBrightness",
        value_fn=lambda box: box.get("bedtime_lightring_brightness"),
    ),
    BoxNumberDescription(
        key="bedtime_max_volume",
        translation_key="bedtime_max_volume",
        entity_category=EntityCategory.CONFIG,
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        api_key="bedtimeMaxVolume",
        value_fn=lambda box: box.get("bedtime_max_volume"),
    ),
    BoxNumberDescription(
        key="bedtime_max_headphone_volume",
        translation_key="bedtime_max_headphone_volume",
        entity_category=EntityCategory.CONFIG,
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        api_key="bedtimeMaxHeadphoneVolume",
        value_fn=lambda box: box.get("bedtime_max_headphone_volume"),
    ),
)

# All boxes; the API only accepts 25 / 50 / 75 / 100
BOX_NUMBERS: tuple[BoxNumberDescription, ...] = (
    BoxNumberDescription(
        key="max_volume",
        translation_key="max_volume",
        entity_category=EntityCategory.CONFIG,
        native_min_value=25,
        native_max_value=100,
        native_step=25,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        api_key="maxVolume",
        value_fn=lambda box: box.get("max_volume"),
    ),
    BoxNumberDescription(
        key="max_headphone_volume",
        translation_key="max_headphone_volume",
        entity_category=EntityCategory.CONFIG,
        native_min_value=25,
        native_max_value=100,
        native_step=25,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        api_key="maxHeadphoneVolume",
        value_fn=lambda box: box.get("max_headphone_volume"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TonieboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numbers."""
    coordinator = entry.runtime_data

    def box_entities(hh_id: str, tb_id: str) -> list[Entity]:
        box = coordinator.data["households"][hh_id]["tonieboxes"][tb_id]
        return [
            TonieboxNumber(coordinator, hh_id, tb_id, description)
            for description in (
                *(TNG_NUMBERS if is_tng_box(box) else ()),
                *BOX_NUMBERS,
            )
        ]

    async_add_item_entities(entry, async_add_entities, {"tonieboxes": box_entities})


class TonieboxNumber(BoxEntity, OptimisticEntity[float], NumberEntity):
    """A writable numeric setting of a Toniebox."""

    entity_description: BoxNumberDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        tb_id: str,
        description: BoxNumberDescription,
    ) -> None:
        """Initialize the number."""
        super().__init__(coordinator, hh_id, tb_id)
        self.entity_description = description
        self._attr_unique_id = f"tb_{tb_id}_{description.key}"

    @property
    @override
    def native_value(self) -> float | None:
        """Return the setting."""
        if self._optimistic is not None:
            return self._optimistic
        value = self.entity_description.value_fn(self._tb)
        return None if value is None else float(value)

    @property
    @override
    def available(self) -> bool:
        """Return True if the box has this setting."""
        return super().available and self.native_value is not None

    @override
    async def async_set_native_value(self, value: float) -> None:
        """Change the setting."""
        await self._async_apply(
            value,
            self.coordinator.client.patch_toniebox(
                self._hh_id,
                self._item_id,
                {self.entity_description.api_key: int(value)},
            ),
        )
