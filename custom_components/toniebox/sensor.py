"""Sensor platform — read-only state and info sensors."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, override

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .const import WEEKDAYS, is_tng_box
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .device_info import headphones_device_info
from .entity import (
    BoxEntity,
    ContentTonieEntity,
    CreativeTonieEntity,
    DiscEntity,
    HouseholdEntity,
    async_add_item_entities,
)
from .models import (
    Battery,
    CloudData,
    ContentTonie,
    CreativeTonie,
    Disc,
    Household,
    JsonObject,
    PurchasedTonie,
    Source,
    Toniebox,
)
from .parsing import box_with_tonie

# Coordinator-based and read-only: no limit needed.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class HouseholdSensorDescription(SensorEntityDescription):
    """A sensor of the household device."""

    # Last part of the unique id
    uid: str
    value_fn: Callable[[CloudData, Household], StateType]
    attributes_fn: Callable[[CloudData], dict[str, Any]] | None = None
    # The sensor is unavailable while this part could not be fetched.
    source: Source | None = None


@dataclass(frozen=True, kw_only=True)
class BoxSensorDescription(SensorEntityDescription):
    """A sensor of a Toniebox; the key is the last part of the unique id."""

    value_fn: Callable[[Toniebox], StateType | datetime]
    attributes_fn: Callable[[Toniebox], dict[str, Any]] | None = None


@dataclass(frozen=True, kw_only=True)
class IciSensorDescription(BoxSensorDescription):
    """A sensor fed by ICI that restores its last value until ICI delivers one."""

    value_fn: Callable[[Toniebox], StateType]
    # Names of the attributes to restore along with the value
    restore_attributes: tuple[str, ...] = ()
    on_headphones: bool = False


@dataclass(frozen=True, kw_only=True)
class CreativeTonieSensorDescription(SensorEntityDescription):
    """A sensor of a Creative Tonie; the key is the last part of the unique id."""

    value_fn: Callable[[CreativeTonie], StateType]
    attributes_fn: Callable[[CreativeTonie], dict[str, Any]] | None = None


@dataclass(frozen=True, kw_only=True)
class ContentTonieSensorDescription(SensorEntityDescription):
    """A sensor of a Content Tonie; the key is the last part of the unique id."""

    value_fn: Callable[[Household, ContentTonie], StateType]
    attributes_fn: Callable[[ContentTonie], dict[str, Any]] | None = None


@dataclass(frozen=True, kw_only=True)
class DiscSensorDescription(SensorEntityDescription):
    """A sensor of a disc; the key is the last part of the unique id."""

    value_fn: Callable[[Household, Disc], StateType]
    attributes_fn: Callable[[Disc], dict[str, Any]] | None = None


def _timestamp(value: datetime | str | None) -> datetime | None:
    """Return an API timestamp as an aware datetime."""
    parsed = dt_util.parse_datetime(value) if isinstance(value, str) else value
    if parsed is None or parsed.tzinfo is not None:
        return parsed
    return parsed.replace(tzinfo=dt_util.UTC)


def _count(items: list[Any] | None) -> int | None:
    """Return the number of items, None if they could not be fetched."""
    return None if items is None else len(items)


def _firmware(box: Toniebox) -> str | None:
    """Return the firmware version, which older boxes report in a sub-object."""
    firmware = box.get("firmware", {})
    return (
        box.get("firmware_version")
        or firmware.get("version")
        or firmware.get("toniesVersion")
    )


def _settings_applied(box: Toniebox) -> str | None:
    """Return whether the box has received the latest settings."""
    if (applied := box.get("settings_applied")) is None:
        return None
    return "yes" if applied else "no"


def _battery_percent(battery: Battery | None) -> int | None:
    """Return the charge of a battery reading."""
    return battery["percent"] if battery else None


def _battery_status(battery: Battery | None) -> str | None:
    """Return the status of a battery reading."""
    return battery["status"] if battery else None


def _battery_attributes(battery: Battery | None) -> dict[str, Any]:
    """Return the details of a battery reading, empty before the first one."""
    return {"raw": battery["raw"], "status": battery["status"]} if battery else {}


def _current_box_name(household: Household, tonie: PurchasedTonie) -> str | None:
    """Return the name of the box a Tonie stands on."""
    box_id = tonie["toniebox_id"] or box_with_tonie(household, tonie["id"])
    if box_id is None:
        return None
    return household["tonieboxes"].get(box_id, {}).get("name") or box_id


def _sales_attributes(tonie: PurchasedTonie) -> dict[str, Any]:
    """Return what identifies the content of a Tonie."""
    return {
        "language": tonie["language"],
        "locked": tonie["locked"],
        "name": tonie["name"],
    }


def _first_headphones(box: Toniebox) -> JsonObject:
    """Return the connected headphones, empty if there are none."""
    headphones = box.get("headphones")
    return headphones["connected"][0] if headphones and headphones["connected"] else {}


def _audio_output(box: Toniebox) -> str | None:
    """Return what plays the sound, None before ICI reported it."""
    if box.get("headphones") is None:
        return None
    if headphones := _first_headphones(box):
        output: str = headphones.get("type") or "bluetooth"
        return output
    return "speaker"


HOUSEHOLD_SENSORS: tuple[HouseholdSensorDescription, ...] = (
    HouseholdSensorDescription(
        key="account",
        uid="account",
        translation_key="account",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data, _: data["me"].get("email"),
    ),
    HouseholdSensorDescription(
        key="tonies",
        uid="tonies_count",
        translation_key="tonies",
        state_class=SensorStateClass.MEASUREMENT,
        source="creativetonies",
        value_fn=lambda _, household: len(household["creativetonies"]),
    ),
    HouseholdSensorDescription(
        key="content_tonies",
        uid="content_tonies_count",
        translation_key="content_tonies",
        state_class=SensorStateClass.MEASUREMENT,
        source="contenttonies",
        value_fn=lambda _, household: len(household["contenttonies"]),
    ),
    HouseholdSensorDescription(
        key="discs",
        uid="discs_count",
        translation_key="discs",
        state_class=SensorStateClass.MEASUREMENT,
        source="discs",
        value_fn=lambda _, household: len(household["discs"]),
    ),
    HouseholdSensorDescription(
        key="tonieboxes",
        uid="tonieboxes_count",
        translation_key="tonieboxes",
        state_class=SensorStateClass.MEASUREMENT,
        source="tonieboxes",
        value_fn=lambda _, household: len(household["tonieboxes"]),
    ),
    HouseholdSensorDescription(
        key="children",
        uid="children_count",
        translation_key="children",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda _, household: _count(household["children"]),
    ),
    HouseholdSensorDescription(
        key="members",
        uid="members_count",
        translation_key="members",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda _, household: _count(household["memberships"]),
    ),
    HouseholdSensorDescription(
        key="notifications",
        uid="notifications",
        translation_key="notifications",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data, _: _count(data["notifications"]),
        attributes_fn=lambda data: {"notifications": data["notifications"]},
    ),
    HouseholdSensorDescription(
        key="pending_invitations",
        uid="invitations",
        translation_key="pending_invitations",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data, _: _count(data["invitations"]),
        # The actions that answer an invitation need its id
        attributes_fn=lambda data: {"invitations": data["invitations"]},
    ),
)

BOX_SENSORS: tuple[BoxSensorDescription, ...] = (
    BoxSensorDescription(
        key="firmware",
        translation_key="firmware",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_firmware,
        attributes_fn=lambda box: {
            "firmware_details": box.get("firmware", {}),
            "settings_applied": box.get("settings_applied"),
        },
    ),
    BoxSensorDescription(
        key="last_seen",
        translation_key="last_seen",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda box: _timestamp(box.get("last_seen")),
    ),
    BoxSensorDescription(
        # connected / offline / unknown / unsupported
        key="online_state",
        translation_key="online_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda box: box.get("online_state"),
    ),
    BoxSensorDescription(
        # classic / rosered / tng, and undocumented ones like tb2g2
        key="generation",
        translation_key="generation",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda box: box.get("generation"),
        attributes_fn=lambda box: {
            "device_id": box.get("id"),
            "mac_address": box.get("mac_address"),
            "product": box.get("product"),
            "offline_mode": box.get("offline_mode"),
        },
    ),
    BoxSensorDescription(
        key="features",
        translation_key="features",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda box: ", ".join(box.get("features", [])) or "none",
        attributes_fn=lambda box: {"feature_list": box.get("features", [])},
    ),
    BoxSensorDescription(
        # When the box was last added to the household
        key="registered_at",
        translation_key="registered_at",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda box: _timestamp(box.get("registered_at")),
    ),
    BoxSensorDescription(
        key="settings_applied",
        translation_key="settings_applied",
        device_class=SensorDeviceClass.ENUM,
        options=["yes", "no"],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_settings_applied,
    ),
    BoxSensorDescription(
        # Name of the network the box creates during its Wi-Fi setup
        key="ssid",
        translation_key="setup_wifi",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda box: box.get("ssid"),
    ),
    BoxSensorDescription(
        key="timezone",
        translation_key="timezone",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda box: box.get("timezone"),
    ),
)

# Boxes with ICI (Toniebox 2) only
TNG_SENSORS: tuple[BoxSensorDescription, ...] = (
    BoxSensorDescription(
        key="bedtime_color",
        translation_key="bedtime_color",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda box: box.get("bedtime_lightring_color"),
    ),
    BoxSensorDescription(
        key="last_online",
        translation_key="last_online",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda box: box.get("last_online_at"),
    ),
)

ICI_SENSORS: tuple[IciSensorDescription, ...] = (
    IciSensorDescription(
        key="battery",
        translation_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda box: _battery_percent(box.get("battery")),
        attributes_fn=lambda box: _battery_attributes(box.get("battery")),
        restore_attributes=("raw", "status"),
    ),
    IciSensorDescription(
        key="battery_status",
        translation_key="battery_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda box: _battery_status(box.get("battery")),
    ),
    IciSensorDescription(
        key="last_battery",
        translation_key="last_battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda box: _battery_percent(box.get("last_battery")),
        attributes_fn=lambda box: _battery_attributes(box.get("last_battery")),
        restore_attributes=("raw", "status"),
    ),
    IciSensorDescription(
        key="last_battery_status",
        translation_key="last_battery_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda box: _battery_status(box.get("last_battery")),
    ),
    IciSensorDescription(
        key="audio_output",
        translation_key="audio_output",
        value_fn=_audio_output,
    ),
    IciSensorDescription(
        key="headphones_battery",
        translation_key="headphones_battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda box: _first_headphones(box).get("battery"),
        on_headphones=True,
    ),
    IciSensorDescription(
        key="headphones_color",
        translation_key="headphones_color",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda box: _first_headphones(box).get("color"),
        on_headphones=True,
    ),
)

CREATIVE_TONIE_SENSORS: tuple[CreativeTonieSensorDescription, ...] = (
    CreativeTonieSensorDescription(
        key="chapter_count",
        translation_key="chapter_count",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda tonie: tonie.get("chapter_count"),
        attributes_fn=lambda tonie: {
            "chapters": [
                {
                    "title": chapter["title"],
                    "seconds": chapter["seconds"],
                    "transcoding": chapter["transcoding"],
                }
                for chapter in tonie.get("chapters", [])
            ]
        },
    ),
    CreativeTonieSensorDescription(
        key="duration",
        translation_key="total_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda tonie: round(tonie.get("total_seconds", 0) / 60, 1),
    ),
    CreativeTonieSensorDescription(
        key="transcoding",
        translation_key="transcoding",
        device_class=SensorDeviceClass.ENUM,
        options=["active", "inactive"],
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda tonie: "active" if tonie.get("transcoding") else "inactive",
        attributes_fn=lambda tonie: {
            "seconds_remaining": tonie.get("seconds_remaining"),
            "seconds_present": tonie.get("seconds_present"),
            "chapters_remaining": tonie.get("chapters_remaining"),
            "chapters_present": tonie.get("chapters_present"),
            "last_update": tonie.get("last_update"),
            "transcoding_errors": tonie.get("transcoding_errors", []),
        },
    ),
    CreativeTonieSensorDescription(
        # A Creative Tonie holds 90 minutes at most
        key="free_minutes",
        translation_key="free_minutes",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=lambda tonie: (
            None
            if (seconds := tonie.get("seconds_remaining")) is None
            else round(seconds / 60, 1)
        ),
    ),
)

CONTENT_TONIE_SENSORS: tuple[ContentTonieSensorDescription, ...] = (
    ContentTonieSensorDescription(
        key="current_box",
        translation_key="current_box",
        value_fn=_current_box_name,
        attributes_fn=lambda tonie: {
            "toniebox_id": tonie["toniebox_id"],
            "image_url": tonie["image_url"],
            "sales_id": tonie["sales_id"],
        },
    ),
    ContentTonieSensorDescription(
        key="chapter_count",
        translation_key="chapter_count",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda _, tonie: tonie["chapter_count"],
        attributes_fn=lambda tonie: {
            "chapter_titles": [chapter["title"] for chapter in tonie["chapters"]]
        },
    ),
    ContentTonieSensorDescription(
        key="duration",
        translation_key="total_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda _, tonie: (
            round(tonie["total_seconds"] / 60, 1) if tonie["chapters"] else None
        ),
    ),
    ContentTonieSensorDescription(
        key="sales_id",
        translation_key="sales_id",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, tonie: tonie["sales_id"],
        attributes_fn=_sales_attributes,
    ),
)

DISC_SENSORS: tuple[DiscSensorDescription, ...] = (
    DiscSensorDescription(
        key="current_box",
        translation_key="current_box",
        value_fn=_current_box_name,
    ),
    DiscSensorDescription(
        key="sales_id",
        translation_key="sales_id",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, disc: disc["sales_id"],
        attributes_fn=_sales_attributes,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TonieboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data

    def household_entities(hh_id: str) -> list[Entity]:
        return [
            HouseholdSensor(coordinator, hh_id, description)
            for description in HOUSEHOLD_SENSORS
        ]

    def box_entities(hh_id: str, tb_id: str) -> list[Entity]:
        box = coordinator.data["households"][hh_id]["tonieboxes"][tb_id]
        descriptions = BOX_SENSORS + (TNG_SENSORS if is_tng_box(box) else ())
        entities: list[Entity] = [
            TonieboxCurrentTonieSensor(coordinator, hh_id, tb_id),
            TonieboxCurrentTonieIdSensor(coordinator, hh_id, tb_id),
            *(
                TonieboxSensor(coordinator, hh_id, tb_id, description)
                for description in descriptions
            ),
        ]
        if is_tng_box(box):
            entities.extend(
                TonieboxIciSensor(coordinator, hh_id, tb_id, description)
                for description in ICI_SENSORS
            )
        if "sleepTimerAlarm" in box["features"]:
            entities.append(TonieboxNextAlarmSensor(coordinator, hh_id, tb_id))
        return entities

    def creative_tonie_entities(hh_id: str, t_id: str) -> list[Entity]:
        return [
            CreativeTonieSensor(coordinator, hh_id, t_id, description)
            for description in CREATIVE_TONIE_SENSORS
        ]

    def content_tonie_entities(hh_id: str, ct_id: str) -> list[Entity]:
        return [
            ContentTonieSensor(coordinator, hh_id, ct_id, description)
            for description in CONTENT_TONIE_SENSORS
        ]

    def disc_entities(hh_id: str, disc_id: str) -> list[Entity]:
        return [
            DiscSensor(coordinator, hh_id, disc_id, description)
            for description in DISC_SENSORS
        ]

    async_add_item_entities(
        entry,
        async_add_entities,
        {
            "tonieboxes": box_entities,
            "creativetonies": creative_tonie_entities,
            "contenttonies": content_tonie_entities,
            "discs": disc_entities,
        },
        household_entities,
    )


# ── Household sensors ─────────────────────────────────────────────────────────


class HouseholdSensor(HouseholdEntity, SensorEntity):
    """A sensor of the household device."""

    # Each invitation holds the token that accepts it.
    _unrecorded_attributes = frozenset({"invitations"})

    entity_description: HouseholdSensorDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        description: HouseholdSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, hh_id)
        self.entity_description = description
        self._attr_unique_id = f"hh_{hh_id}_{description.uid}"

    @property
    @override
    def available(self) -> bool:
        """Return True while the counted items could be fetched."""
        source = self.entity_description.source
        available = super().available and (
            source is None
            or (household := self._household) is None
            or household["sources_ok"][source]
        )
        # A count is only missing if the request for it failed.
        return available and (
            self.entity_description.state_class is None or self.native_value is not None
        )

    @property
    @override
    def native_value(self) -> StateType:
        """Return the value."""
        if (household := self._household) is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data, household)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return the details."""
        attributes_fn = self.entity_description.attributes_fn
        return attributes_fn(self.coordinator.data) if attributes_fn else None


