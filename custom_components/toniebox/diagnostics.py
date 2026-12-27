"""Diagnostics of the Toniebox integration."""

from collections.abc import Iterable, Mapping
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_PASSWORD, CONF_USERNAME
from .coordinator import TonieboxConfigEntry
from .models import JsonObject, Toniebox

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
# The other raw answers: only what is known to be harmless
_HEADPHONE_KEYS = {"battery", "color", "type"}
_FIRMWARE_KEYS = {"version", "toniesVersion"}
_SCHEDULE_KEYS = {
    "alarmEnabled",
    "alarmMorningLight",
    "alarmTone",
    "alarmVolume",
    "days",
    "enabled",
    "sleepTime",
    "wakeupTime",
}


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


def _pick(item: JsonObject, keys: set[str]) -> JsonObject:
    """Return the known harmless values of a raw answer."""
    return {key: value for key, value in item.items() if key in keys}


def _toniebox(box: Toniebox) -> dict[str, Any]:
    """Redact a box."""
    redacted: dict[str, Any] = async_redact_data(box, _TO_REDACT)
    redacted["firmware"] = _pick(box["firmware"], _FIRMWARE_KEYS)
    redacted["bedtime_schedules"] = [
        _pick(schedule, _SCHEDULE_KEYS) for schedule in box["bedtime_schedules"]
    ]
    if headphones := box.get("headphones"):
        redacted["headphones"] = {
            "output": headphones["output"],
            "connected": [
                _pick(item, _HEADPHONE_KEYS) for item in headphones["connected"]
            ],
        }
    return redacted
