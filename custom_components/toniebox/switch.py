"""Switch platform — Toniebox settings switches + Tonie property switches."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, is_tng_box
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .device_info import device_exists
from .entity import (
    BoxEntity,
    ContentTonieEntity,
    CreativeTonieEntity,
    DiscEntity,
    OptimisticEntity,
    async_add_item_entities,
)
from .models import CreativeTonie, JsonObject, Toniebox

# Send one action at a time to the Tonie Cloud / ICI broker.
PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class BoxSwitchDescription(SwitchEntityDescription):
    """A switch of a Toniebox; the key is the last part of the unique id."""

    # Name of the setting in the PATCH request
    api_key: str
    value_fn: Callable[[Toniebox], bool | None]


@dataclass(frozen=True, kw_only=True)
class CreativeTonieSwitchDescription(SwitchEntityDescription):
    """A switch of a Creative Tonie; the key is its name in the PATCH request."""

    value_fn: Callable[[CreativeTonie], bool | None]


BOX_SWITCHES: tuple[BoxSwitchDescription, ...] = (
    BoxSwitchDescription(
        # Whether tapping the box skips chapters
        key="skipping",
        translation_key="skipping",
        entity_category=EntityCategory.CONFIG,
        api_key="skippingEnabled",
        value_fn=lambda box: box.get("skipping_enabled"),
    ),
    BoxSwitchDescription(
        # Whether tilting the box fast-forwards / rewinds
        key="scrubbing",
        translation_key="scrubbing",
        entity_category=EntityCategory.CONFIG,
        api_key="scrubbingEnabled",
        value_fn=lambda box: box.get("scrubbing_enabled"),
    ),
)

# Tilting & tapping enabled: older boxes without tngSettings only
ACCELEROMETER_SWITCH = BoxSwitchDescription(
    key="accelerometer",
    translation_key="accelerometer",
    entity_category=EntityCategory.CONFIG,
    api_key="accelerometerEnabled",
    value_fn=lambda box: box.get("accelerometer_enabled"),
)

CREATIVE_TONIE_SWITCHES: tuple[CreativeTonieSwitchDescription, ...] = (
    CreativeTonieSwitchDescription(
        key="private",
        translation_key="private",
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda tonie: tonie.get("private"),
    ),
    CreativeTonieSwitchDescription(
        key="live",
        translation_key="live",
        entity_category=EntityCategory.CONFIG,
        value_fn=lambda tonie: tonie.get("live"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TonieboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    coordinator = entry.runtime_data

    def box_entities(hh_id: str, tb_id: str) -> list[Entity]:
        box = coordinator.data["households"][hh_id]["tonieboxes"][tb_id]
        entities: list[Entity] = [
            TonieboxSwitch(coordinator, hh_id, tb_id, description)
            for description in BOX_SWITCHES
        ]
        entities.append(TonieboxOfflineModeSwitch(coordinator, hh_id, tb_id))
        if not is_tng_box(box):
            entities.append(
                TonieboxSwitch(coordinator, hh_id, tb_id, ACCELEROMETER_SWITCH)
            )
        return entities

    def creative_tonie_entities(hh_id: str, t_id: str) -> list[Entity]:
        return [
            *(
                CreativeTonieSwitch(coordinator, hh_id, t_id, description)
                for description in CREATIVE_TONIE_SWITCHES
            ),
            TonieShuffleOnSwapSwitch(coordinator, hh_id, t_id),
        ]

    async_add_item_entities(
        entry,
        async_add_entities,
        {
            "tonieboxes": box_entities,
            "creativetonies": creative_tonie_entities,
            "contenttonies": lambda hh_id, ct_id: [
                ContentTonieLockSwitch(coordinator, hh_id, ct_id)
            ],
            "discs": lambda hh_id, disc_id: [
                DiscLockSwitch(coordinator, hh_id, disc_id)
            ],
        },
    )
    _add_schedule_switches(entry, async_add_entities)


def _add_schedule_switches(
    entry: TonieboxConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add a switch per bedtime schedule, now and for every later one."""
    coordinator = entry.runtime_data
    known: set[tuple[str, str]] = set()  # (tb_id, schedule_id)

    @callback
    def _async_add_new() -> None:
        # A box that was removed and comes back needs its switches again.
        known.difference_update(
            [key for key in known if not device_exists(coordinator, f"tb_{key[0]}")]
        )
        entities: list[Entity] = []
        for hh_id, household in coordinator.data["households"].items():
            for tb_id, box in household["tonieboxes"].items():
                for schedule in box["bedtime_schedules"]:
                    key = (tb_id, schedule.get("id", ""))
                    if key[1] and key not in known:
                        known.add(key)
                        entities.append(
                            BedtimeScheduleSwitch(coordinator, hh_id, tb_id, schedule)
                        )
        if entities:
            async_add_entities(entities)

    _async_add_new()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new))