# ── Toniebox sensors ──────────────────────────────────────────────────────────


class TonieboxSensor(BoxEntity, SensorEntity):
    """A sensor of a Toniebox."""

    entity_description: BoxSensorDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        tb_id: str,
        description: BoxSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, hh_id, tb_id)
        self.entity_description = description
        self._attr_unique_id = f"tb_{tb_id}_{description.key}"

    @property
    @override
    def native_value(self) -> StateType | datetime:
        """Return the value."""
        return self.entity_description.value_fn(self._tb)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return the details."""
        attributes_fn = self.entity_description.attributes_fn
        return attributes_fn(self._tb) if attributes_fn else None


class TonieboxIciSensor(TonieboxSensor, RestoreSensor):
    """A sensor of a Toniebox 2 that keeps its last value over a restart.

    ICI only sends a value when it changes, which may be hours after a restart.
    """

    entity_description: IciSensorDescription
    _restored_value: StateType = None
    _restored_attributes: dict[str, Any] | None = None

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        tb_id: str,
        description: IciSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, hh_id, tb_id, description)
        if description.on_headphones:
            self._attr_device_info = headphones_device_info(coordinator, hh_id, tb_id)

    @override
    async def async_added_to_hass(self) -> None:
        """Restore the last value."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is None or last.state in (
            STATE_UNKNOWN,
            STATE_UNAVAILABLE,
        ):
            return
        self._restored_value = last.state
        if self.native_unit_of_measurement == PERCENTAGE:
            try:
                self._restored_value = round(float(last.state))
            except ValueError:
                self._restored_value = None
        self._restored_attributes = {
            key: last.attributes[key]
            for key in self.entity_description.restore_attributes
            if key in last.attributes
        }

    @property
    def _is_live(self) -> bool:
        """Return True once ICI delivered this value since the start."""
        key = self.entity_description.key
        if key.startswith("battery"):
            return self._tb.get("battery") is not None
        if key == "audio_output":
            return self._tb.get("headphones") is not None
        # The others show the last known value while there is none.
        return self.entity_description.value_fn(self._tb) is not None

    @property
    @override
    def native_value(self) -> StateType:
        """Return the live value, or the restored one until there is one."""
        if self._is_live:
            return self.entity_description.value_fn(self._tb)
        return self._restored_value

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return the details that belong to the value."""
        return super().extra_state_attributes or self._restored_attributes


def _parse_hhmm(value: object) -> tuple[int, int] | None:
    """'HH:MM' or 'HH:MM:SS' -> (hour, minute), None if unusable."""
    try:
        hour, minute = (int(part) for part in str(value).split(":")[:2])
    except ValueError:
        return None
    if 0 <= hour < 24 and 0 <= minute < 60:
        return hour, minute
    return None


def next_alarm(
    schedules: list[JsonObject], now: datetime
) -> tuple[datetime, JsonObject] | tuple[None, None]:
    """Return the next wake-up after `now` and its schedule.

    Only enabled schedules with an enabled alarm count.
    """
    candidates: list[tuple[datetime, JsonObject]] = []
    for schedule in schedules:
        if not (schedule.get("enabled") and schedule.get("alarmEnabled")):
            continue
        hhmm = _parse_hhmm(schedule.get("wakeupTime"))
        if hhmm is None:
            continue
        for offset in range(8):
            alarm = (now + timedelta(days=offset)).replace(
                hour=hhmm[0], minute=hhmm[1], second=0, microsecond=0
            )
            if alarm > now and WEEKDAYS[alarm.weekday()] in (
                schedule.get("days") or []
            ):
                candidates.append((alarm, schedule))
                break
    return min(candidates, key=lambda c: c[0], default=(None, None))


class TonieboxNextAlarmSensor(BoxEntity, SensorEntity):
    """Next wake-up of the bedtime schedules."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_translation_key = "next_alarm"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, tb_id: str
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, hh_id, tb_id)
        self._attr_unique_id = f"tb_{tb_id}_next_alarm"

    def _next_alarm(self) -> tuple[datetime, JsonObject] | tuple[None, None]:
        """Return the next wake-up and its schedule."""
        # The schedule times are local to the box. An unknown or missing zone
        # gives None, which stands for Home Assistant's own time zone.
        box_tz = self._tb.get("timezone")
        now = dt_util.now(dt_util.get_time_zone(box_tz) if box_tz else None)
        return next_alarm(self._tb.get("bedtime_schedules", []), now)

    @property
    @override
    def native_value(self) -> datetime | None:
        """Return the next wake-up."""
        return self._next_alarm()[0]

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any]:
        """Return the schedule behind the next wake-up and all others."""
        return {
            "schedule": self._next_alarm()[1],
            "schedules": self._tb.get("bedtime_schedules", []),
        }


