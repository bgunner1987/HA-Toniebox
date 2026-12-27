"""Toniebox actions: targets, cloud calls and the errors they raise."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import aiohttp
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.toniebox.const import DOMAIN

from .conftest import CT_ID, HH_ID, MAC_TNG, TB_TNG

from pytest_homeassistant.common import MockConfigEntry

CREATIVE = "media_player.kreativ_hase"
TNG_BOX = "media_player.kinderzimmer"
CLASSIC_BOX = "media_player.wohnzimmer"
CONTENT_TONIE = "sensor.schlummerjaguar_chapters"


async def _call(hass: HomeAssistant, service: str, data: dict[str, Any], **kwargs: Any) -> Any:
    return await hass.services.async_call(DOMAIN, service, data, blocking=True, **kwargs)


@pytest.mark.parametrize(
    ("service", "data", "method", "args"),
    [
        ("clear_chapters", {}, "clear_chapters", (HH_ID, CT_ID)),
        ("sort_chapters", {"sort_by": "random"}, "sort_chapters", (HH_ID, CT_ID, "random")),
        ("sort_chapters", {}, "sort_chapters", (HH_ID, CT_ID, "title")),
        ("remove_chapter", {"chapter_id": "ch1"}, "remove_chapter", (HH_ID, CT_ID, "ch1")),
        ("move_chapter", {"chapter_id": "ch2"}, "move_chapter", (HH_ID, CT_ID, "ch2", "up")),
        ("rename_tonie", {"name": "Neu"}, "patch_creative_tonie", (HH_ID, CT_ID, {"name": "Neu"})),
        ("redeem_content_token", {"token": "T"}, "redeem_token_to_creative_tonie", (HH_ID, CT_ID, "T")),
        ("apply_tune", {"tune_id": "tune1"}, "put_tonie_tune", (HH_ID, CT_ID, "tune1")),
        ("remove_tune", {}, "delete_tonie_tune", (HH_ID, CT_ID)),
    ],
)
async def test_creative_tonie_actions(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    service: str,
    data: dict,
    method: str,
    args: tuple,
) -> None:
    """Creative Tonie actions call the cloud and refresh the data."""
    polls = mock_client.get_households.await_count
    await _call(hass, service, {"entity_id": CREATIVE, **data})
    getattr(mock_client, method).assert_awaited_once_with(*args)
    assert mock_client.get_households.await_count == polls + 1


@pytest.mark.parametrize(
    ("service", "data", "method", "args"),
    [
        ("rename_toniebox", {"name": "Box"}, "patch_toniebox", (HH_ID, TB_TNG, {"name": "Box"})),
        ("delete_bedtime_schedule", {"schedule_id": "s1"}, "delete_bedtime_schedule", (HH_ID, TB_TNG, "s1")),
        ("redeem_voucher", {"code": "C0DE"}, "redeem_voucher", ("C0DE",)),
        ("dismiss_all_notifications", {}, "delete_all_notifications", ()),
        ("accept_invitation", {"invitation_id": "i1"}, "accept_invitation", ("i1",)),
        ("decline_invitation", {"invitation_id": "i1"}, "delete_invitation", ("i1",)),
    ],
)
async def test_toniebox_and_account_actions(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    service: str,
    data: dict,
    method: str,
    args: tuple,
) -> None:
    """Toniebox and account actions call the cloud."""
    if service not in ("redeem_voucher", "dismiss_all_notifications", "accept_invitation", "decline_invitation"):
        data = {"entity_id": TNG_BOX, **data}
    await _call(hass, service, data)
    getattr(mock_client, method).assert_awaited_once_with(*args)


async def test_bedtime_schedule(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Schedules are created or patched; the cloud answer is returned."""
    mock_client.create_bedtime_schedule.return_value = {"id": "new"}
    result = await _call(
        hass, "set_bedtime_schedule",
        {"entity_id": TNG_BOX, "name": "Wochenende", "wakeup_time": "08:00", "days": ["saturday"]},
        return_response=True,
    )
    assert result == {"id": "new"}
    mock_client.create_bedtime_schedule.assert_awaited_once_with(
        HH_ID, TB_TNG, {"name": "Wochenende", "wakeupTime": "08:00", "days": ["saturday"]}
    )
    mock_client.patch_bedtime_schedule.return_value = None
    result = await _call(
        hass, "set_bedtime_schedule",
        {"entity_id": TNG_BOX, "schedule_id": "sched1", "enabled": False},
        return_response=True,
    )
    assert result == {}
    mock_client.patch_bedtime_schedule.assert_awaited_once_with(
        HH_ID, TB_TNG, "sched1", {"enabled": False}
    )
    # A template that yields no id must not add another schedule.
    await _call(hass, "set_bedtime_schedule", {"entity_id": TNG_BOX, "schedule_id": "", "enabled": False})
    mock_client.create_bedtime_schedule.assert_awaited_once()
    mock_client.patch_bedtime_schedule.assert_awaited_with(HH_ID, TB_TNG, "", {"enabled": False})


