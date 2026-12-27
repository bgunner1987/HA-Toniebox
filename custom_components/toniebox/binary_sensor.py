"""Binary sensor platform for Toniebox integration."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import TONIEBOX_ONLINE_TIMEOUT_MINUTES, is_tng_box
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .device_info import headphones_device_info
from .entity import BoxEntity, ContentTonieEntity, DiscEntity, async_add_item_entities
from .models import ContentTonie, Disc, Household, Toniebox
from .parsing import box_with_tonie, led_is_on

# Coordinator-based and read-only: no limit needed.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class BoxBinarySensorDescription(BinarySensorEntityDescription):
    """A binary sensor of a Toniebox; the key is the last part of the unique id."""

    value_fn: Callable[[Toniebox], bool | None]
    attributes_fn: Callable[[Toniebox], dict[str, Any]] | None = None
    on_headphones: bool = False


@dataclass(frozen=True, kw_only=True)
class ContentTonieBinarySensorDescription(BinarySensorEntityDescription):
    """A binary sensor of a Content Tonie.

    The key is the last part of the unique id.
    """

    value_fn: Callable[[Household, ContentTonie], bool]


@dataclass(frozen=True, kw_only=True)
class DiscBinarySensorDescription(BinarySensorEntityDescription):
    """A binary sensor of a disc; the key is the last part of the unique id."""

    value_fn: Callable[[Household, Disc], bool]


def _is_online(box: Toniebox) -> bool:
    """Return True if the box is connected to the cloud."""
    # ICI provides reliable real-time state for TNG boxes
    online_state = box.get("online_state")
    if online_state in ("connected", "offline"):
        return online_state == "connected"

    # Fallback for classic boxes or when ICI is unavailable
    last_seen = box.get("last_seen")
    if isinstance(last_seen, str):
        last_seen = dt_util.parse_datetime(last_seen)
    if last_seen is None:
        return False
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=UTC)
    return last_seen > dt_util.utcnow() - timedelta(
        minutes=TONIEBOX_ONLINE_TIMEOUT_MINUTES
    )


def _is_charging(box: Toniebox) -> bool | None:
    """Return True if the box is charging, None before ICI reported it."""
    battery = box.get("battery")
    return battery["status"] == "charging" if battery else None


def _sleep_timer_attributes(box: Toniebox) -> dict[str, Any]:
    """Return the details of the sleep timer."""
    timer = box.get("sleep_timer", {})
    until = timer.get("until")
    return {
        "sleep_until": (
            datetime.fromtimestamp(until, tz=UTC).isoformat()
            if timer.get("state") == "on" and isinstance(until, (int, float))
            else None
        ),
        "duration_seconds": timer.get("duration"),
        "alarm": timer.get("alarm"),
    }


def _headphones_attributes(box: Toniebox) -> dict[str, Any]:
    """Return the kind of headphones that are connected."""
    headphones = box.get("headphones")
    if not headphones or not headphones["connected"]:
        return {}
    return {"type": headphones["connected"][0].get("type")}


BOX_BINARY_SENSORS: tuple[BoxBinarySensorDescription, ...] = (
    BoxBinarySensorDescription(
        key="online",
        translation_key="online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_is_online,
    ),
    BoxBinarySensorDescription(
        key="led_binary",
        translation_key="led_active",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=led_is_on,
    ),
)

# Boxes with ICI (Toniebox 2) only
TNG_BINARY_SENSORS: tuple[BoxBinarySensorDescription, ...] = (
    BoxBinarySensorDescription(
        key="charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_is_charging,
    ),
    BoxBinarySensorDescription(
        key="headphones_connected",
        translation_key="headphones_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=lambda box: bool(
            (headphones := box.get("headphones")) and headphones["connected"]
        ),
        attributes_fn=_headphones_attributes,
        on_headphones=True,
    ),
    BoxBinarySensorDescription(
        key="sleeptimer_active",
        translation_key="sleeptimer_active",
        value_fn=lambda box: box.get("sleep_timer", {}).get("state") == "on",
        attributes_fn=_sleep_timer_attributes,
    ),
)

CONTENT_TONIE_BINARY_SENSORS: tuple[ContentTonieBinarySensorDescription, ...] = (
    ContentTonieBinarySensorDescription(
        # Whether the Tonie stands on a box of this household
        key="active",
        translation_key="currently_active",
        value_fn=lambda household, tonie: (
            box_with_tonie(household, tonie["id"]) is not None
        ),
    ),
    ContentTonieBinarySensorDescription(
        key="locked_bs",
        translation_key="locked_household",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, tonie: tonie["locked"],
    ),
    ContentTonieBinarySensorDescription(
        key="transcoding",
        translation_key="transcoding_active",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, tonie: tonie["transcoding"],
    ),
)

DISC_BINARY_SENSORS: tuple[DiscBinarySensorDescription, ...] = (
    DiscBinarySensorDescription(
        key="active",
        translation_key="currently_active",
        value_fn=lambda household, disc: (
            box_with_tonie(household, disc["id"]) is not None
        ),
    ),
    DiscBinarySensorDescription(
        key="locked_bs",
        translation_key="locked_household",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, disc: disc["locked"],
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TonieboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    coordinator = entry.runtime_data

    def box_entities(hh_id: str, tb_id: str) -> list[Entity]:
        box = coordinator.data["households"][hh_id]["tonieboxes"][tb_id]
        return [
            TonieboxBinarySensor(coordinator, hh_id, tb_id, description)
            for description in (
                *BOX_BINARY_SENSORS,
                *(TNG_BINARY_SENSORS if is_tng_box(box) else ()),
            )
        ]

    def content_tonie_entities(hh_id: str, ct_id: str) -> list[Entity]:
        return [
            ContentTonieBinarySensor(coordinator, hh_id, ct_id, description)
            for description in CONTENT_TONIE_BINARY_SENSORS
        ]

    def disc_entities(hh_id: str, disc_id: str) -> list[Entity]:
        return [
            DiscBinarySensor(coordinator, hh_id, disc_id, description)
            for description in DISC_BINARY_SENSORS
        ]

    async_add_item_entities(
        entry,
        async_add_entities,
        {
            "tonieboxes": box_entities,
            "contenttonies": content_tonie_entities,
            "discs": disc_entities,
        },
    )


class TonieboxBinarySensor(BoxEntity, BinarySensorEntity):
    """A binary sensor of a Toniebox."""

    entity_description: BoxBinarySensorDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        tb_id: str,
        description: BoxBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, hh_id, tb_id)
        self.entity_description = description
        self._attr_unique_id = f"tb_{tb_id}_{description.key}"
        if description.on_headphones:
            self._attr_device_info = headphones_device_info(coordinator, hh_id, tb_id)

    @property
    @override
    def is_on(self) -> bool | None:
        """Return the state."""
        return self.entity_description.value_fn(self._tb)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return the details."""
        attributes_fn = self.entity_description.attributes_fn
        return attributes_fn(self._tb) if attributes_fn else None


class ContentTonieBinarySensor(ContentTonieEntity, BinarySensorEntity):
    """A binary sensor of a Content Tonie."""

    entity_description: ContentTonieBinarySensorDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        ct_id: str,
        description: ContentTonieBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, hh_id, ct_id)
        self.entity_description = description
        self._attr_unique_id = f"content_{ct_id}_{description.key}"

    @property
    @override
    def is_on(self) -> bool | None:
        """Return the state."""
        if (household := self._household) is None or not self._tonie:
            return None
        return self.entity_description.value_fn(household, self._tonie)


class DiscBinarySensor(DiscEntity, BinarySensorEntity):
    """A binary sensor of a Content Disc."""

    entity_description: DiscBinarySensorDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        disc_id: str,
        description: DiscBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, hh_id, disc_id)
        self.entity_description = description
        self._attr_unique_id = f"disc_{disc_id}_{description.key}"

    @property
    @override
    def is_on(self) -> bool | None:
        """Return the state."""
        if (household := self._household) is None or not self._tonie:
            return None
        return self.entity_description.value_fn(household, self._tonie)
