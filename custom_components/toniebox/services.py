"""Actions (services) of the Toniebox integration.

Registered once in async_setup, so they exist even while no config entry is
loaded; each call then resolves its target and raises a readable error when
the target is missing or the Tonie Cloud request fails.
"""

from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from datetime import time
import logging
from pathlib import Path
from typing import Any, Literal

import probatio

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.service import async_register_admin_service

from .const import (
    DOMAIN,
    SERVICE_CLEAR_CHAPTERS,
    SERVICE_MOVE_CHAPTER,
    SERVICE_REMOVE_CHAPTER,
    SERVICE_SORT_CHAPTERS,
    SERVICE_UPLOAD_AUDIO,
    SORT_BY_TITLE,
    SORT_OPTIONS,
    WEEKDAYS,
    is_tng_box,
)
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .entity import async_call_cloud
from .models import JsonObject
from .tonie_client import TonieCloudClient

_LOGGER = logging.getLogger(__name__)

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
_DEFAULT_ALARM_TONE = "alarmLoop1.opus"
_PERCENT = probatio.All(probatio.Coerce(int), probatio.Range(min=0, max=100))


def _hh_mm(value: time) -> str:
    """Format a time the way the bedtime schedules store it."""
    return value.strftime("%H:%M")


SLEEP_TIMER_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_ENTITY_ID): cv.string,
        # The box stores the seconds as uint16, see async_ici_set_sleep_timer.
        probatio.Required("minutes"): probatio.All(
            probatio.Coerce(int), probatio.Range(min=0, max=1092)
        ),
        probatio.Optional("one_time_alarm", default=False): bool,
        probatio.Optional("alarm"): probatio.Schema(
            {
                probatio.Optional("tone", default=_DEFAULT_ALARM_TONE): str,
                probatio.Optional("volume", default=100): _PERCENT,
                probatio.Optional("morning_light", default=True): bool,
            }
        ),
    }
)

SET_BEDTIME_SCHEDULE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_ENTITY_ID): cv.string,
        probatio.Optional("schedule_id"): cv.string,
        probatio.Optional("name"): cv.string,
        probatio.Optional("sleep_time"): probatio.All(cv.time, _hh_mm),
        probatio.Optional("wakeup_time"): probatio.All(cv.time, _hh_mm),
        probatio.Optional("days"): [probatio.In(WEEKDAYS)],
        probatio.Optional("enabled"): cv.boolean,
        probatio.Optional("alarm_enabled"): cv.boolean,
        probatio.Optional("alarm_morning_light"): cv.boolean,
        probatio.Optional("alarm_tone"): cv.string,
        probatio.Optional("alarm_volume"): _PERCENT,
    }
)


@dataclass(slots=True)
class _Target:
    """The Creative Tonie or Toniebox an action was called for."""

    coordinator: TonieboxDataUpdateCoordinator
    hh_id: str
    item_id: str

    @property
    def client(self) -> TonieCloudClient:
        """The client of the account the item belongs to."""
        return self.coordinator.client

    async def async_run[_T](self, request: Awaitable[_T]) -> _T:
        """Run a cloud request and refresh the data afterwards."""
        result = await async_call_cloud(request)
        await self.coordinator.async_request_refresh()
        return result


type _TargetHandler = Callable[[_Target, ServiceCall], Awaitable[object]]


