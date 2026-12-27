"""Values of the entities, and entities that come and go with the account."""

from __future__ import annotations

import asyncio
import copy
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import aiohttp
from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    EntityCategory,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.toniebox.const import DOMAIN, STALE_DEVICE_POLLS, UPDATE_INTERVAL_MINUTES
from custom_components.toniebox.tonie_client import TonieCloudAuthError, TonieCloudConnectionError

from . import conftest
from .conftest import CONTENT_ID, CT_ID, HH_ID, MAC_TNG, TB_CLASSIC, TB_TNG

from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    mock_restore_cache,
)

MAC = MAC_TNG.upper()


@pytest.fixture(autouse=True)
def all_entities(entity_registry_enabled_by_default: None) -> None:
    """Also create the entities that are disabled by default."""


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _poll(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(minutes=UPDATE_INTERVAL_MINUTES))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _boxes(mock_client: MagicMock, **changes: object) -> list[dict]:
    """Let the cloud answer with changed settings of the Toniebox 2."""
    boxes = copy.deepcopy(conftest.TONIEBOXES)
    boxes[0].update(changes)
    mock_client.get_tonieboxes.side_effect = lambda hh: copy.deepcopy(boxes)
    return boxes


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


# ── Values ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("changes", "entity_id", "expected"),
    [
        ({"lastSeen": "2026-12-14T08:00:00Z"}, "sensor.kinderzimmer_last_seen", "2026-12-14T08:00:00+00:00"),
        ({"lastSeen": "2026-12-14T08:00:00"}, "sensor.kinderzimmer_last_seen", "2026-12-14T08:00:00+00:00"),
        ({"lastSeen": None}, "sensor.kinderzimmer_last_seen", STATE_UNKNOWN),
        ({"registeredAt": "nonsense"}, "sensor.kinderzimmer_registered_at", STATE_UNKNOWN),
        ({"settingsApplied": True}, "sensor.kinderzimmer_settings_applied", "yes"),
        ({"settingsApplied": False}, "sensor.kinderzimmer_settings_applied", "no"),
        ({"settingsApplied": None}, "sensor.kinderzimmer_settings_applied", STATE_UNKNOWN),
        ({"ledLevel": "on"}, "binary_sensor.kinderzimmer_led_active", STATE_ON),
        ({"ledLevel": "off"}, "binary_sensor.kinderzimmer_led_active", STATE_OFF),
        ({"ledLevel": None, "lightringBrightness": 10}, "binary_sensor.kinderzimmer_led_active", STATE_ON),
        ({"ledLevel": None, "lightringBrightness": 0}, "binary_sensor.kinderzimmer_led_active", STATE_OFF),
        ({"ledLevel": None, "lightringBrightness": None}, "binary_sensor.kinderzimmer_led_active", STATE_UNKNOWN),
        ({"skippingDirection": None}, "select.kinderzimmer_ear_direction_for_skipping", "right"),
        ({"skippingDirection": "left"}, "select.kinderzimmer_ear_direction_for_skipping", "left"),
        ({"skippingDirection": "up"}, "select.kinderzimmer_ear_direction_for_skipping", STATE_UNKNOWN),
        ({"skippingEnabled": None}, "switch.kinderzimmer_skip_with_ear_press", STATE_ON),
        ({"maxVolume": None}, "number.kinderzimmer_max_box_volume", STATE_UNAVAILABLE),
        ({"firmwareVersion": None}, "sensor.kinderzimmer_firmware", STATE_UNKNOWN),
        ({"onlineState": "offline"}, "binary_sensor.kinderzimmer_online", STATE_OFF),
    ],
)
async def test_box_values(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    changes: dict,
    entity_id: str,
    expected: str,
) -> None:
    """Settings the cloud leaves out or sends in another form."""
    _boxes(mock_client, **changes)
    await _setup(hass, config_entry)
    assert _state(hass, entity_id) == expected


