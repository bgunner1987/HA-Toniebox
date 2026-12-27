"""Select platform — enum settings of Tonieboxes + language of Content Tonies."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import BOX_LANGUAGES, is_tng_box
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .entity import (
    BoxEntity,
    ContentTonieEntity,
    OptimisticEntity,
    async_add_item_entities,
)
from .models import Toniebox

# Send one action at a time to the Tonie Cloud / ICI broker.
PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class BoxSelectDescription(SelectEntityDescription):
    """A select of a Toniebox; the key is the last part of the unique id."""

    options: list[str]
    # Name of the setting in the PATCH request
    api_key: str
    # Used by the box while the setting was never changed
    default: str
    value_fn: Callable[[Toniebox], str | None]
    exists_fn: Callable[[Toniebox], bool]


BOX_SELECTS: tuple[BoxSelectDescription, ...] = (
    BoxSelectDescription(
        key="led_level",
        translation_key="led_level",
        entity_category=EntityCategory.CONFIG,
        options=["on", "off", "dimmed"],
        api_key="ledLevel",
        default="on",
        value_fn=lambda box: box.get("led_level"),
        exists_fn=lambda box: not is_tng_box(box),
    ),
    BoxSelectDescription(
        key="skipping_direction",
        translation_key="skipping_direction",
        entity_category=EntityCategory.CONFIG,
        options=["right", "left"],
        api_key="skippingDirection",
        default="right",
        value_fn=lambda box: box.get("skipping_direction"),
        exists_fn=is_tng_box,
    ),
    BoxSelectDescription(
        key="tap_direction",
        translation_key="tap_direction",
        entity_category=EntityCategory.CONFIG,
        options=["left", "right"],
        api_key="tapDirection",
        default="left",
        value_fn=lambda box: box.get("tap_direction"),
        exists_fn=lambda box: not is_tng_box(box),
    ),
    BoxSelectDescription(
        key="age_mode",
        translation_key="age_mode",
        entity_category=EntityCategory.CONFIG,
        options=["1+", "3+"],
        api_key="ageMode",
        default="3+",
        value_fn=lambda box: box.get("age_mode"),
        exists_fn=lambda box: "ageMode" in box.get("features", []),
    ),
    BoxSelectDescription(
        key="language",
        translation_key="language",
        entity_category=EntityCategory.CONFIG,
        options=BOX_LANGUAGES,
        api_key="language",
        default="de",
        value_fn=lambda box: box.get("language"),
        exists_fn=lambda box: "language" in box.get("features", []),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TonieboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the selects."""
    coordinator = entry.runtime_data

    def box_entities(hh_id: str, tb_id: str) -> list[Entity]:
        box = coordinator.data["households"][hh_id]["tonieboxes"][tb_id]
        return [
            TonieboxSelect(coordinator, hh_id, tb_id, description)
            for description in BOX_SELECTS
            if description.exists_fn(box)
        ]

    async_add_item_entities(
        entry,
        async_add_entities,
        {
            "tonieboxes": box_entities,
            "contenttonies": lambda hh_id, ct_id: [
                ContentTonieLanguageSelect(coordinator, hh_id, ct_id)
            ],
        },
    )


class TonieboxSelect(BoxEntity, OptimisticEntity[str], SelectEntity):
    """A writable enum setting of a Toniebox."""

    entity_description: BoxSelectDescription

    def __init__(
        self,
        coordinator: TonieboxDataUpdateCoordinator,
        hh_id: str,
        tb_id: str,
        description: BoxSelectDescription,
    ) -> None:
        """Initialize the select."""
        super().__init__(coordinator, hh_id, tb_id)
        self.entity_description = description
        self._attr_unique_id = f"tb_{tb_id}_{description.key}"

    @property
    @override
    def current_option(self) -> str | None:
        """Return the setting, None if it is not one of the options."""
        if self._optimistic is not None:
            return self._optimistic
        value = self.entity_description.value_fn(self._tb)
        if value is None:
            return self.entity_description.default
        return value if value in self.entity_description.options else None

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the setting."""
        await self._async_apply(
            option,
            self.coordinator.client.patch_toniebox(
                self._hh_id, self._item_id, {self.entity_description.api_key: option}
            ),
        )


class ContentTonieLanguageSelect(
    ContentTonieEntity, OptimisticEntity[str], SelectEntity
):
    """Language selector for multi-language Content Tonies."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = BOX_LANGUAGES
    # Hidden by default — only relevant for multi-language Content Tonies
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "language"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, ct_id: str
    ) -> None:
        """Initialize the select."""
        super().__init__(coordinator, hh_id, ct_id)
        self._attr_unique_id = f"content_{ct_id}_language"

    @property
    @override
    def current_option(self) -> str | None:
        """Return the language, None if it is not one of the options."""
        if self._optimistic is not None:
            return self._optimistic
        # The cloud answers with a full tag like "de-DE".
        language = str(self._tonie.get("language")).lower()
        for option in (language, language.split("-", maxsplit=1)[0]):
            if option in BOX_LANGUAGES:
                return option
        return None

    @property
    @override
    def available(self) -> bool:
        """Return True if the API returns a language for this Tonie."""
        return super().available and self._tonie.get("language") is not None

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the language."""
        await self._async_apply(
            option,
            self.coordinator.client.patch_content_tonie(
                self._hh_id, self._item_id, {"language": option}
            ),
        )