def _validation_error(key: str, **placeholders: str) -> ServiceValidationError:
    """Return a translated error for a call that cannot work."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


def _resolve(
    call: ServiceCall, prefix: str, category: Literal["creativetonies", "tonieboxes"]
) -> _Target:
    """Map a Toniebox entity to the Creative Tonie / Toniebox it belongs to.

    Entities carry their item id in the unique_id ("ct_<id>_…" for Creative
    Tonies, "tb_<id>_…" for Tonieboxes).
    """
    entity_id: str = call.data[ATTR_ENTITY_ID]
    reg_entry = er.async_get(call.hass).async_get(entity_id)
    if reg_entry is None or reg_entry.platform != DOMAIN:
        raise _validation_error("entity_not_found", entity_id=entity_id)
    key = "not_a_creative_tonie" if category == "creativetonies" else "not_a_toniebox"
    if not reg_entry.unique_id.startswith(prefix):
        raise _validation_error(key, entity_id=entity_id)
    uid = reg_entry.unique_id.removeprefix(prefix)
    entry: TonieboxConfigEntry | None = call.hass.config_entries.async_get_entry(
        reg_entry.config_entry_id or ""
    )
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        raise _validation_error("entry_not_loaded")
    coordinator = entry.runtime_data
    for hh_id, household in coordinator.data["households"].items():
        for item_id in household[category]:
            if uid.startswith(f"{item_id}_"):
                return _Target(coordinator, hh_id, item_id)
    raise _validation_error(key, entity_id=entity_id)


def _creative_tonie_action(
    handler: _TargetHandler,
) -> Callable[[ServiceCall], Coroutine[Any, Any, None]]:
    """Return a service handler that acts on a Creative Tonie."""

    async def service_handler(call: ServiceCall) -> None:
        await handler(_resolve(call, "ct_", "creativetonies"), call)

    return service_handler


def _toniebox_action(
    handler: _TargetHandler,
) -> Callable[[ServiceCall], Coroutine[Any, Any, None]]:
    """Return a service handler that acts on a Toniebox."""

    async def service_handler(call: ServiceCall) -> None:
        await handler(_resolve(call, "tb_", "tonieboxes"), call)

    return service_handler


def _account_action(
    request: Callable[[TonieCloudClient, ServiceCall], Awaitable[object]],
) -> Callable[[ServiceCall], Coroutine[Any, Any, None]]:
    """Return a service handler for the account (vouchers, invitations, ...)."""

    async def service_handler(call: ServiceCall) -> None:
        entries: list[TonieboxConfigEntry] = (
            call.hass.config_entries.async_loaded_entries(DOMAIN)
        )
        if not entries:
            raise _validation_error("entry_not_loaded")
        coordinator = entries[0].runtime_data
        await async_call_cloud(request(coordinator.client, call))
        await coordinator.async_request_refresh()

    return service_handler


# ── Creative Tonie actions ────────────────────────────────────────────────────


def _read_file(path: Path) -> bytes | None:
    """Read a file; None if the path is not a regular file. Blocking."""
    return path.read_bytes() if path.is_file() else None


async def _async_upload_audio(target: _Target, call: ServiceCall) -> None:
    """Upload an audio file from the host as a new chapter."""
    path = Path(call.data["file_path"])
    try:
        file_data = await call.hass.async_add_executor_job(_read_file, path)
    except OSError as err:
        raise _validation_error(
            "file_not_readable", file_path=str(path), error=str(err)
        ) from err
    if file_data is None:
        raise _validation_error("file_not_found", file_path=str(path))
    await target.async_run(
        target.client.upload_and_add_chapter(
            target.hh_id,
            target.item_id,
            file_data,
            path.name,
            call.data["title"] or path.stem,
        )
    )
    _LOGGER.debug("Uploaded '%s' to %s", path.name, call.data[ATTR_ENTITY_ID])


# ── Toniebox actions ──────────────────────────────────────────────────────────


async def _async_sleep_timer(target: _Target, call: ServiceCall) -> None:
    """Start or, with 0 minutes, cancel the sleep timer."""
    household = target.coordinator.data["households"][target.hh_id]
    box = household["tonieboxes"][target.item_id]
    if not is_tng_box(box):
        raise _validation_error("not_tng", entity_id=call.data[ATTR_ENTITY_ID])
    mac = box["mac_address"] or ""
    minutes: int = call.data["minutes"]
    if not minutes:
        await target.coordinator.async_ici_cancel_sleep_timer(mac)
        return
    alarm: JsonObject | None = call.data.get("alarm")
    await target.coordinator.async_ici_set_sleep_timer(
        mac,
        minutes * 60,
        {
            "morningLight": alarm["morning_light"],
            "tone": alarm["tone"],
            "volume": alarm["volume"],
        }
        # An empty alarm gets the defaults of the schema, so it is an alarm too.
        if alarm
        else None,
        call.data["one_time_alarm"],
    )


async def _async_set_bedtime_schedule(call: ServiceCall) -> ServiceResponse:
    """Create a bedtime schedule, or change the one with the given ID."""
    target = _resolve(call, "tb_", "tonieboxes")
    payload = {
        api_key: call.data[key]
        for key, api_key in _SCHEDULE_FIELDS.items()
        if key in call.data
    }
    # An empty id (e.g. from a template) must fail and not add a schedule.
    if "schedule_id" in call.data:
        request = target.client.patch_bedtime_schedule(
            target.hh_id, target.item_id, call.data["schedule_id"], payload
        )
    else:
        request = target.client.create_bedtime_schedule(
            target.hh_id, target.item_id, payload
        )
    return await target.async_run(request) or {}


# ── Registration ──────────────────────────────────────────────────────────────


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register all Toniebox actions."""
    _setup_creative_tonie_services(hass)
    _setup_toniebox_services(hass)
    _setup_account_services(hass)