class TonieboxCurrentTonieSensor(BoxEntity, SensorEntity):
    """The tonie currently placed on the box, enriched with playback-info data."""

    _attr_translation_key = "current_tonie"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, tb_id: str
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, hh_id, tb_id)
        self._attr_unique_id = f"tb_{tb_id}_current_tonie"

    @property
    def _playback(self) -> JsonObject:
        """Details the cloud knows about what is playing."""
        return self._tb.get("playback_info", {})

    @property
    def _picture(self) -> str | None:
        """Tonie thumbnail (tonieImageUrl) or content cover art (coverUrl)."""
        return (
            self._playback.get("tonieImageUrl")
            or self._playback.get("coverUrl")
            or self._placed_tonie.get("imageUrl")
        )

    @property
    @override
    def native_value(self) -> str | None:
        """Return the name of the Tonie."""
        # series = public Tonie character name (e.g. "Benjamin Blümchen"),
        # title = content title (e.g. "Benjamin Blümchen und der Weihnachtsmann").
        # Deliberately no ID fallback: the raw ID has a sensor of its own.
        return (
            self._playback.get("series")
            or self._placed_tonie.get("name")
            or self._playback.get("title")
        )

    @property
    @override
    def entity_picture(self) -> str | None:
        """Return the picture of the Tonie."""
        return self._picture

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any]:
        """Return the details."""
        tonie = self._placed_tonie
        playback = self._playback
        return {
            "tonie_id": tonie.get("id"),
            "tonie_type": playback.get("tonieType") or tonie.get("type"),
            "series": playback.get("series"),
            "content_title": playback.get("title"),
            "playback_status": playback.get("status"),
            "image_url": self._picture,
            "chapters": [
                {"title": chapter.get("title"), "seconds": chapter.get("seconds")}
                for chapter in playback.get("chapters") or []
            ],
        }


