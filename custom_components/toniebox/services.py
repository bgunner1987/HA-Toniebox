"""Actions (services) of the Toniebox integration.

Registered once in async_setup, so they exist even while no config entry is
loaded; each call then resolves its target and raises a readable error when
the target is missing or the Tonie Cloud request fails.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service import async_register_admin_service

from .const import DOMAIN, SORT_OPTIONS, is_tng_box
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .entity import async_call_cloud

_LOGGER = logging.getLogger(__name__)

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

# Service field → Tonie Cloud bedtime schedule field
_SCHEDULE_FIELDS = {
    "name": "name",
    "sleep_time": "sleepTime",
    "wakeup_time": "wakeupTime",
    "days": "days",
    "enabled": "enabled",
    "alarm_enabled": "alarmEnabled",
    "alarm_morning_light": "alarmMorningLight",
    "alarm_tone": "alarmTone",
    "alarm_volume": "alarmVolume",
}


@dataclass(slots=True)
class _Target:
    """A Creative Tonie or Toniebox an action was called for."""

    coordinator: TonieboxDataUpdateCoordinator
    hh_id: str
    item_id: str
    item: dict[str, Any]


def _validation_error(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


def _loaded_coordinator(hass: HomeAssistant, config_entry_id: str | None) -> TonieboxDataUpdateCoordinator:
    """Return the coordinator of a loaded Toniebox config entry."""
    entry: TonieboxConfigEntry | None = (
        hass.config_entries.async_get_entry(config_entry_id) if config_entry_id else None
    )
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        raise _validation_error("entry_not_loaded")
    return entry.runtime_data


def _first_loaded_coordinator(hass: HomeAssistant) -> TonieboxDataUpdateCoordinator:
    """Coordinator for account-wide actions (vouchers, notifications, ...)."""
    entries: list[TonieboxConfigEntry] = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise _validation_error("entry_not_loaded")
    return entries[0].runtime_data


def _resolve(hass: HomeAssistant, entity_id: str, prefix: str, category: str) -> _Target:
    """Map a Toniebox entity to the Creative Tonie / Toniebox it belongs to.

    Entities carry their item id in the unique_id ("ct_<id>_…" for Creative
    Tonies, "tb_<id>_…" for Tonieboxes).
    """
    reg_entry = er.async_get(hass).async_get(entity_id)
    if reg_entry is None or reg_entry.platform != DOMAIN:
        raise _validation_error("entity_not_found", entity_id=entity_id)
    key = "not_a_creative_tonie" if category == "creativetonies" else "not_a_toniebox"
    if not reg_entry.unique_id.startswith(prefix):
        raise _validation_error(key, entity_id=entity_id)
    uid = reg_entry.unique_id[len(prefix):]
    coordinator = _loaded_coordinator(hass, reg_entry.config_entry_id)
    for hh_id, hh in (coordinator.data or {}).get("households", {}).items():
        for item_id, item in hh.get(category, {}).items():
            if uid == item_id or uid.startswith(f"{item_id}_"):
                return _Target(coordinator, hh_id, item_id, item)
    raise _validation_error(key, entity_id=entity_id)


def _creative_tonie(hass: HomeAssistant, call: ServiceCall) -> _Target:
    return _resolve(hass, call.data["entity_id"], "ct_", "creativetonies")


def _toniebox(hass: HomeAssistant, call: ServiceCall) -> _Target:
    return _resolve(hass, call.data["entity_id"], "tb_", "tonieboxes")


def _read_file(path: str) -> bytes | None:
    """Read a file outside the event loop (used via async_add_executor_job).

    Returns None if the path is not a regular file.
    """
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read()


async def _run(target: _Target, request: Awaitable[Any]) -> Any:
    """Run a cloud request for a target and refresh its data afterwards."""
    result = await async_call_cloud(request)
    await target.coordinator.async_request_refresh()
    return result


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register all Toniebox actions."""

    def register(
        name: str,
        handler: Callable[[ServiceCall], Awaitable[Any]],
        schema: vol.Schema,
        **kwargs: Any,
    ) -> None:
        hass.services.async_register(DOMAIN, name, handler, schema=schema, **kwargs)

    # ── Creative Tonie actions ────────────────────────────────────────────────

    async def handle_clear_chapters(call: ServiceCall) -> None:
        t = _creative_tonie(hass, call)
        await _run(t, t.coordinator.client.clear_chapters(t.hh_id, t.item_id))

    register(
        "clear_chapters", handle_clear_chapters,
        vol.Schema({vol.Required("entity_id"): cv.string}),
    )

    async def handle_sort_chapters(call: ServiceCall) -> None:
        t = _creative_tonie(hass, call)
        await _run(
            t, t.coordinator.client.sort_chapters(t.hh_id, t.item_id, call.data["sort_by"])
        )

    register(
        "sort_chapters", handle_sort_chapters,
        vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Optional("sort_by", default="title"): vol.In(SORT_OPTIONS),
        }),
    )

    async def handle_remove_chapter(call: ServiceCall) -> None:
        t = _creative_tonie(hass, call)
        await _run(
            t, t.coordinator.client.remove_chapter(t.hh_id, t.item_id, call.data["chapter_id"])
        )

    register(
        "remove_chapter", handle_remove_chapter,
        vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Required("chapter_id"): cv.string,
        }),
    )

    async def handle_move_chapter(call: ServiceCall) -> None:
        t = _creative_tonie(hass, call)
        await _run(
            t,
            t.coordinator.client.move_chapter(
                t.hh_id, t.item_id, call.data["chapter_id"], call.data["direction"]
            ),
        )

    register(
        "move_chapter", handle_move_chapter,
        vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Required("chapter_id"): cv.string,
            vol.Optional("direction", default="up"): vol.In(["up", "down"]),
        }),
    )

    async def handle_rename_tonie(call: ServiceCall) -> None:
        t = _creative_tonie(hass, call)
        await _run(
            t,
            t.coordinator.client.patch_creative_tonie(
                t.hh_id, t.item_id, {"name": call.data["name"]}
            ),
        )

    register(
        "rename_tonie", handle_rename_tonie,
        vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Required("name"): cv.string,
        }),
    )

    async def handle_redeem_token(call: ServiceCall) -> None:
        t = _creative_tonie(hass, call)
        await _run(
            t,
            t.coordinator.client.redeem_token_to_creative_tonie(
                t.hh_id, t.item_id, call.data["token"]
            ),
        )

    register(
        "redeem_content_token", handle_redeem_token,
        vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Required("token"): cv.string,
        }),
    )

    async def handle_apply_tune(call: ServiceCall) -> None:
        t = _creative_tonie(hass, call)
        await _run(
            t, t.coordinator.client.put_tonie_tune(t.hh_id, t.item_id, call.data["tune_id"])
        )

    register(
        "apply_tune", handle_apply_tune,
        vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Required("tune_id"): cv.string,
        }),
    )

    async def handle_remove_tune(call: ServiceCall) -> None:
        t = _creative_tonie(hass, call)
        await _run(t, t.coordinator.client.delete_tonie_tune(t.hh_id, t.item_id))

    register(
        "remove_tune", handle_remove_tune,
        vol.Schema({vol.Required("entity_id"): cv.string}),
    )

    async def handle_upload_audio(call: ServiceCall) -> None:
        t = _creative_tonie(hass, call)
        file_path = call.data["file_path"]
        filename = os.path.basename(file_path)
        title = call.data.get("title") or os.path.splitext(filename)[0]

        # isfile() is blocking I/O too, so it runs in the executor with the read.
        file_data = await hass.async_add_executor_job(_read_file, file_path)
        if file_data is None:
            raise _validation_error("file_not_found", file_path=file_path)

        await _run(
            t,
            t.coordinator.client.upload_and_add_chapter(
                t.hh_id, t.item_id, file_data, filename, title
            ),
        )
        _LOGGER.info("upload_audio: uploaded '%s' to %s", filename, call.data["entity_id"])

    # Admin-only: the action reads an arbitrary path on the host and sends it
    # to the Tonie Cloud, so non-admin users must not be able to call it.
    async_register_admin_service(
        hass, DOMAIN, "upload_audio", handle_upload_audio,
        schema=vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Required("file_path"): cv.string,
            vol.Optional("title", default=""): cv.string,
        }),
    )

    # ── Toniebox actions ──────────────────────────────────────────────────────

    async def handle_rename_toniebox(call: ServiceCall) -> None:
        t = _toniebox(hass, call)
        await _run(
            t,
            t.coordinator.client.patch_toniebox(t.hh_id, t.item_id, {"name": call.data["name"]}),
        )

    register(
        "rename_toniebox", handle_rename_toniebox,
        vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Required("name"): cv.string,
        }),
    )

    async def handle_sleeptimer(call: ServiceCall) -> None:
        t = _toniebox(hass, call)
        if not is_tng_box(t.item):
            raise _validation_error("not_tng", entity_id=call.data["entity_id"])
        mac = t.item.get("mac_address") or ""
        minutes = call.data["minutes"]
        if minutes <= 0:
            t.coordinator.ici_cancel_sleep_timer(mac)
            return
        alarm = call.data.get("alarm")
        t.coordinator.ici_set_sleep_timer(
            mac,
            minutes * 60,
            {
                "morningLight": bool(alarm.get("morning_light", True)),
                "tone": alarm.get("tone", "alarmLoop1.opus"),
                "volume": int(alarm.get("volume", 100)),
            } if alarm else None,
            bool(call.data.get("one_time_alarm", False)),
        )

    register(
        "sleeptimer", handle_sleeptimer,
        vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Required("minutes"): vol.All(vol.Coerce(int), vol.Range(min=0, max=1092)),
            vol.Optional("one_time_alarm", default=False): bool,
            vol.Optional("alarm"): vol.Schema({
                vol.Optional("tone", default="alarmLoop1.opus"): str,
                vol.Optional("volume", default=100): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
                vol.Optional("morning_light", default=True): bool,
            }),
        }),
    )

    async def handle_set_bedtime_schedule(call: ServiceCall) -> dict[str, Any]:
        t = _toniebox(hass, call)
        client = t.coordinator.client
        payload = {
            api: call.data[key] for key, api in _SCHEDULE_FIELDS.items() if key in call.data
        }
        if "schedule_id" in call.data:
            request = client.patch_bedtime_schedule(
                t.hh_id, t.item_id, call.data["schedule_id"], payload
            )
        else:
            request = client.create_bedtime_schedule(t.hh_id, t.item_id, payload)
        result = await _run(t, request)
        return result if isinstance(result, dict) else {}

    register(
        "set_bedtime_schedule", handle_set_bedtime_schedule,
        vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Optional("schedule_id"): cv.string,
            vol.Optional("name"): cv.string,
            vol.Optional("sleep_time"): vol.All(cv.time, lambda t: t.strftime("%H:%M")),
            vol.Optional("wakeup_time"): vol.All(cv.time, lambda t: t.strftime("%H:%M")),
            vol.Optional("days"): [vol.In(_WEEKDAYS)],
            vol.Optional("enabled"): cv.boolean,
            vol.Optional("alarm_enabled"): cv.boolean,
            vol.Optional("alarm_morning_light"): cv.boolean,
            vol.Optional("alarm_tone"): cv.string,
            vol.Optional("alarm_volume"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def handle_delete_bedtime_schedule(call: ServiceCall) -> None:
        t = _toniebox(hass, call)
        await _run(
            t,
            t.coordinator.client.delete_bedtime_schedule(
                t.hh_id, t.item_id, call.data["schedule_id"]
            ),
        )

    register(
        "delete_bedtime_schedule", handle_delete_bedtime_schedule,
        vol.Schema({
            vol.Required("entity_id"): cv.string,
            vol.Required("schedule_id"): cv.string,
        }),
    )

    # ── Account-wide actions ──────────────────────────────────────────────────

    def account_action(
        request: Callable[[TonieboxDataUpdateCoordinator, ServiceCall], Awaitable[Any]],
    ) -> Callable[[ServiceCall], Awaitable[None]]:
        async def handler(call: ServiceCall) -> None:
            coordinator = _first_loaded_coordinator(hass)
            await async_call_cloud(request(coordinator, call))
            await coordinator.async_request_refresh()

        return handler

    register(
        "redeem_voucher",
        account_action(lambda c, call: c.client.redeem_voucher(call.data["code"])),
        vol.Schema({vol.Required("code"): cv.string}),
    )
    register(
        "dismiss_all_notifications",
        account_action(lambda c, call: c.client.delete_all_notifications()),
        vol.Schema({}),
    )
    register(
        "accept_invitation",
        account_action(lambda c, call: c.client.accept_invitation(call.data["invitation_id"])),
        vol.Schema({vol.Required("invitation_id"): cv.string}),
    )
    register(
        "decline_invitation",
        account_action(lambda c, call: c.client.delete_invitation(call.data["invitation_id"])),
        vol.Schema({vol.Required("invitation_id"): cv.string}),
    )
