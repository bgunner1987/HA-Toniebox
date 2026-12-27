"""Setup, unload and polling behaviour of the Toniebox integration."""

from __future__ import annotations

from datetime import timedelta
import logging
from unittest.mock import MagicMock

import aiohttp
from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component

from custom_components.toniebox.const import DOMAIN, UPDATE_INTERVAL_MINUTES
from custom_components.toniebox.tonie_client import (
    TonieCloudAuthError,
    TonieCloudConnectionError,
)

from .conftest import HH_ID, TB_TNG

from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

POLL = timedelta(minutes=UPDATE_INTERVAL_MINUTES)
TB_ENTITY = "sensor.kinderzimmer_firmware"


def _own(caplog: pytest.LogCaptureFixture, level: int) -> list[logging.LogRecord]:
    """Log records of the integration at or above a level."""
    return [
        r for r in caplog.records
        if r.name.startswith("custom_components.toniebox") and r.levelno >= level
    ]


async def _poll(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(POLL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_setup_and_unload(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, mock_ici: MagicMock
) -> None:
    """The entry loads, fetches the cloud data once and unloads cleanly."""
    entry = init_integration
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.data["households"][HH_ID]["tonieboxes"][TB_TNG]
    # One poll for the whole setup: no platform triggers a second one
    # (update_before_add) and the image platform does no request of its own.
    assert mock_client.get_households.await_count == 1
    assert mock_client.get_box_item_previews.await_count == 1
    assert entry.runtime_data.box_previews == {0: "https://img.example/preview-blue.png"}
    mock_ici.connect.assert_awaited_once()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    mock_ici.disconnect.assert_awaited()


async def test_services_registered_without_entry(hass: HomeAssistant) -> None:
    """Actions exist as soon as the integration is set up (action-setup)."""
    assert await async_setup_component(hass, DOMAIN, {})
    assert hass.services.has_service(DOMAIN, "sort_chapters")
    assert hass.services.has_service(DOMAIN, "upload_audio")


@pytest.mark.parametrize(
    ("error", "state", "reauth"),
    [
        (TonieCloudAuthError("bad password"), ConfigEntryState.SETUP_ERROR, True),
        (TonieCloudConnectionError("HTTP 503"), ConfigEntryState.SETUP_RETRY, False),
    ],
)
async def test_setup_login_failure(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
    error: Exception,
    state: ConfigEntryState,
    reauth: bool,
) -> None:
    """Rejected credentials start reauth; an outage of the login only retries."""
    mock_client.authenticate.side_effect = error
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is state
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert bool([f for f in flows if f["context"]["source"] == SOURCE_REAUTH]) is reauth


async def test_setup_first_refresh_fails(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_client: MagicMock, mock_ici: MagicMock
) -> None:
    """A cloud outage during the first poll retries the setup later."""
    mock_client.get_households.side_effect = aiohttp.ClientConnectorDNSError(
        MagicMock(), OSError("Timeout while contacting DNS servers")
    )
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    mock_ici.connect.assert_not_awaited()


async def test_outage_logged_once_and_entities_unavailable(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A cloud outage: one message, entities unavailable, one recovery message."""
    assert hass.states.get(TB_ENTITY).state == "2.5.0"
    households = mock_client.get_households.side_effect
    calls_before = mock_client.get_me.await_count

    mock_client.get_households.side_effect = aiohttp.ClientResponseError(
        MagicMock(), (), status=503, message="Service Unavailable"
    )
    caplog.clear()
    caplog.set_level(logging.INFO)
    for _ in range(3):
        await _poll(hass, freezer)

    assert hass.states.get(TB_ENTITY).state == STATE_UNAVAILABLE
    # Home Assistant logs an outage of the other side at info level.
    assert not _own(caplog, logging.WARNING)
    outages = [r.getMessage() for r in caplog.records if "cannot be reached" in r.getMessage()]
    assert len(outages) == 1
    assert "The Tonie Cloud cannot be reached: ClientResponseError: 503" in outages[0]
    assert "Could not fetch households" not in caplog.text
    # The household list is asked first, so an outage costs one request.
    assert mock_client.get_me.await_count == calls_before
    # No reauth for an outage.
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)

    mock_client.get_households.side_effect = households
    caplog.clear()
    await _poll(hass, freezer)
    assert hass.states.get(TB_ENTITY).state == "2.5.0"
    assert [r.levelno for r in caplog.records if "recovered" in r.getMessage()] == [logging.INFO]
    assert not _own(caplog, logging.WARNING)


async def test_auth_failure_during_poll_starts_reauth(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Credentials rejected while polling start the reauth flow."""
    mock_client.get_households.side_effect = TonieCloudAuthError("invalid_grant")
    await _poll(hass, freezer)
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]


async def test_ici_push_does_not_mask_outage(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ICI pushes during a REST outage neither revive entities nor re-log."""
    coordinator = init_integration.runtime_data
    mock_client.get_households.side_effect = TonieCloudConnectionError("HTTP 503")
    caplog.clear()
    caplog.set_level(logging.INFO)
    await _poll(hass, freezer)
    coordinator._on_ici_message(MAC := "AA:BB:CC:DD:EE:FF", "metrics/battery", {"percent": 50})
    await hass.async_block_till_done()
    assert MAC in coordinator._mac_to_tb
    assert not coordinator.last_update_success
    assert hass.states.get("sensor.kinderzimmer_current_battery").state == STATE_UNAVAILABLE
    await _poll(hass, freezer)
    assert caplog.text.count("The Tonie Cloud cannot be reached") == 1


async def test_remove_config_entry_device(
    hass: HomeAssistant, init_integration: MockConfigEntry, device_registry: dr.DeviceRegistry
) -> None:
    """Only devices that left the household can be removed manually."""
    assert await async_setup_component(hass, "config", {})
    active = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"tb_{TB_TNG}"), init_integration.entry_id
    )
    stale = device_registry.async_get_or_create(
        config_entry_id=init_integration.entry_id, identifiers={(DOMAIN, "ct_gone")}
    )
    from custom_components.toniebox import async_remove_config_entry_device

    assert not await async_remove_config_entry_device(hass, init_integration, active)
    assert await async_remove_config_entry_device(hass, init_integration, stale)