class TonieboxCurrentTonieIdSensor(TonieboxCurrentTonieSensor):
    """The ID of the Tonie currently placed on the box (raw, unresolved)."""

    _attr_translation_key = "current_tonie_id"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, tb_id: str
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, hh_id, tb_id)
        self._attr_unique_id = f"tb_{tb_id}_current_tonie_id"

    @property
    @override
    def native_value(self) -> str | None:
        """Return the ID."""
        return self._placed_tonie.get("id")

    @property
    @override
    def entity_picture(self) -> str | None:
        """The ID is text only; no cover art."""
        return None


# ── Creative Tonie sensors ────────────────────────────────────────────────────


class CreativeTonieSensor(CreativeTonieEntity, SensorEntity):
    """A sensor of a Creative Tonie."""

    entity_description: CreativeTonieSensorDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        t_id: str,
        description: CreativeTonieSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, hh_id, t_id)
        self.entity_description = description
        self._attr_unique_id = f"ct_{t_id}_{description.key}"

    @property
    @override
    def native_value(self) -> StateType:
        """Return the value."""
        return self.entity_description.value_fn(self._tonie)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return the details."""
        attributes_fn = self.entity_description.attributes_fn
        return attributes_fn(self._tonie) if attributes_fn else None


# ── Content Tonie and disc sensors ────────────────────────────────────────────


class ContentTonieSensor(ContentTonieEntity, SensorEntity):
    """A sensor of a Content Tonie."""

    entity_description: ContentTonieSensorDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        ct_id: str,
        description: ContentTonieSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, hh_id, ct_id)
        self.entity_description = description
        self._attr_unique_id = f"content_{ct_id}_{description.key}"

    @property
    @override
    def native_value(self) -> StateType:
        """Return the value."""
        if (household := self._household) is None or not self._tonie:
            return None
        return self.entity_description.value_fn(household, self._tonie)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return the details."""
        attributes_fn = self.entity_description.attributes_fn
        return attributes_fn(self._tonie) if attributes_fn and self._tonie else None


class DiscSensor(DiscEntity, SensorEntity):
    """A sensor of a Content Disc."""

    entity_description: DiscSensorDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        disc_id: str,
        description: DiscSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, hh_id, disc_id)
        self.entity_description = description
        self._attr_unique_id = f"disc_{disc_id}_{description.key}"

    @property
    @override
    def native_value(self) -> StateType:
        """Return the value."""
        if (household := self._household) is None or not self._tonie:
            return None
        return self.entity_description.value_fn(household, self._tonie)

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """Return the details."""
        attributes_fn = self.entity_description.attributes_fn
        return attributes_fn(self._tonie) if attributes_fn and self._tonie else None
