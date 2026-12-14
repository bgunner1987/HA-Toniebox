"""device_info helpers on Home Assistant versions with and without the new
device registry lookup (async_get_device_by_identifier, HA 2026.8+)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from homeassistant.core import HomeAssistant

from custom_components.toniebox import device_info
from custom_components.toniebox.const import DOMAIN

from .conftest import HH_ID, TB_CLASSIC

from pytest_homeassistant_custom_component.common import MockConfigEntry


async def test_new_registry_api(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The parent is resolved to its device id; MAC-less boxes get no connection."""
    coordinator = init_integration.runtime_data
    info = device_info.toniebox_device_info(coordinator, HH_ID, TB_CLASSIC)
    assert "via_device_id" in info
    assert "connections" not in info

    known = {(HH_ID, "gone")}
    device_info.forget_removed_ids(coordinator, known, "contenttonies", "content_")
    assert known == set()


def test_old_registry_api(hass: HomeAssistant) -> None:
    """Before HA 2026.8 the old lookups are used (no deprecation there)."""
    old_registry = SimpleNamespace(async_get_device=MagicMock(return_value=None))
    coordinator = SimpleNamespace(
        hass=hass,
        entry=SimpleNamespace(entry_id="e1"),
        data={"households": {HH_ID: {"contenttonies": {}}}},
    )
    with patch.object(device_info.dr, "async_get", return_value=old_registry):
        assert device_info._via_device_id(coordinator, f"hh_{HH_ID}") == {
            "via_device": (DOMAIN, f"hh_{HH_ID}")
        }
        known = {(HH_ID, "cnt9")}
        device_info.forget_removed_ids(coordinator, known, "contenttonies", "content_")
    assert known == set()
    old_registry.async_get_device.assert_called_once_with(identifiers={(DOMAIN, "content_cnt9")})
