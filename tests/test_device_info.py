"""Devices and their hierarchy."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.typing import Undefined

from custom_components.toniebox import device_info
from custom_components.toniebox.const import DOMAIN

from .conftest import HH_ID, TB_CLASSIC

from pytest_homeassistant.common import MockConfigEntry


async def test_new_registry_api(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The parent is resolved to its device id; MAC-less boxes get no connection."""
    coordinator = init_integration.runtime_data
    info = device_info.toniebox_device_info(coordinator, HH_ID, TB_CLASSIC)
    household = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, f"hh_{HH_ID}"), init_integration.entry_id
    )
    assert info.via_device_id == household.id
    assert info.connections is Undefined

    known = {(HH_ID, "gone")}
    device_info.forget_removed_ids(coordinator, known, "contenttonies", "content_")
    assert known == set()