@pytest.mark.parametrize(
    ("last_seen", "expected"),
    [
        ("2026-12-14T07:45:00Z", STATE_ON),
        ("2026-12-14T07:45:00", STATE_ON),
        ("2026-12-14T07:25:00Z", STATE_OFF),
        ("nonsense", STATE_OFF),
        (None, STATE_OFF),
    ],
)
async def test_online_without_ici(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    freezer: FrozenDateTimeFactory,
    last_seen: str | None,
    expected: str,
) -> None:
    """A classic box counts as online for 30 minutes after its last contact."""
    freezer.move_to("2026-12-14T08:00:00+00:00")
    _boxes(mock_client, onlineState="unsupported", lastSeen=last_seen)
    await _setup(hass, config_entry)
    assert _state(hass, "binary_sensor.kinderzimmer_online") == expected


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("de-de", "de"),
        ("en-US", "en-us"),
        ("en-gb", "en"),
        ("it-it", STATE_UNKNOWN),
        (None, STATE_UNAVAILABLE),
    ],
)
async def test_content_tonie_language(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    language: str | None,
    expected: str,
) -> None:
    """The language tag of the cloud is mapped to an option, never guessed."""
    node = {**conftest.CONTENT_TONIES[0], "languageName": language}
    mock_client.graphql_query.side_effect = lambda query, variables: (
        {"data": {"myContentTonies": {"edges": [{"node": node}]}}}
        if "myContentTonies" in query
        else conftest.graphql_response(query)
    )
    await _setup(hass, config_entry)
    assert _state(hass, "select.schlummerjaguar_box_language") == expected