async def test_upload_audio(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, tmp_path: Path
) -> None:
    """A local file is uploaded as a new chapter, titled after the file."""
    song = tmp_path / "gute-nacht.mp3"
    song.write_bytes(b"ID3audio")
    await _call(hass, "upload_audio", {"entity_id": CREATIVE, "file_path": str(song)})
    mock_client.upload_and_add_chapter.assert_awaited_once_with(
        HH_ID, CT_ID, b"ID3audio", "gute-nacht.mp3", "gute-nacht"
    )

    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "upload_audio", {"entity_id": CREATIVE, "file_path": str(tmp_path / "nope.mp3")})
    assert err.value.translation_key == "file_not_found"


async def test_sleeptimer(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_ici: MagicMock
) -> None:
    """The sleep timer is sent to the box over ICI."""
    topic_mac = MAC_TNG.upper()
    await _call(
        hass, "sleeptimer",
        {"entity_id": TNG_BOX, "minutes": 30, "one_time_alarm": True, "alarm": {"volume": 60}},
    )
    sent = [c.args[1:] for c in mock_ici.publish_command.call_args_list]
    assert sent == [
        ("alarm-preview", {"tone": None}),
        ("stl", {"state": "on", "duration": 1800, "oneTimeAlarm": True,
                 "alarm": {"morningLight": True, "tone": "alarmLoop1.opus", "volume": 60}}),
    ]
    assert all(c.args[0] == topic_mac for c in mock_ici.publish_command.call_args_list)

    mock_ici.publish_command.reset_mock()
    await _call(hass, "sleeptimer", {"entity_id": TNG_BOX, "minutes": 0})
    assert mock_ici.publish_command.call_args.args[1:] == ("stl", {"state": "off"})

    # Not delivered: the user gets an error instead of silence.
    mock_ici.publish_command.return_value = False
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "sleeptimer", {"entity_id": TNG_BOX, "minutes": 10})
    assert err.value.translation_key == "ici_not_connected"


@pytest.mark.parametrize(
    ("service", "data", "key"),
    [
        ("clear_chapters", {"entity_id": "sensor.does_not_exist"}, "entity_not_found"),
        ("clear_chapters", {"entity_id": TNG_BOX}, "not_a_creative_tonie"),
        ("clear_chapters", {"entity_id": CONTENT_TONIE}, "not_a_creative_tonie"),
        ("rename_toniebox", {"entity_id": CREATIVE, "name": "x"}, "not_a_toniebox"),
        ("sleeptimer", {"entity_id": CLASSIC_BOX, "minutes": 5}, "not_tng"),
    ],
)
async def test_invalid_targets(
    hass: HomeAssistant, init_integration: MockConfigEntry, service: str, data: dict, key: str
) -> None:
    """Wrong targets raise a translated validation error."""
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, service, data)
    assert err.value.translation_key == key


async def test_target_left_household(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """An entity whose Tonie is no longer in the data is rejected."""
    init_integration.runtime_data.data["households"][HH_ID]["creativetonies"].clear()
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "clear_chapters", {"entity_id": CREATIVE})
    assert err.value.translation_key == "not_a_creative_tonie"


async def test_cloud_error(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """A failing cloud request surfaces as HomeAssistantError."""
    mock_client.clear_chapters.side_effect = aiohttp.ClientResponseError(
        MagicMock(), (), status=500, message="Internal Server Error"
    )
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "clear_chapters", {"entity_id": CREATIVE})
    assert err.value.translation_key == "cloud_request_failed"
    assert "500" in err.value.translation_placeholders["error"]

    mock_client.redeem_voucher.side_effect = TimeoutError
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "redeem_voucher", {"code": "X"})
    assert err.value.translation_placeholders == {"error": "TimeoutError"}


async def test_actions_without_loaded_entry(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """After unloading, actions explain that the integration is not loaded."""
    assert await hass.config_entries.async_unload(init_integration.entry_id)
    await hass.async_block_till_done()
    for service, data in (
        ("clear_chapters", {"entity_id": CREATIVE}),
        ("dismiss_all_notifications", {}),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, service, data)
        assert err.value.translation_key == "entry_not_loaded"
