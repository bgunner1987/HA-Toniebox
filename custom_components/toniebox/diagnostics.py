"""Diagnostics of the Toniebox integration."""

from collections.abc import Iterable, Mapping
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_PASSWORD, CONF_USERNAME
from .coordinator import TonieboxConfigEntry
from .models import Toniebox

# Whatever identifies the account, a person, a figure or a box
_TO_REDACT = {
    CONF_USERNAME,
    CONF_PASSWORD,
    "id",
    "name",
    "title",
    "household_id",
    "toniebox_id",
    "tonieboxId",
    "householdId",
    "item_id",
    "itemId",
    "mac_address",
    "macAddress",
    "ssid",
    "tune_id",
    "tuneId",
    "sales_id",
    "salesId",
    "image_url",
    "imageUrl",
    "tonieImageUrl",
    "coverUrl",
    "series",
    "mac",
    "serial",
    "serialNumber",
    # Raw answers of the cloud that may hold anything
    "alarm",
    "extras",
    "placement",
    "playback_info",
    "transcoding_errors",
}
# What a pair of headphones sends besides its address and name
_HEADPHONE_KEYS = {"battery", "color", "type"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TonieboxConfigEntry
) -> dict[str, Any]:
    """Return what the integration knows, without anything personal."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry_data": async_redact_data(entry.data, _TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "ici_connected": (
            coordinator.ici_client.connected if coordinator.ici_client else None
        ),
        "notifications": _count(data["notifications"]),
        "system_notifications": _count(data["system_notifications"]),
        "invitations": _count(data["invitations"]),
        # Lists, as the keys of these dicts are ids
        "households": [
            {
                "sources_ok": household["sources_ok"],
                "children": _count(household["children"]),
                "memberships": _count(household["memberships"]),
                "tonieboxes": [
                    _toniebox(box) for box in household["tonieboxes"].values()
                ],
                "creativetonies": _redact(household["creativetonies"].values()),
                "contenttonies": _redact(household["contenttonies"].values()),
                "discs": _redact(household["discs"].values()),
            }
            for household in data["households"].values()
        ],
    }


def _count(items: list[Any] | None) -> int | None:
    """Count items that are personal themselves; None if they are missing."""
    return None if items is None else len(items)


def _redact(items: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Redact every item."""
    return [async_redact_data(item, _TO_REDACT) for item in items]


def _toniebox(box: Toniebox) -> dict[str, Any]:
    """Redact a box; of its headphones only known values are included."""
    redacted: dict[str, Any] = async_redact_data(box, _TO_REDACT)
    if headphones := box.get("headphones"):
        redacted["headphones"] = {
            "output": headphones["output"],
            "connected": [
                {key: value for key, value in item.items() if key in _HEADPHONE_KEYS}
                for item in headphones["connected"]
            ],
        }
    return redacted