async def test_ici_values(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Battery, headphones and sleep timer follow the live data."""
    push = init_integration.runtime_data._on_ici_message
    assert _state(hass, "sensor.kinderzimmer_audio_output") == STATE_UNKNOWN
    assert _state(hass, "binary_sensor.kinderzimmer_headphones_connected") == STATE_OFF
    assert _state(hass, "binary_sensor.kinderzimmer_charging") == STATE_UNKNOWN

    push(MAC, "metrics/headphones", {"connected": []})
    assert _state(hass, "sensor.kinderzimmer_audio_output") == "speaker"
    push(MAC, "metrics/headphones", {"connected": [{"battery": 60, "color": "red"}]})
    assert _state(hass, "sensor.kinderzimmer_audio_output") == "bluetooth"
    assert _state(hass, "binary_sensor.kinderzimmer_headphones_connected") == STATE_ON
    assert _state(hass, "sensor.kinderzimmer_headphones_headphones_battery") == "60"
    push(MAC, "metrics/headphones", {"connected": [{"type": "wired"}]})
    assert _state(hass, "sensor.kinderzimmer_audio_output") == "wired"

    push(MAC, "metrics/battery", {"percent": 81, "raw": 4000, "status": "charging"})
    assert _state(hass, "binary_sensor.kinderzimmer_charging") == STATE_ON
    push(MAC, "metrics/battery", {"percent": None, "raw": None})
    # Offline: no current value, but the last one stays visible.
    assert _state(hass, "sensor.kinderzimmer_current_battery") == STATE_UNKNOWN
    last = hass.states.get("sensor.kinderzimmer_last_battery")
    assert last.state == "81"
    assert last.attributes["raw"] == 4000

    push(MAC, "app-reply/bedtime-state", {"stl": {"state": "on", "duration": 600, "until": 1797235200}})
    timer = hass.states.get("binary_sensor.kinderzimmer_sleep_timer_active")
    assert timer.state == STATE_ON
    assert timer.attributes["sleep_until"] == "2026-12-14T08:00:00+00:00"
    push(MAC, "unknown/topic", {"x": 1})


async def test_restored_values(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
) -> None:
    """After a restart the last values are shown until ICI sends new ones."""
    mock_restore_cache(
        hass,
        [
            State(
                "sensor.kinderzimmer_current_battery",
                "77",
                {"raw": 3900, "status": "discharging", "friendly_name": "Alter Name", "custom": 1},
            ),
            State("sensor.kinderzimmer_current_battery_status", "discharging"),
            State("sensor.kinderzimmer_last_battery", "broken"),
            State("sensor.kinderzimmer_last_battery_status", STATE_UNAVAILABLE),
        ],
    )
    await _setup(hass, config_entry)
    battery = hass.states.get("sensor.kinderzimmer_current_battery")
    assert battery.state == "77"
    assert battery.attributes["raw"] == 3900
    assert battery.attributes["status"] == "discharging"
    # Only the sensor's own attributes come back, not what Home Assistant added.
    assert battery.attributes["friendly_name"] == "Kinderzimmer Current Battery"
    assert "custom" not in battery.attributes
    assert _state(hass, "sensor.kinderzimmer_current_battery_status") == "discharging"
    assert _state(hass, "sensor.kinderzimmer_last_battery") == STATE_UNKNOWN
    assert _state(hass, "sensor.kinderzimmer_last_battery_status") == STATE_UNKNOWN

    config_entry.runtime_data._on_ici_message(MAC, "metrics/battery", {"percent": 30, "raw": 1})
    battery = hass.states.get("sensor.kinderzimmer_current_battery")
    assert battery.state == "30"
    assert battery.attributes["raw"] == 1


async def test_new_tonie_forgets_the_old_one(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """The title of the previous Tonie is not shown for the next one."""
    _boxes(mock_client, placement=None)
    assert _state(hass, "sensor.kinderzimmer_current_figure") == "Kreativ-Hase"
    # The details of the new Tonie are not there yet.
    mock_client.get_households.side_effect = TonieCloudConnectionError("slow")
    push = init_integration.runtime_data._on_ici_message
    push(MAC, "playback/state", {"tonie": CONTENT_ID, "chapter": 0})
    init_integration.runtime_data.last_update_success = True
    init_integration.runtime_data.async_update_listeners()
    figure = hass.states.get("sensor.kinderzimmer_current_figure")
    assert figure.state == "Schlummerjaguar"
    assert figure.attributes["content_title"] is None
    assert hass.states.get("media_player.kinderzimmer").attributes["media_title"] == "Teil 1"


async def test_chapter_change_does_not_poll(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Only a new Tonie is worth a poll, not every chapter of it."""
    _boxes(mock_client, placement=None)
    mock_client.get_playback_info.return_value = {}
    push = init_integration.runtime_data._on_ici_message
    polls = mock_client.get_households.await_count
    push(MAC, "playback/state", {"tonie": CONTENT_ID, "chapter": 0})
    await hass.async_block_till_done()
    assert mock_client.get_households.await_count == polls + 1
    push(MAC, "playback/state", {"tonie": CONTENT_ID, "chapter": 1})
    push(MAC, "playback/state", None)
    await hass.async_block_till_done()
    assert mock_client.get_households.await_count == polls + 1


async def test_push_during_poll_is_kept(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """A live value that arrives while a poll is running is not overwritten."""
    coordinator = init_integration.runtime_data
    release = asyncio.Event()

    async def slow(hh_id: str) -> list:
        await release.wait()
        return []

    mock_client.get_children.side_effect = slow
    poll = hass.async_create_task(coordinator.async_refresh())
    for _ in range(5):
        await asyncio.sleep(0)
    coordinator._on_ici_message(MAC, "metrics/battery", {"percent": 12})
    release.set()
    await poll
    assert _state(hass, "sensor.kinderzimmer_current_battery") == "12"


# ── Players ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("service", ["media_next_track", "media_previous_track"])
async def test_skip_without_known_chapter(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_ici: MagicMock, service: str
) -> None:
    """Skipping needs the current chapter and says so if it is missing."""
    player = {ATTR_ENTITY_ID: "media_player.kinderzimmer"}
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call("media_player", service, player, blocking=True)
    assert err.value.translation_key == "chapter_unknown"
    mock_ici.publish_command.assert_not_awaited()


async def test_previous_in_first_chapter(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_ici: MagicMock
) -> None:
    """There is nothing before the first chapter."""
    init_integration.runtime_data._on_ici_message(
        MAC, "playback/state", {"tonie": CT_ID, "chapter": 0}
    )
    await hass.services.async_call(
        "media_player", "media_previous_track",
        {ATTR_ENTITY_ID: "media_player.kinderzimmer"}, blocking=True,
    )
    mock_ici.publish_command.assert_not_awaited()


async def test_creative_tonie_player_states(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The player tells whether the Tonie is empty or being converted."""
    player = "media_player.kreativ_hase"
    assert _state(hass, player) == "on"
    tonies = copy.deepcopy(conftest.CREATIVE_TONIES)
    mock_client.get_creative_tonies.side_effect = lambda hh: copy.deepcopy(tonies)
    tonies[0]["transcoding"] = True
    await _poll(hass, freezer)
    assert _state(hass, player) == "buffering"
    assert _state(hass, "sensor.kreativ_hase_transcoding") == "active"
    tonies[0].update(transcoding=False, chapters=[], secondsRemaining=None)
    await _poll(hass, freezer)
    assert _state(hass, player) == "idle"
    assert hass.states.get(player).attributes["media_title"] == "No chapters"
    assert _state(hass, "sensor.kreativ_hase_free_time") == STATE_UNKNOWN


# ── Settings ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("domain", "service", "entity_id", "data", "method", "during"),
    [
        ("switch", "turn_on", "switch.schlummerjaguar_lock_to_household", {}, "patch_content_tonie", "on"),
        ("switch", "turn_off", "switch.tonie_disc_lock_to_household", {}, "patch_disc", "off"),
        ("select", "select_option", "select.schlummerjaguar_box_language", {"option": "fr"}, "patch_content_tonie", "fr"),
        ("select", "select_option", "select.wohnzimmer_led_brightness", {"option": "off"}, "patch_toniebox", "off"),
        ("number", "set_value", "number.kinderzimmer_max_box_volume", {"value": 25}, "patch_toniebox", "25.0"),
    ],
)
async def test_new_value_is_shown_and_reverted(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    domain: str,
    service: str,
    entity_id: str,
    data: dict,
    method: str,
    during: str,
) -> None:
    """The new value shows at once, the old one again if the cloud refuses."""
    before = _state(hass, entity_id)
    assert before != during
    seen: list[str] = []

    async def refuse(*args: object) -> None:
        seen.append(_state(hass, entity_id))
        raise aiohttp.ClientResponseError(MagicMock(), (), status=500)

    getattr(mock_client, method).side_effect = refuse
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            domain, service, {ATTR_ENTITY_ID: entity_id, **data}, blocking=True
        )
    assert err.value.translation_key == "cloud_request_failed"
    assert seen == [during]
    assert _state(hass, entity_id) == before


async def test_invitations(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The id an invitation is answered with can be read from the sensor."""
    mock_client.get_invitations.side_effect = None
    mock_client.get_invitations.return_value = [{"id": "inv1"}]
    await _poll(hass, freezer)
    state = hass.states.get("sensor.familie_pending_invitations")
    assert state.state == "1"
    assert state.attributes["invitations"] == [{"id": "inv1"}]


async def test_categories(
    hass: HomeAssistant, init_integration: MockConfigEntry, entity_registry: er.EntityRegistry
) -> None:
    """Settings and background values stay off the generated dashboards."""
    categories = {
        entry.entity_id: entry.entity_category
        for entry in er.async_entries_for_config_entry(entity_registry, init_integration.entry_id)
    }
    assert categories["number.kinderzimmer_max_box_volume"] is EntityCategory.CONFIG
    assert categories["sensor.kinderzimmer_firmware"] is EntityCategory.DIAGNOSTIC
    for entity_id in (
        "media_player.kinderzimmer",
        "sensor.kinderzimmer_current_figure",
        "sensor.kinderzimmer_next_alarm",
        "switch.kinderzimmer_schule",
        "binary_sensor.schlummerjaguar_currently_active",
    ):
        assert categories[entity_id] is None, entity_id


# ── Items that come and go ────────────────────────────────────────────────────


async def test_everything_added_later(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    freezer: FrozenDateTimeFactory,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
) -> None:
    """A new account fills up without a reload, with the same entities."""
    mock_client.get_tonieboxes.side_effect = lambda hh: []
    mock_client.get_creative_tonies.side_effect = lambda hh: []
    mock_client.graphql_query.side_effect = lambda query, variables: {
        "data": {"myContentTonies" if "myContentTonies" in query else "myDiscs": {"edges": []}}
    }
    mock_client.get_households.side_effect = lambda: []
    await _setup(hass, config_entry)
    assert not hass.states.async_all(DOMAIN)
    mock_ici.connect.assert_not_awaited()

    mock_client.get_households.side_effect = lambda: copy.deepcopy(conftest.HOUSEHOLDS)
    mock_client.get_tonieboxes.side_effect = lambda hh: copy.deepcopy(conftest.TONIEBOXES)
    mock_client.get_creative_tonies.side_effect = lambda hh: copy.deepcopy(conftest.CREATIVE_TONIES)
    mock_client.graphql_query.side_effect = conftest.graphql_response
    await _poll(hass, freezer)
    unique_ids = {
        entry.unique_id
        for entry in er.async_entries_for_config_entry(entity_registry, config_entry.entry_id)
    }
    assert len(unique_ids) >= 100
    for entity_id in (
        "sensor.familie_tonieboxes", "media_player.kinderzimmer", "image.kinderzimmer_image",
        "number.kinderzimmer_max_box_volume", "select.kinderzimmer_ear_direction_for_skipping",
        "switch.kinderzimmer_schule", "button.kreativ_hase_sort_by_title",
        "binary_sensor.kinderzimmer_online", "switch.tonie_disc_lock_to_household",
    ):
        assert hass.states.get(entity_id) is not None, entity_id
    # The live connection starts with the first Toniebox 2.
    mock_ici.connect.assert_awaited_once_with(
        "user-uuid", "token-1", [{"name": "Kinderzimmer", "mac": MAC}]
    )
    # Every device hangs on the household, the headphones on their box.
    def device(identifier: str) -> dr.DeviceEntry:
        found = device_registry.async_get_device_by_identifier(
            (DOMAIN, identifier), config_entry.entry_id
        )
        assert found is not None, identifier
        return found

    household = device(f"hh_{HH_ID}")
    for identifier in (f"tb_{TB_TNG}", f"tb_{TB_CLASSIC}", f"ct_{CT_ID}", f"content_{CONTENT_ID}", "disc_disc1"):
        assert device(identifier).via_device_id == household.id
    assert device(f"tb_{TB_TNG}_headphones").via_device_id == device(f"tb_{TB_TNG}").id


async def test_box_missing_for_one_poll(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A box that the cloud forgets once is unavailable, and back without a trace."""
    before = {state.entity_id: state.state for state in hass.states.async_all()}
    boxes = _boxes(mock_client)
    tng = boxes.pop(0)
    await _poll(hass, freezer)
    assert _state(hass, "media_player.kinderzimmer") == STATE_UNAVAILABLE
    assert _state(hass, "switch.kinderzimmer_schule") == STATE_UNAVAILABLE

    boxes.insert(0, tng)
    await _poll(hass, freezer)
    after = {state.entity_id: state.state for state in hass.states.async_all()}
    assert after.keys() == before.keys()
    for entity_id, state in after.items():
        assert (state == STATE_UNAVAILABLE) == (before[entity_id] == STATE_UNAVAILABLE), entity_id
    # Without the slow callback warnings of asyncio
    records = [r for r in caplog.records if r.name != "asyncio"]
    assert not [r for r in records if r.levelname in ("ERROR", "WARNING")]


async def test_box_leaves_and_returns(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    freezer: FrozenDateTimeFactory,
    device_registry: dr.DeviceRegistry,
) -> None:
    """A box that was removed from the account gets all its entities back."""
    entry_id = init_integration.entry_id
    boxes = _boxes(mock_client)
    tng = boxes.pop(0)
    for _ in range(STALE_DEVICE_POLLS):
        await _poll(hass, freezer)
    for identifier in (f"tb_{TB_TNG}", f"tb_{TB_TNG}_headphones"):
        assert device_registry.async_get_device_by_identifier((DOMAIN, identifier), entry_id) is None
    assert hass.states.get("media_player.kinderzimmer") is None
    assert hass.states.get("switch.kinderzimmer_schule") is None
    mock_ici.update_boxes.assert_called_with([])

    boxes.insert(0, tng)
    await _poll(hass, freezer)
    assert hass.states.get("media_player.kinderzimmer") is not None
    assert hass.states.get("switch.kinderzimmer_schule") is not None
    mock_ici.update_boxes.assert_called_with([{"name": "Kinderzimmer", "mac": MAC}])


async def test_schedules_come_and_go(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A schedule made in the Tonies app gets a switch, a deleted one is unavailable."""
    schedules = [{"id": "sched2", "name": "Ferien", "enabled": False}, {"name": "no id"}, "junk"]
    mock_client.get_bedtime_schedules.side_effect = lambda hh, tb: copy.deepcopy(schedules)
    await _poll(hass, freezer)
    assert _state(hass, "switch.kinderzimmer_ferien") == STATE_OFF
    assert _state(hass, "switch.kinderzimmer_schule") == STATE_UNAVAILABLE
    schedules[0]["name"] = "Sommerferien"
    await _poll(hass, freezer)
    assert (
        hass.states.get("switch.kinderzimmer_ferien").attributes["friendly_name"]
        == "Kinderzimmer Sommerferien"
    )


async def test_device_follows_the_cloud(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
    device_registry: dr.DeviceRegistry,
) -> None:
    """A new name and firmware reach the device without a restart."""
    _boxes(mock_client, name="Spielzimmer", firmwareVersion="2.6.0")
    await _poll(hass, freezer)
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"tb_{TB_TNG}"), init_integration.entry_id
    )
    assert device.name == "Spielzimmer"
    assert device.sw_version == "2.6.0"


async def test_failed_source_is_unavailable_and_recovers(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """One failing request only affects its own entities, and live values survive."""
    init_integration.runtime_data._on_ici_message(MAC, "metrics/battery", {"percent": 64})
    mock_client.get_tonieboxes.side_effect = TonieCloudConnectionError("HTTP 502")
    await _poll(hass, freezer)
    assert _state(hass, "sensor.kinderzimmer_current_battery") == STATE_UNAVAILABLE
    assert _state(hass, "sensor.familie_tonieboxes") == STATE_UNAVAILABLE
    assert _state(hass, "media_player.kreativ_hase") == "on"
    assert _state(hass, "sensor.familie_creative_tonies") == "1"
    _boxes(mock_client)
    await _poll(hass, freezer)
    assert _state(hass, "sensor.kinderzimmer_current_battery") == "64"
    assert _state(hass, "sensor.familie_tonieboxes") == "2"


async def test_login_rejected_in_side_request(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A rejected login asks for the password, whichever request notices it."""
    mock_client.get_children = AsyncMock(side_effect=TonieCloudAuthError("invalid_grant"))
    await _poll(hass, freezer)
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]
