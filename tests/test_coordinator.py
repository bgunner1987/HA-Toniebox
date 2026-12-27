"""Coordinator: cloud data shapes, partial failures, ICI pushes, shuffle on swap."""

from __future__ import annotations

import asyncio
import copy
from datetime import timedelta
import logging
from unittest.mock import AsyncMock, MagicMock

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from custom_components.toniebox.const import DOMAIN, STALE_DEVICE_POLLS, UPDATE_INTERVAL_MINUTES
from custom_components.toniebox.coordinator import TonieboxDataUpdateCoordinator
from custom_components.toniebox.tonie_client import (
    TonieCloudAuthError,
    TonieCloudConnectionError,
)

from . import conftest
from .conftest import CONTENT_ID, CT_ID, DISC_ID, HH_ID, MAC_TNG, TB_CLASSIC, TB_TNG

from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

MAC = MAC_TNG.upper()


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> TonieboxDataUpdateCoordinator:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry.runtime_data


async def _poll(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(minutes=UPDATE_INTERVAL_MINUTES))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _box(coordinator: TonieboxDataUpdateCoordinator, tb_id: str = TB_TNG) -> dict:
    return coordinator.data["households"][HH_ID]["tonieboxes"][tb_id]


async def test_ici_pushes(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Real-time values update the box and its entities without a poll."""
    coordinator = init_integration.runtime_data
    push = coordinator._on_ici_message

    push(MAC, "metrics/battery", {"percent": 81, "raw": 4000, "status": "charging"})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.kinderzimmer_current_battery").state == "81"
    push(MAC, "metrics/battery", {"percent": None, "raw": None})  # box went offline
    assert _box(coordinator)["last_battery"]["percent"] == 81

    push(MAC, "online-state", {"onlineState": "connected"})
    assert _box(coordinator)["last_online_at"] is not None
    push(MAC, "online-state", {})  # ignored
    push(MAC, "metrics/headphones", {"speaker": {"output": "headphones"}, "connected": [{"battery": 50}]})
    assert _box(coordinator)["headphones"]["output"] == "headphones"
    push(MAC, "settings-applied", {})
    push(MAC, "volume/state", {"level": 6, "hardwarePercentage": 40})
    await hass.async_block_till_done()
    assert hass.states.get("media_player.kinderzimmer").attributes["volume_level"] == 0.4
    push(MAC, "app-reply/bedtime-state", {"stl": {"state": "on", "duration": 600, "until": 1}})
    assert _box(coordinator)["sleep_timer"]["state"] == "on"
    push(MAC, "app-reply/bedtime-state", None)
    assert _box(coordinator)["sleep_timer"] == {}

    # Placement: string id, dict id, flat id, removal. REST knows no
    # placement, so the follow-up refresh keeps the one ICI reported.
    boxes = copy.deepcopy(conftest.TONIEBOXES)
    boxes[0]["placement"] = None
    mock_client.get_tonieboxes.side_effect = lambda hh: copy.deepcopy(boxes)
    polls = mock_client.get_households.await_count
    push(MAC, "playback/state", {"tonie": CONTENT_ID, "paused": False, "chapter": 0,
                                 "chapterDuration": 300, "chapterUntilMs": 1})
    # ICI only sends the id; name and cover come from the known Tonies.
    assert _box(coordinator)["placement"]["tonie"]["name"] == "Schlummerjaguar"
    await hass.async_block_till_done()
    assert mock_client.get_households.await_count == polls + 1  # follow-up refresh
    push(MAC, "playback/state", {"tonie": {"id": CT_ID}, "paused": True, "chapterPositionMs": 9000,
                                 "chapterDuration": 5})
    assert _box(coordinator)["playback_state"]["position"] == 5.0
    push(MAC, "playback/state", {"tonieId": DISC_ID})
    assert _box(coordinator)["placement"]["tonie"]["id"] == DISC_ID
    push(MAC, "playback/state", {"tonie": {}})
    assert _box(coordinator)["placement"] == {}
    push(MAC, "playback/state", None)
    assert _box(coordinator)["playback_state"] == {}

    # Unknown MAC / unknown box are ignored.
    push("00:00:00:00:00:00", "metrics/battery", {"percent": 1})
    coordinator._mac_to_tb["11:11:11:11:11:11"] = (HH_ID, "gone")
    push("11:11:11:11:11:11", "metrics/battery", {"percent": 1})
    await hass.async_block_till_done()


async def test_ici_state_survives_poll(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Values that only ICI delivers are kept across REST polls."""
    coordinator = init_integration.runtime_data
    coordinator._on_ici_message(MAC, "metrics/battery", {"percent": 55})
    coordinator._on_ici_message(MAC, "online-state", {"onlineState": "offline"})
    boxes = copy.deepcopy(conftest.TONIEBOXES)
    boxes[0]["onlineState"] = None
    boxes[0]["placement"] = None
    mock_client.get_tonieboxes.side_effect = lambda hh: copy.deepcopy(boxes)
    await _poll(hass, freezer)
    assert _box(coordinator)["battery"]["percent"] == 55
    assert _box(coordinator)["online_state"] == "offline"
    assert _box(coordinator)["placement"]["tonie"]["id"] == CT_ID


@pytest.mark.parametrize(
    ("enabled", "chapters", "shuffled"),
    [(True, 2, True), (False, 2, False), (True, 1, False)],
)
async def test_shuffle_on_swap(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    enabled: bool,
    chapters: int,
    shuffled: bool,
) -> None:
    """A displaced Creative Tonie gets its chapters shuffled if enabled."""
    tonies = copy.deepcopy(conftest.CREATIVE_TONIES)
    tonies[0]["chapters"] = tonies[0]["chapters"][:chapters]
    mock_client.get_creative_tonies.side_effect = lambda hh: copy.deepcopy(tonies)
    coordinator = await _setup(hass, config_entry)
    await coordinator.async_set_shuffle_enabled(CT_ID, enabled)

    # ct1 is on the box (from the first poll); now a different Tonie arrives.
    coordinator._on_ici_message(MAC, "playback/state", {"tonie": CONTENT_ID})
    await hass.async_block_till_done()
    if shuffled:
        mock_client.sort_chapters.assert_awaited_once_with(HH_ID, CT_ID, "random")
    else:
        mock_client.sort_chapters.assert_not_awaited()
    # Lifting a Tonie off never shuffles; neither does putting the same one back.
    coordinator._on_ici_message(MAC, "playback/state", None)
    coordinator._on_ici_message(MAC, "playback/state", {"tonie": CT_ID})
    coordinator._on_ici_message(MAC, "playback/state", {"tonie": CT_ID})
    await hass.async_block_till_done()
    assert mock_client.sort_chapters.await_count == (1 if shuffled else 0)


@pytest.mark.parametrize("next_tonie", [CONTENT_ID, CT_ID])
async def test_shuffle_when_box_is_empty_in_between(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    next_tonie: str,
) -> None:
    """Swapping two figures: the box reports "empty" before the new one."""
    coordinator = init_integration.runtime_data
    await coordinator.async_set_shuffle_enabled(CT_ID, True)
    polls = mock_client.get_households.await_count
    coordinator._on_ici_message(MAC, "playback/state", None)
    await hass.async_block_till_done()
    coordinator._on_ici_message(MAC, "playback/state", {"tonie": next_tonie})
    await hass.async_block_till_done()
    assert mock_client.sort_chapters.await_count == (next_tonie != CT_ID)
    # Removing the figure dropped its details, so they are fetched again.
    assert mock_client.get_households.await_count > polls


async def test_shuffle_state_persisted(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    hass_storage: dict,
) -> None:
    """The local switch state is loaded from storage."""
    hass_storage[f"toniebox_shuffle_{config_entry.entry_id}"] = {
        "version": 1, "key": "x", "data": {"shuffleEnabled": {CT_ID: True}},
    }
    coordinator = await _setup(hass, config_entry)
    assert coordinator.is_shuffle_enabled(CT_ID)
    assert hass.states.get("switch.kreativ_hase_shuffle_on_swap").state == "on"


async def test_shuffle_failure_is_logged(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failing auto-shuffle is a warning, nothing more."""
    coordinator = init_integration.runtime_data
    await coordinator.async_set_shuffle_enabled(CT_ID, True)
    mock_client.sort_chapters.side_effect = TonieCloudConnectionError("HTTP 503")
    coordinator._on_ici_message(MAC, "playback/state", {"tonie": CONTENT_ID})
    await hass.async_block_till_done()
    assert "Auto-shuffle failed" in caplog.text
    # The re-check before shuffling: gone or disabled → nothing happens.
    await coordinator._async_shuffle_on_swap(HH_ID, "unknown")
    await coordinator.async_set_shuffle_enabled(CT_ID, False)
    await coordinator._async_shuffle_on_swap(HH_ID, CT_ID)
    assert mock_client.sort_chapters.await_count == 1


async def test_cloud_data_variants(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
) -> None:
    """Typed items in the Creative Tonie list, paging and placement fallbacks."""
    tonies = copy.deepcopy(conftest.CREATIVE_TONIES) + [
        {"id": "d9", "type": "disc", "name": "REST disc"},
        {"id": "c9", "tonieType": "Content", "name": "REST content",
         "chapters": [{"id": "x", "seconds": 10}, "junk"]},
        {"name": "no id"},
        "junk",
    ]
    mock_client.get_creative_tonies.side_effect = lambda hh: copy.deepcopy(tonies)
    pages = iter([
        {"data": {"myContentTonies": {"pageInfo": {"hasNextPage": True, "endCursor": "c1"},
                                      "edges": [{"node": copy.deepcopy(conftest.CONTENT_TONIES[0])}]}}},
        {"data": {"myContentTonies": {"pageInfo": {"hasNextPage": False},
                                      "edges": [{"node": {"id": "other", "householdId": "hh2"}}, "junk"]}}},
    ])

    async def graphql(query: str, variables: dict | None = None) -> dict:
        if "myContentTonies" in query:
            return next(pages)
        return {"errors": [{"message": "no discs"}]}

    mock_client.graphql_query.side_effect = graphql
    boxes = copy.deepcopy(conftest.TONIEBOXES)
    boxes[0]["placement"] = {"tonieId": "unknown-disc", "tonieName": None}
    boxes[1]["placement"] = {"tonie_id": "unknown-content"}
    boxes.append({"name": "no id"})
    mock_client.get_tonieboxes.side_effect = lambda hh: copy.deepcopy(boxes)

    async def playback(box_id: str, tonie_id: str) -> dict:
        if tonie_id == "unknown-disc":
            return {"type": "disc", "title": "Disc title", "coverUrl": "https://img/x.png"}
        raise TonieCloudConnectionError("no playback info")

    mock_client.get_playback_info.side_effect = playback
    mock_client.get_bedtime_schedules.side_effect = TonieCloudConnectionError("HTTP 500")
    mock_client.get_children.side_effect = TonieCloudConnectionError("HTTP 500")
    mock_client.get_memberships.side_effect = TonieCloudConnectionError("HTTP 500")
    mock_client.get_me.side_effect = TonieCloudConnectionError("HTTP 500")
    mock_client.get_notifications.side_effect = TonieCloudConnectionError("HTTP 500")
    mock_client.get_system_notifications.side_effect = TonieCloudConnectionError("HTTP 500")
    mock_client.get_invitations.side_effect = TonieCloudConnectionError("HTTP 500")
    mock_client.get_households.side_effect = None
    mock_client.get_households.return_value = conftest.HOUSEHOLDS + [{"name": "no id"}, "junk"]
    mock_client.get_box_item_previews.side_effect = TonieCloudConnectionError("HTTP 500")

    coordinator = await _setup(hass, config_entry)
    hh = coordinator.data["households"][HH_ID]
    assert set(hh["discs"]) == {"d9", "unknown-disc"}
    assert hh["discs"]["unknown-disc"]["name"] == "Disc title"
    assert set(hh["contenttonies"]) == {"c9", CONTENT_ID, "unknown-content"}
    assert hh["sources_ok"] == {
        "creativetonies": True, "contenttonies": True, "discs": False, "tonieboxes": True,
    }
    assert hh["tonieboxes"][TB_TNG]["bedtime_schedules"] == []
    assert hh["tonieboxes"][TB_CLASSIC]["placement"]["tonie"]["id"] == "unknown-content"
    assert coordinator.box_previews == {}


async def test_partial_failures_keep_entities(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Failing sub-requests neither fail the poll nor remove devices."""
    mock_client.get_creative_tonies.side_effect = TonieCloudConnectionError("HTTP 502")
    mock_client.graphql_query.side_effect = TonieCloudConnectionError("HTTP 502")
    mock_client.get_tonieboxes.side_effect = TonieCloudConnectionError("HTTP 502")
    await _poll(hass, freezer)
    coordinator = init_integration.runtime_data
    assert coordinator.last_update_success
    # An outdated count or setting is not shown as if it were current.
    assert hass.states.get("sensor.familie_tonieboxes").state == STATE_UNAVAILABLE
    assert hass.states.get("media_player.kinderzimmer").state == STATE_UNAVAILABLE
    # What the other requests deliver stays available.
    assert hass.states.get("sensor.familie_children").state == "1"
    assert device_registry.async_get_device_by_identifier(
        (DOMAIN, f"ct_{CT_ID}"), init_integration.entry_id
    )


async def test_failed_counts_are_unavailable(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A count whose request failed is not shown as 0."""
    counts = {
        "sensor.familie_children": ("get_children", "1"),
        "sensor.familie_members": ("get_memberships", "2"),
        "sensor.familie_notifications": ("get_notifications", "1"),
        "sensor.familie_pending_invitations": ("get_invitations", "0"),
    }
    for method, _ in counts.values():
        getattr(mock_client, method).side_effect = TonieCloudConnectionError("HTTP 502")
    mock_client.get_me.side_effect = TonieCloudConnectionError("HTTP 502")
    account = hass.states.get("sensor.familie_account").state
    await _poll(hass, freezer)
    for entity_id in counts:
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE, entity_id
    assert hass.states.get("sensor.familie_account").state == account

    for method, _ in counts.values():
        getattr(mock_client, method).side_effect = None
    await _poll(hass, freezer)
    for entity_id, (_, state) in counts.items():
        assert hass.states.get(entity_id).state == state, entity_id


async def test_bedtime_schedule_failure_keeps_previous(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A failing schedule request keeps the last known schedules."""
    mock_client.get_bedtime_schedules.side_effect = TonieCloudConnectionError("HTTP 500")
    await _poll(hass, freezer)
    assert _box(init_integration.runtime_data)["bedtime_schedules"][0]["id"] == "sched1"


async def test_stale_devices_removed(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
    device_registry: dr.DeviceRegistry,
) -> None:
    """A Tonie removed in the Tonies app disappears from Home Assistant."""
    entry_id = init_integration.entry_id
    assert device_registry.async_get_device_by_identifier((DOMAIN, f"ct_{CT_ID}"), entry_id)
    answer_with_tonie = mock_client.get_creative_tonies.side_effect
    identifier = (DOMAIN, f"ct_{CT_ID}")
    # Missing for a while is not enough, and the count starts over when it is back.
    mock_client.get_creative_tonies.side_effect = lambda hh: []
    for _ in range(STALE_DEVICE_POLLS - 1):
        await _poll(hass, freezer)
    assert device_registry.async_get_device_by_identifier(identifier, entry_id)
    mock_client.get_creative_tonies.side_effect = answer_with_tonie
    await _poll(hass, freezer)
    assert hass.states.get("media_player.kreativ_hase").state != STATE_UNAVAILABLE
    mock_client.get_creative_tonies.side_effect = lambda hh: []
    for _ in range(STALE_DEVICE_POLLS - 1):
        await _poll(hass, freezer)
    assert device_registry.async_get_device_by_identifier(identifier, entry_id)
    assert hass.states.get("media_player.kreativ_hase").state == STATE_UNAVAILABLE
    await _poll(hass, freezer)
    assert device_registry.async_get_device_by_identifier(identifier, entry_id) is None
    assert hass.states.get("media_player.kreativ_hase") is None or (
        hass.states.get("media_player.kreativ_hase").state == STATE_UNAVAILABLE
    )
    # An answer with errors lacks items without saying that they are gone.
    connection = {"pageInfo": {"hasNextPage": False}, "edges": [{"node": None}]}
    for answer in (
        {"data": {"myContentTonies": connection, "myDiscs": connection}, "errors": [{}]},
        {"data": {"myContentTonies": {"edges": None}, "myDiscs": {"edges": None}}},
    ):
        mock_client.graphql_query.side_effect = None
        mock_client.graphql_query.return_value = answer
        for _ in range(STALE_DEVICE_POLLS + 1):
            await _poll(hass, freezer)
        for identifier in (f"content_{CONTENT_ID}", f"disc_{DISC_ID}"):
            assert device_registry.async_get_device_by_identifier((DOMAIN, identifier), entry_id)
    # A household that vanished entirely is not a reason to wipe everything.
    mock_client.get_households.side_effect = lambda: []
    for _ in range(STALE_DEVICE_POLLS + 1):
        await _poll(hass, freezer)
    assert device_registry.async_get_device_by_identifier((DOMAIN, f"tb_{TB_TNG}"), entry_id)


async def test_content_tonie_added_later(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """New Content Tonies and Discs get entities without a reload."""
    content = copy.deepcopy(conftest.CONTENT_TONIES)
    content.append({**content[0], "id": "cnt2", "title": "Neuer Tonie"})
    discs = copy.deepcopy(conftest.DISCS)
    discs.append({**discs[0], "id": "disc2", "title": "Neue Disc"})

    async def graphql(query: str, variables: dict | None = None) -> dict:
        field, nodes = ("myContentTonies", content) if "myContentTonies" in query else ("myDiscs", discs)
        return {"data": {field: {"pageInfo": {}, "edges": [{"node": n} for n in nodes]}}}

    mock_client.graphql_query.side_effect = graphql
    await _poll(hass, freezer)
    assert hass.states.get("sensor.neuer_tonie_chapters") is not None
    assert hass.states.get("switch.neue_disc_lock_to_household") is not None


async def test_households_not_a_list(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: MagicMock, mock_ici: MagicMock
) -> None:
    """An unexpected household answer fails the poll."""
    mock_client.get_households.side_effect = None
    mock_client.get_households.return_value = {"error": "maintenance"}
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.parametrize("variant", ["no_uuid", "no_tng", "error", "no_token"])
async def test_ici_not_started(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    variant: str,
) -> None:
    """ICI only starts with a user id, a token and a Toniebox 2."""
    if variant == "no_uuid":
        mock_client.get_user_uuid.return_value = None
    elif variant == "no_tng":
        boxes = [b for b in conftest.TONIEBOXES if b["id"] == TB_CLASSIC]
        mock_client.get_tonieboxes.side_effect = lambda hh: copy.deepcopy(boxes)
    elif variant == "error":
        mock_client.get_user_uuid.side_effect = RuntimeError("boom")
    else:
        mock_client.access_token = None
    coordinator = await _setup(hass, config_entry)
    mock_ici.connect.assert_not_awaited()
    if variant in ("no_uuid", "no_tng", "error"):
        assert coordinator.ici_client is None


async def test_token_refresh_timer(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The proactive refresh retries after a minute when it fails."""
    coordinator = init_integration.runtime_data
    mock_client.async_refresh_token.side_effect = TonieCloudConnectionError("HTTP 503")
    freezer.tick(timedelta(seconds=241))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert mock_client.async_refresh_token.await_count == 1
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert mock_client.async_refresh_token.await_count == 2
    # A rejected ICI token triggers an immediate refresh; failures are contained.
    await coordinator._on_ici_auth_failed()
    assert mock_client.async_refresh_token.await_count == 3


async def test_rejected_password_is_not_tried_again(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A changed password asks the user, a login every minute may lock the account."""
    mock_client.async_refresh_token.side_effect = TonieCloudAuthError("401")
    for seconds in (241, 61, 61):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert mock_client.async_refresh_token.await_count == 1
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]


async def test_unloaded_while_ici_starts(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A poll that outlives the config entry leaves no connection behind."""
    mock_client.get_user_uuid.return_value = None
    coordinator = await _setup(hass, config_entry)
    asked = asyncio.Event()
    answer = asyncio.Event()

    async def slow_uuid() -> str:
        asked.set()
        await answer.wait()
        return "user-uuid"

    mock_client.get_user_uuid.side_effect = slow_uuid
    poll = hass.async_create_task(coordinator.async_refresh())
    await asked.wait()
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    answer.set()
    await poll
    mock_ici.connect.assert_not_awaited()
    assert coordinator.ici_client is None


@pytest.mark.parametrize(("level", "sent"), [(14, 13), (-1, 0), (5, 5)])
async def test_volume_level_stays_on_the_scale_of_the_box(
    init_integration: MockConfigEntry, mock_ici: MagicMock, level: int, sent: int
) -> None:
    """The box never gets a level it does not know."""
    await init_integration.runtime_data.async_ici_set_volume_level(MAC, level)
    mock_ici.publish_command.assert_awaited_once_with(MAC, "volume", {"level": sent})


async def test_ici_commands_without_client(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Commands without ICI raise instead of doing nothing."""
    from homeassistant.exceptions import HomeAssistantError

    coordinator = init_integration.runtime_data
    coordinator.ici_client = None
    with pytest.raises(HomeAssistantError):
        await coordinator.async_ici_set_volume_level(MAC, 3)


async def test_previews_optional(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: MagicMock, mock_ici: MagicMock
) -> None:
    """Previews in an unexpected shape are ignored."""
    mock_client.get_box_item_previews.return_value = {"results": "nope"}
    coordinator = await _setup(hass, config_entry)
    assert coordinator.box_previews == {}


async def test_shuffle_store_load_error(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A broken store file does not prevent the setup."""
    from unittest.mock import patch

    with patch(
        "custom_components.toniebox.coordinator.Store.async_load",
        AsyncMock(side_effect=ValueError("corrupt")),
    ):
        coordinator = await _setup(hass, config_entry)
    assert coordinator.shuffle_enabled == {}
    assert "Could not load shuffle-on-swap state" in caplog.text
    caplog.set_level(logging.DEBUG)
