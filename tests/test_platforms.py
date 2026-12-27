"""Entity actions of all platforms and their error handling."""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import httpx2
import pytest

from homeassistant.components.media_player import (
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    ATTR_MEDIA_VOLUME_LEVEL,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import async_get_platforms

from custom_components.toniebox.const import DOMAIN

from .conftest import CONTENT_ID, CT_ID, DISC_ID, HH_ID, MAC_TNG, TB_CLASSIC, TB_TNG, TONIEBOXES

from pytest_homeassistant.common import MockConfigEntry

MAC = MAC_TNG.upper()


@pytest.fixture(autouse=True)
def all_entities(entity_registry_enabled_by_default: None) -> None:
    """Also create the entities that are disabled by default."""


async def _call(hass: HomeAssistant, domain: str, service: str, entity_id: str, **data: Any) -> None:
    await hass.services.async_call(
        domain, service, {ATTR_ENTITY_ID: entity_id, **data}, blocking=True
    )


def _entity(hass: HomeAssistant, entity_id: str):
    for platform in async_get_platforms(hass, DOMAIN):
        if entity_id in platform.entities:
            return platform.entities[entity_id]
    raise AssertionError(entity_id)


@pytest.mark.parametrize(
    ("entity_id", "method", "args"),
    [
        ("button.kreativ_hase_clear_all_chapters", "clear_chapters", (HH_ID, CT_ID)),
        ("button.kreativ_hase_sort_by_title", "sort_chapters", (HH_ID, CT_ID, "title")),
        ("button.kreativ_hase_shuffle_chapters", "sort_chapters", (HH_ID, CT_ID, "random")),
        ("button.kinderzimmer_factory_reset", "patch_toniebox", (HH_ID, TB_TNG, {"reset": True})),
        ("button.schlummerjaguar_remove_tune", "delete_tonie_tune", (HH_ID, CONTENT_ID)),
    ],
)
async def test_buttons(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock,
    entity_id: str, method: str, args: tuple,
) -> None:
    """Buttons call the cloud."""
    await _call(hass, "button", "press", entity_id)
    getattr(mock_client, method).assert_awaited_once_with(*args)


@pytest.mark.parametrize(
    "entity_id",
    ["button.familie_refresh_all", "button.kinderzimmer_refresh", "button.kreativ_hase_refresh"],
)
async def test_refresh_buttons(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, entity_id: str
) -> None:
    """Refresh buttons poll the cloud."""
    polls = mock_client.get_households.await_count
    await _call(hass, "button", "press", entity_id)
    assert mock_client.get_households.await_count == polls + 1


@pytest.mark.parametrize(
    ("entity_id", "method", "args_on", "args_off"),
    [
        ("switch.kinderzimmer_skip_with_ear_press", "patch_toniebox",
         (HH_ID, TB_TNG, {"skippingEnabled": True}), (HH_ID, TB_TNG, {"skippingEnabled": False})),
        ("switch.kinderzimmer_tilt_to_scrub", "patch_toniebox",
         (HH_ID, TB_TNG, {"scrubbingEnabled": True}), (HH_ID, TB_TNG, {"scrubbingEnabled": False})),
        ("switch.wohnzimmer_tilt_tap", "patch_toniebox",
         (HH_ID, TB_CLASSIC, {"accelerometerEnabled": True}), (HH_ID, TB_CLASSIC, {"accelerometerEnabled": False})),
        ("switch.kreativ_hase_play_in_this_household_only", "patch_creative_tonie",
         (HH_ID, CT_ID, {"private": True}), (HH_ID, CT_ID, {"private": False})),
        ("switch.kreativ_hase_live_mode", "patch_creative_tonie",
         (HH_ID, CT_ID, {"live": True}), (HH_ID, CT_ID, {"live": False})),
        ("switch.schlummerjaguar_lock_to_household", "patch_content_tonie",
         (HH_ID, CONTENT_ID, {"lock": True}), (HH_ID, CONTENT_ID, {"lock": False})),
        ("switch.tonie_disc_lock_to_household", "patch_disc",
         (HH_ID, DISC_ID, {"lock": True}), (HH_ID, DISC_ID, {"lock": False})),
        ("switch.kinderzimmer_schule", "patch_bedtime_schedule",
         (HH_ID, TB_TNG, "sched1", {"enabled": True}), (HH_ID, TB_TNG, "sched1", {"enabled": False})),
    ],
)
async def test_switches(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock,
    entity_id: str, method: str, args_on: tuple, args_off: tuple,
) -> None:
    """Switches patch the cloud setting."""
    await _call(hass, "switch", "turn_on", entity_id)
    getattr(mock_client, method).assert_awaited_with(*args_on)
    await _call(hass, "switch", "turn_off", entity_id)
    getattr(mock_client, method).assert_awaited_with(*args_off)


@pytest.mark.parametrize(
    ("entity_id", "method"),
    [
        ("switch.kinderzimmer_skip_with_ear_press", "patch_toniebox"),
        ("switch.kreativ_hase_live_mode", "patch_creative_tonie"),
        ("switch.kinderzimmer_schule", "patch_bedtime_schedule"),
    ],
)
async def test_switch_failure_reverts(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock,
    entity_id: str, method: str,
) -> None:
    """A rejected change raises and the switch shows the real state again."""
    before = hass.states.get(entity_id).state
    getattr(mock_client, method).side_effect = aiohttp.ClientResponseError(
        MagicMock(), (), status=500, message="Internal Server Error"
    )
    service = "turn_off" if before == STATE_ON else "turn_on"
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "switch", service, entity_id)
    assert err.value.translation_key == "cloud_request_failed"
    assert hass.states.get(entity_id).state == before