def _setup_creative_tonie_services(hass: HomeAssistant) -> None:
    """Register the actions that need a Creative Tonie."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_CLEAR_CHAPTERS,
        _creative_tonie_action(
            lambda t, call: t.async_run(t.client.clear_chapters(t.hh_id, t.item_id))
        ),
        schema=probatio.Schema({probatio.Required(ATTR_ENTITY_ID): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SORT_CHAPTERS,
        _creative_tonie_action(
            lambda t, call: t.async_run(
                t.client.sort_chapters(t.hh_id, t.item_id, call.data["sort_by"])
            )
        ),
        schema=probatio.Schema(
            {
                probatio.Required(ATTR_ENTITY_ID): cv.string,
                probatio.Optional("sort_by", default=SORT_BY_TITLE): probatio.In(
                    SORT_OPTIONS
                ),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_CHAPTER,
        _creative_tonie_action(
            lambda t, call: t.async_run(
                t.client.remove_chapter(t.hh_id, t.item_id, call.data["chapter_id"])
            )
        ),
        schema=probatio.Schema(
            {
                probatio.Required(ATTR_ENTITY_ID): cv.string,
                probatio.Required("chapter_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_MOVE_CHAPTER,
        _creative_tonie_action(
            lambda t, call: t.async_run(
                t.client.move_chapter(
                    t.hh_id, t.item_id, call.data["chapter_id"], call.data["direction"]
                )
            )
        ),
        schema=probatio.Schema(
            {
                probatio.Required(ATTR_ENTITY_ID): cv.string,
                probatio.Required("chapter_id"): cv.string,
                probatio.Optional("direction", default="up"): probatio.In(
                    ["up", "down"]
                ),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "rename_tonie",
        _creative_tonie_action(
            lambda t, call: t.async_run(
                t.client.patch_creative_tonie(
                    t.hh_id, t.item_id, {"name": call.data["name"]}
                )
            )
        ),
        schema=probatio.Schema(
            {
                probatio.Required(ATTR_ENTITY_ID): cv.string,
                probatio.Required("name"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "redeem_content_token",
        _creative_tonie_action(
            lambda t, call: t.async_run(
                t.client.redeem_token_to_creative_tonie(
                    t.hh_id, t.item_id, call.data["token"]
                )
            )
        ),
        schema=probatio.Schema(
            {
                probatio.Required(ATTR_ENTITY_ID): cv.string,
                probatio.Required("token"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "apply_tune",
        _creative_tonie_action(
            lambda t, call: t.async_run(
                t.client.put_tonie_tune(t.hh_id, t.item_id, call.data["tune_id"])
            )
        ),
        schema=probatio.Schema(
            {
                probatio.Required(ATTR_ENTITY_ID): cv.string,
                probatio.Required("tune_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "remove_tune",
        _creative_tonie_action(
            lambda t, call: t.async_run(t.client.delete_tonie_tune(t.hh_id, t.item_id))
        ),
        schema=probatio.Schema({probatio.Required(ATTR_ENTITY_ID): cv.string}),
    )
    # Admin-only: the action reads an arbitrary path on the host and sends it
    # to the Tonie Cloud, so non-admin users must not be able to call it.
    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_UPLOAD_AUDIO,
        _creative_tonie_action(_async_upload_audio),
        schema=probatio.Schema(
            {
                probatio.Required(ATTR_ENTITY_ID): cv.string,
                probatio.Required("file_path"): cv.string,
                probatio.Optional("title", default=""): cv.string,
            }
        ),
    )


def _setup_toniebox_services(hass: HomeAssistant) -> None:
    """Register the actions that need a Toniebox."""
    hass.services.async_register(
        DOMAIN,
        "rename_toniebox",
        _toniebox_action(
            lambda t, call: t.async_run(
                t.client.patch_toniebox(t.hh_id, t.item_id, {"name": call.data["name"]})
            )
        ),
        schema=probatio.Schema(
            {
                probatio.Required(ATTR_ENTITY_ID): cv.string,
                probatio.Required("name"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "sleeptimer",
        _toniebox_action(_async_sleep_timer),
        schema=SLEEP_TIMER_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        "set_bedtime_schedule",
        _async_set_bedtime_schedule,
        schema=SET_BEDTIME_SCHEDULE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        "delete_bedtime_schedule",
        _toniebox_action(
            lambda t, call: t.async_run(
                t.client.delete_bedtime_schedule(
                    t.hh_id, t.item_id, call.data["schedule_id"]
                )
            )
        ),
        schema=probatio.Schema(
            {
                probatio.Required(ATTR_ENTITY_ID): cv.string,
                probatio.Required("schedule_id"): cv.string,
            }
        ),
    )


def _setup_account_services(hass: HomeAssistant) -> None:
    """Register the actions that concern the whole account."""
    hass.services.async_register(
        DOMAIN,
        "redeem_voucher",
        _account_action(lambda client, call: client.redeem_voucher(call.data["code"])),
        schema=probatio.Schema({probatio.Required("code"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        "dismiss_all_notifications",
        _account_action(lambda client, call: client.delete_all_notifications()),
        schema=probatio.Schema({}),
    )
    hass.services.async_register(
        DOMAIN,
        "accept_invitation",
        _account_action(
            lambda client, call: client.accept_invitation(call.data["invitation_id"])
        ),
        schema=probatio.Schema({probatio.Required("invitation_id"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        "decline_invitation",
        _account_action(
            lambda client, call: client.delete_invitation(call.data["invitation_id"])
        ),
        schema=probatio.Schema({probatio.Required("invitation_id"): cv.string}),
    )
