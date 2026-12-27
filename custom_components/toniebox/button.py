"""Button platform — buttons on their respective devices."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import override

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SORT_BY_DATE, SORT_BY_FILENAME, SORT_BY_RANDOM, SORT_BY_TITLE
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .entity import (
    BoxEntity,
    ContentTonieEntity,
    CreativeTonieEntity,
    HouseholdEntity,
    async_add_item_entities,
    cloud_action,
)
from .tonie_client import TonieCloudClient

# Send one action at a time to the Tonie Cloud / ICI broker.
PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class ItemButtonDescription(ButtonEntityDescription):
    """A button of a box or Creative Tonie.

    The key is the last part of the unique id. Every button ends with a refresh;
    without a press_fn that is all it does.
    """

    # Called with the client, the household id and the item id
    press_fn: Callable[[TonieCloudClient, str, str], Awaitable[object]] | None = None


CREATIVE_TONIE_BUTTONS: tuple[ItemButtonDescription, ...] = (
    ItemButtonDescription(
        key="clear",
        translation_key="clear_chapters",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        press_fn=lambda client, hh_id, t_id: client.clear_chapters(hh_id, t_id),
    ),
    ItemButtonDescription(
        key="sort_title",
        translation_key="sort_by_title",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client, hh_id, t_id: client.sort_chapters(
            hh_id, t_id, SORT_BY_TITLE
        ),
    ),
    ItemButtonDescription(
        key="sort_filename",
        translation_key="sort_by_filename",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client, hh_id, t_id: client.sort_chapters(
            hh_id, t_id, SORT_BY_FILENAME
        ),
    ),
    ItemButtonDescription(
        key="sort_date",
        translation_key="sort_by_date",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client, hh_id, t_id: client.sort_chapters(
            hh_id, t_id, SORT_BY_DATE
        ),
    ),
    ItemButtonDescription(
        key="sort_random",
        translation_key="sort_by_random",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client, hh_id, t_id: client.sort_chapters(
            hh_id, t_id, SORT_BY_RANDOM
        ),
    ),
    ItemButtonDescription(
        key="refresh",
        translation_key="refresh",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)

BOX_BUTTONS: tuple[ItemButtonDescription, ...] = (
    ItemButtonDescription(
        key="refresh",
        translation_key="refresh",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ItemButtonDescription(
        # Resets all settings except name & language. Deliberately hidden by
        # default: a destructive action.
        key="reset",
        translation_key="factory_reset",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        press_fn=lambda client, hh_id, tb_id: client.patch_toniebox(
            hh_id, tb_id, {"reset": True}
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TonieboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    coordinator = entry.runtime_data

    def creative_tonie_entities(hh_id: str, t_id: str) -> list[Entity]:
        return [
            CreativeTonieButton(coordinator, hh_id, t_id, description)
            for description in CREATIVE_TONIE_BUTTONS
        ]

    def box_entities(hh_id: str, tb_id: str) -> list[Entity]:
        return [
            TonieboxButton(coordinator, hh_id, tb_id, description)
            for description in BOX_BUTTONS
        ]

    async_add_item_entities(
        entry,
        async_add_entities,
        {
            "creativetonies": creative_tonie_entities,
            "tonieboxes": box_entities,
            "contenttonies": lambda hh_id, ct_id: [
                ContentTonieTuneRemoveButton(coordinator, hh_id, ct_id)
            ],
        },
        lambda hh_id: [HouseholdRefreshButton(coordinator, hh_id)],
    )


class HouseholdRefreshButton(HouseholdEntity, ButtonEntity):
    """Polls the Tonie Cloud right away."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "refresh_all"

    def __init__(self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str) -> None:
        """Initialize the button."""
        super().__init__(coordinator, hh_id)
        self._attr_unique_id = f"hh_{hh_id}_refresh"

    @override
    async def async_press(self) -> None:
        """Poll the cloud."""
        await self.coordinator.async_request_refresh()


class CreativeTonieButton(CreativeTonieEntity, ButtonEntity):
    """A button of a Creative Tonie."""

    entity_description: ItemButtonDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        t_id: str,
        description: ItemButtonDescription,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, hh_id, t_id)
        self.entity_description = description
        self._attr_unique_id = f"ct_{t_id}_btn_{description.key}"

    @cloud_action
    @override
    async def async_press(self) -> None:
        """Send the request and fetch the result."""
        if press := self.entity_description.press_fn:
            await press(self.coordinator.client, self._hh_id, self._item_id)
        await self.coordinator.async_request_refresh()


class TonieboxButton(BoxEntity, ButtonEntity):
    """A button of a Toniebox."""

    entity_description: ItemButtonDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        tb_id: str,
        description: ItemButtonDescription,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, hh_id, tb_id)
        self.entity_description = description
        self._attr_unique_id = f"tb_{tb_id}_btn_{description.key}"

    @cloud_action
    @override
    async def async_press(self) -> None:
        """Send the request and fetch the result."""
        if press := self.entity_description.press_fn:
            await press(self.coordinator.client, self._hh_id, self._item_id)
        await self.coordinator.async_request_refresh()


class ContentTonieTuneRemoveButton(ContentTonieEntity, ButtonEntity):
    """Remove the currently active Tune from this Content Tonie."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False  # only relevant with a Tune
    _attr_translation_key = "remove_tune"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, ct_id: str
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, hh_id, ct_id)
        self._attr_unique_id = f"content_{ct_id}_remove_tune"

    @cloud_action
    @override
    async def async_press(self) -> None:
        """Remove the Tune."""
        await self.coordinator.client.delete_tonie_tune(self._hh_id, self._item_id)
        await self.coordinator.async_request_refresh()