async def test_shuffle_on_swap_switch(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The local shuffle switch toggles the coordinator setting."""
    entity_id = "switch.kreativ_hase_shuffle_on_swap"
    await _call(hass, "switch", "turn_on", entity_id)
    assert hass.states.get(entity_id).state == STATE_ON
    assert init_integration.runtime_data.is_shuffle_enabled(CT_ID)
    await _call(hass, "switch", "turn_off", entity_id)
    assert hass.states.get(entity_id).state == STATE_OFF


async def test_offline_mode_read_only(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The offline mode switch explains that it cannot be changed."""
    for service in ("turn_on", "turn_off"):
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, "switch", service, "switch.kinderzimmer_offline_mode")
        assert err.value.translation_key == "offline_mode_read_only"


async def test_select_and_number(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Selects and numbers patch the box / Tonie."""
    await _call(hass, "select", "select_option", "select.wohnzimmer_led_brightness", option="off")
    mock_client.patch_toniebox.assert_awaited_with(HH_ID, TB_CLASSIC, {"ledLevel": "off"})
    await _call(hass, "select", "select_option", "select.schlummerjaguar_box_language", option="fr")
    mock_client.patch_content_tonie.assert_awaited_with(HH_ID, CONTENT_ID, {"language": "fr"})
    await _call(hass, "number", "set_value", "number.kinderzimmer_max_box_volume", value=60)
    mock_client.patch_toniebox.assert_awaited_with(HH_ID, TB_TNG, {"maxVolume": 60})


async def test_entities_unavailable_without_data(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Entities with conditional availability still honour the coordinator."""
    coordinator = init_integration.runtime_data
    coordinator.last_update_success = False
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    for entity_id in (
        "number.kinderzimmer_max_box_volume",
        "select.schlummerjaguar_box_language",
        "switch.kinderzimmer_offline_mode",
        "switch.kinderzimmer_schule",
    ):
        assert hass.states.get(entity_id).state == "unavailable", entity_id


async def test_creative_tonie_player(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """The Creative Tonie player sorts or clears chapters via play_media."""
    entity_id = "media_player.kreativ_hase"
    state = hass.states.get(entity_id)
    assert state.attributes["media_title"] == "2 chapters · 23.3 min"
    for media_id, method, args in (
        ("sort:date", "sort_chapters", (HH_ID, CT_ID, "date")),
        ("clear", "clear_chapters", (HH_ID, CT_ID)),
    ):
        await _call(hass, "media_player", "play_media", entity_id,
                    **{ATTR_MEDIA_CONTENT_ID: media_id, ATTR_MEDIA_CONTENT_TYPE: "music"})
        getattr(mock_client, method).assert_awaited_once_with(*args)
    for bad in ("bogus", "sort:size"):
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, "media_player", "play_media", entity_id,
                        **{ATTR_MEDIA_CONTENT_ID: bad, ATTR_MEDIA_CONTENT_TYPE: "music"})
        assert err.value.translation_key == "unsupported_media"
    assert mock_client.sort_chapters.await_count == 1
    browse = await _entity(hass, entity_id).async_browse_media()
    assert [c.title for c in browse.children] == ["Lied 1", "Lied 2"]


async def test_toniebox_player_controls(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_ici: MagicMock
) -> None:
    """Toniebox 2 controls go out as ICI app-control commands."""
    entity_id = "media_player.kinderzimmer"
    coordinator = init_integration.runtime_data
    coordinator._on_ici_message(MAC, "playback/state", {"tonie": CT_ID, "chapter": 0, "paused": False})
    coordinator._on_ici_message(MAC, "volume/state", {"level": 6, "hardwarePercentage": 40})
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state.attributes["media_title"] == "Lied 1"
    assert state.attributes["current_chapter"] == 1

    def sent() -> tuple:
        return mock_ici.publish_command.call_args.args[1:]

    await _call(hass, "media_player", "media_pause", entity_id)
    assert sent() == ("playback", {"action": "pause"})
    await _call(hass, "media_player", "media_play", entity_id)
    assert sent()[0] == "playback"
    await _call(hass, "media_player", "media_next_track", entity_id)
    assert sent() == ("playback", {"action": "setPosition", "chapter": 1, "ms": 0})
    coordinator._on_ici_message(MAC, "playback/state", {"tonie": CT_ID, "chapter": 1, "paused": True})
    await _call(hass, "media_player", "media_previous_track", entity_id)
    assert sent() == ("playback", {"action": "setPosition", "chapter": 0, "ms": 0})
    await _call(hass, "media_player", "volume_set", entity_id, **{ATTR_MEDIA_VOLUME_LEVEL: 0.5})
    assert sent() == ("volume", {"level": 6})
    await _call(hass, "media_player", "volume_up", entity_id)
    assert sent() == ("volume", {"level": 7})
    await _call(hass, "media_player", "volume_down", entity_id)
    assert sent() == ("volume", {"level": 5})
    await _call(hass, "media_player", "play_media", entity_id,
                **{ATTR_MEDIA_CONTENT_ID: "chapter:1", ATTR_MEDIA_CONTENT_TYPE: "music"})
    assert sent() == ("playback", {"action": "setPosition", "chapter": 1, "ms": 0})
    calls = mock_ici.publish_command.call_count
    for bad in ("chapter:x", "chapter:-1", "other"):
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, "media_player", "play_media", entity_id,
                        **{ATTR_MEDIA_CONTENT_ID: bad, ATTR_MEDIA_CONTENT_TYPE: "music"})
        assert err.value.translation_key == "unsupported_media"
    assert mock_ici.publish_command.call_count == calls
    await _call(hass, "media_player", "turn_on", entity_id)
    await _call(hass, "media_player", "turn_off", entity_id)
    assert sent() == ("sleep", {})

    browse = await _entity(hass, entity_id).async_browse_media()
    assert browse.children[1].title == "▶ Lied 2"

    # Box not reachable over ICI: the action fails visibly.
    mock_ici.publish_command.return_value = False
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "media_player", "media_pause", entity_id)
    assert err.value.translation_key == "ici_not_connected"