# ── Toniebox switches ─────────────────────────────────────────────────────────


class TonieboxSwitch(BoxEntity, OptimisticEntity[bool], SwitchEntity):
    """An on/off setting of a Toniebox."""

    entity_description: BoxSwitchDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        tb_id: str,
        description: BoxSwitchDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, hh_id, tb_id)
        self.entity_description = description
        self._attr_unique_id = f"tb_{tb_id}_{description.key}"

    @property
    @override
    def is_on(self) -> bool:
        """Return the setting; the API default is enabled."""
        if self._optimistic is not None:
            return self._optimistic
        return self.entity_description.value_fn(self._tb) is not False

    async def _async_set(self, enabled: bool) -> None:
        await self._async_apply(
            enabled,
            self.coordinator.client.patch_toniebox(
                self._hh_id, self._item_id, {self.entity_description.api_key: enabled}
            ),
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the setting."""
        await self._async_set(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the setting."""
        await self._async_set(False)


class TonieboxOfflineModeSwitch(BoxEntity, SwitchEntity):
    """Whether the box is running in offline mode (no cloud contact).

    offlineMode is read-only in the API, so the switch only displays it.
    """

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "offline_mode"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, tb_id: str
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, hh_id, tb_id)
        self._attr_unique_id = f"tb_{tb_id}_offline_mode"

    @property
    @override
    def is_on(self) -> bool:
        """Return True while the box is in offline mode."""
        return self._tb.get("offline_mode", False)

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Explain that the mode can only be changed on the box."""
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="offline_mode_read_only"
        )

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Explain that the mode can only be changed on the box."""
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="offline_mode_read_only"
        )


