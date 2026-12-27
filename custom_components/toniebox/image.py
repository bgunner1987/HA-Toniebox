"""Image platform — Toniebox preview image based on bleColorId."""

from collections.abc import Mapping
import logging
from typing import Any, override

import httpx2

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .entity import BoxEntity, async_add_item_entities

_LOGGER = logging.getLogger(__name__)

# Coordinator-based and read-only: no limit needed.
PARALLEL_UPDATES = 0

# bleColorId → CDN preview thumbnail. Fallback only: Tonies moves these CDN
# paths without notice (yellow already returns 403), so the thumbnails from
# GET /box-item-previews are preferred whenever the API provides them.
BLE_COLOR_THUMBNAILS: dict[int, str] = {
    0: "https://cdn.tonies.de/upload/tb2_preview_blue.png",
    1: "https://cdn.tonies.de/upload/tb2_preview_grey.png",
    2: "https://cdn.tonies.de/upload/tb2_preview_red.png",
    3: "https://cdn.tonies.de/upload/tb2_preview_pink.png",
    4: "https://cdn.tonies.de/upload/tb2_preview_teal.png",
    5: "https://cdn.tonies.de/upload/tb2_preview_yellow.png",
}

BLE_COLOR_NAMES: dict[int, str] = {
    0: "Himmelblau",
    1: "Mondgrau",
    2: "Rot",
    3: "Rosa",
    4: "Meeresgrün",
    5: "Blitzgelb",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TonieboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the images."""
    coordinator = entry.runtime_data
    async_add_item_entities(
        entry,
        async_add_entities,
        {"tonieboxes": lambda hh_id, tb_id: [TonieboxImage(coordinator, hh_id, tb_id)]},
    )


class TonieboxImage(BoxEntity, ImageEntity):
    """Preview image of a Toniebox based on its color (bleColorId)."""

    _attr_translation_key = "toniebox_image"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, tb_id: str
    ) -> None:
        """Initialize the image."""
        BoxEntity.__init__(self, coordinator, hh_id, tb_id)
        ImageEntity.__init__(self, coordinator.hass)
        self._image_cache: tuple[tuple[str, ...], bytes] | None = None
        # Kept as it is: a new unique id would orphan the existing entities.
        # pylint: disable-next=home-assistant-entity-unique-id-redundant-platform
        self._attr_unique_id = f"tb_{tb_id}_image"
        # Use current time so HA treats the image as fresh on first load
        self._attr_image_last_updated = dt_util.utcnow()

    def _candidate_urls(self) -> tuple[str, ...]:
        """Image URLs in order of preference, without duplicates."""
        color_id = self._tb.get("ble_color_id")
        urls = (
            self.coordinator.box_previews.get(color_id) if color_id is not None else "",
            BLE_COLOR_THUMBNAILS.get(color_id) if color_id is not None else "",
            # API imageUrl (classic boxes and unknown TNG colors)
            self._tb.get("image_url"),
        )
        return tuple(dict.fromkeys(url for url in urls if url))

    @override
    async def async_image(self) -> bytes | None:
        """Return the first candidate image that actually loads."""
        candidates = self._candidate_urls()
        if self._image_cache and self._image_cache[0] == candidates:
            return self._image_cache[1]
        for url in candidates:
            try:
                response = await self._client.get(
                    url, timeout=10, follow_redirects=True
                )
                response.raise_for_status()
            except httpx2.HTTPError as err:
                _LOGGER.debug("Toniebox image %s not available: %s", url, err)
                continue
            content_type = response.headers.get("content-type", "").split(";")[0]
            if not content_type.startswith("image/"):
                _LOGGER.debug(
                    "Toniebox image %s is not an image (%s)", url, content_type
                )
                continue
            self._attr_content_type = content_type
            self._image_cache = (candidates, response.content)
            return response.content
        return None

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any]:
        """Return the color of the box."""
        color_id = self._tb.get("ble_color_id")
        if color_id is None:
            return {}
        attributes: dict[str, Any] = {"ble_color_id": color_id}
        if color_id in BLE_COLOR_NAMES:
            attributes["color_name"] = BLE_COLOR_NAMES[color_id]
        return attributes