async def test_toniebox_player_states(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Player state follows placement, playback and the online state."""
    entity_id = "media_player.kinderzimmer"
    # A new Tonie triggers a poll, and the cloud knows nothing about this one.
    boxes = copy.deepcopy(TONIEBOXES)
    boxes[0]["placement"] = None
    mock_client.get_tonieboxes.side_effect = lambda hh: copy.deepcopy(boxes)
    mock_client.get_playback_info.return_value = {}
    coordinator = init_integration.runtime_data
    push = coordinator._on_ici_message
    push(MAC, "playback/state", {"tonie": CT_ID, "ended": True})
    assert hass.states.get(entity_id).state == "idle"
    push(MAC, "playback/state", {"tonie": CT_ID, "chapter": 5})
    assert hass.states.get(entity_id).attributes["media_title"] == "Chapter 6"
    push(MAC, "playback/state", {"tonie": "unknown-tonie"})
    assert hass.states.get(entity_id).attributes["media_title"] == "unknown-tonie"
    push(MAC, "playback/state", None)
    assert hass.states.get(entity_id).attributes["media_title"] == "No Tonie placed"
    push(MAC, "online-state", {"onlineState": "offline"})
    assert hass.states.get(entity_id).state == STATE_OFF
    # The classic box has no remote control at all.
    assert hass.states.get("media_player.wohnzimmer").attributes["supported_features"] == 0


async def test_toniebox_image(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The image tries the preview, the CDN fallback and the API image in turn."""
    entity = _entity(hass, "image.kinderzimmer_image")
    assert hass.states.get("image.kinderzimmer_image").attributes["color_name"] == "Himmelblau"
    request = httpx2.Request("GET", "https://img.example")
    responses = {
        "https://img.example/preview-blue.png": httpx2.Response(404, request=request),
        "https://cdn.tonies.de/upload/tb2_preview_blue.png": httpx2.Response(
            200, headers={"content-type": "text/html"}, content=b"<html>", request=request
        ),
        "https://img.example/tb1.png": httpx2.Response(
            200, headers={"content-type": "image/png; charset=binary"}, content=b"PNG", request=request
        ),
    }
    entity._client = MagicMock(get=AsyncMock(side_effect=lambda url, **kw: responses[url]))
    assert await entity.async_image() == b"PNG"
    assert entity.content_type == "image/png"
    assert await entity.async_image() == b"PNG"  # cached
    assert entity._client.get.await_count == 3

    other = _entity(hass, "image.wohnzimmer_image")
    other._client = MagicMock(get=AsyncMock(side_effect=httpx2.ConnectError("offline")))
    assert await other.async_image() is None
    assert hass.states.get("image.wohnzimmer_image").attributes.get("color_name") is None


async def test_every_entity_has_unique_id_and_device(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Every entity is in the registry with a unique id and belongs to a device."""
    from homeassistant.helpers import entity_registry as er

    entities = [
        entity
        for platform in async_get_platforms(hass, DOMAIN)
        for entity in platform.entities.values()
    ]
    assert entities
    registry = er.async_get(hass)
    unique_ids = set()
    for entity in entities:
        assert entity.unique_id, entity.entity_id
        assert entity.unique_id not in unique_ids, entity.unique_id
        unique_ids.add(entity.unique_id)
        entry = registry.async_get(entity.entity_id)
        assert entry is not None and entry.device_id, entity.entity_id