class BedtimeScheduleSwitch(BoxEntity, OptimisticEntity[bool], SwitchEntity):
    """Enables or disables a bedtime schedule."""

    _attr_translation_key = "bedtime_schedule"

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        tb_id: str,
        schedule: JsonObject,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, hh_id, tb_id)
        self._schedule_id: str = schedule["id"]
        self._initial_name: str = schedule.get("name") or schedule["id"]
        self._attr_unique_id = f"tb_{tb_id}_bedtime_schedule_{schedule['id']}"

    @property
    def _schedule(self) -> JsonObject | None:
        """The schedule, None once it was deleted."""
        return next(
            (
                schedule
                for schedule in self._tb.get("bedtime_schedules", [])
                if schedule.get("id") == self._schedule_id
            ),
            None,
        )

    @property
    @override
    def name(self) -> str:
        """Follow renames made in the tonies app."""
        return (self._schedule or {}).get("name") or self._initial_name

    @property
    @override
    def available(self) -> bool:
        """Return True while the schedule exists."""
        return super().available and self._schedule is not None

    @property
    @override
    def is_on(self) -> bool:
        """Return True if the schedule is enabled."""
        if self._optimistic is not None:
            return self._optimistic
        return bool((self._schedule or {}).get("enabled"))

    async def _async_set(self, enabled: bool) -> None:
        await self._async_apply(
            enabled,
            self.coordinator.client.patch_bedtime_schedule(
                self._hh_id, self._item_id, self._schedule_id, {"enabled": enabled}
            ),
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the schedule."""
        await self._async_set(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the schedule."""
        await self._async_set(False)


# ── Creative Tonie switches ───────────────────────────────────────────────────


class CreativeTonieSwitch(CreativeTonieEntity, OptimisticEntity[bool], SwitchEntity):
    """An on/off setting of a Creative Tonie."""

    entity_description: CreativeTonieSwitchDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        t_id: str,
        description: CreativeTonieSwitchDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, hh_id, t_id)
        self.entity_description = description
        self._attr_unique_id = f"ct_{t_id}_{description.key}"

    @property
    @override
    def is_on(self) -> bool:
        """Return the setting."""
        if self._optimistic is not None:
            return self._optimistic
        return bool(self.entity_description.value_fn(self._tonie))

    async def _async_set(self, enabled: bool) -> None:
        await self._async_apply(
            enabled,
            self.coordinator.client.patch_creative_tonie(
                self._hh_id, self._item_id, {self.entity_description.key: enabled}
            ),
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the setting."""
        await self._async_set(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the setting."""
        await self._async_set(False)


class TonieShuffleOnSwapSwitch(CreativeTonieEntity, SwitchEntity):
    """Shuffle this Tonie's chapters when a *different* Tonie replaces it on a box.

    Local-only: unlike the Private/Live switches this has no counterpart in the
    Tonie Cloud. The state is persisted in the integration's local Store and the
    swap detection/shuffle happens in the coordinator.
    """

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "shuffle_on_swap"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, t_id: str
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, hh_id, t_id)
        self._attr_unique_id = f"ct_{t_id}_shuffle_on_swap"

    @property
    @override
    def is_on(self) -> bool:
        """Return True if the Tonie is shuffled after a swap."""
        return self.coordinator.is_shuffle_enabled(self._item_id)

    async def _async_set(self, enabled: bool) -> None:
        await self.coordinator.async_set_shuffle_enabled(self._item_id, enabled)
        self.async_write_ha_state()

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Shuffle the Tonie after a swap from now on."""
        await self._async_set(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop shuffling the Tonie after a swap."""
        await self._async_set(False)


# ── Content Tonie and disc switches ───────────────────────────────────────────


class ContentTonieLockSwitch(ContentTonieEntity, OptimisticEntity[bool], SwitchEntity):
    """Lock/unlock this Content Tonie to the current household."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "lock_household"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, ct_id: str
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, hh_id, ct_id)
        # Kept as it is: a new unique id would orphan the existing entities.
        # pylint: disable-next=home-assistant-entity-unique-id-redundant-platform
        self._attr_unique_id = f"content_{ct_id}_lock_switch"

    @property
    @override
    def is_on(self) -> bool:
        """Return True if the Tonie is locked."""
        if self._optimistic is not None:
            return self._optimistic
        return self._tonie.get("locked", False)

    async def _async_lock(self, lock: bool) -> None:
        await self._async_apply(
            lock,
            self.coordinator.client.patch_content_tonie(
                self._hh_id, self._item_id, {"lock": lock}
            ),
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Lock the Tonie."""
        await self._async_lock(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Unlock the Tonie."""
        await self._async_lock(False)


class DiscLockSwitch(DiscEntity, OptimisticEntity[bool], SwitchEntity):
    """Lock/unlock this Content Disc to the current household."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "lock_household"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, disc_id: str
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, hh_id, disc_id)
        # Kept as it is: a new unique id would orphan the existing entities.
        # pylint: disable-next=home-assistant-entity-unique-id-redundant-platform
        self._attr_unique_id = f"disc_{disc_id}_lock_switch"

    @property
    @override
    def is_on(self) -> bool:
        """Return True if the disc is locked."""
        if self._optimistic is not None:
            return self._optimistic
        return self._tonie.get("locked", False)

    async def _async_lock(self, lock: bool) -> None:
        await self._async_apply(
            lock,
            self.coordinator.client.patch_disc(
                self._hh_id, self._item_id, {"lock": lock}
            ),
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Lock the disc."""
        await self._async_lock(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Unlock the disc."""
        await self._async_lock(False)
