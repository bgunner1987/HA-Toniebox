"""Diagnostics hold what helps with a problem and nothing personal."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from homeassistant.core import HomeAssistant

from custom_components.toniebox.diagnostics import async_get_config_entry_diagnostics

from .conftest import CONTENT_ID, CT_ID, DISC_ID, HH_ID, MAC_TNG, PASSWORD, USERNAME

from pytest_homeassistant.common import MockConfigEntry


async def test_diagnostics(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_ici: MagicMock
) -> None:
    """The state of the cloud data is included, every identifier is redacted."""
    coordinator = init_integration.runtime_data
    mock_ici.connected = True
    coordinator._on_ici_message(
        MAC_TNG.upper(),
        "metrics/headphones",
        {"connected": [{"mac": "11:22:33:44:55:66", "battery": 70, "name": "Kopfhörer von Mia",
                        # A field this integration does not know
                        "peer": "66:55:44:33:22:11"}]},
    )
    box_data = coordinator.data["households"][HH_ID]["tonieboxes"]["tb1"]
    box_data["firmware"] = {"version": "2.5.0", "hwid": "66:55:44:33:22:11"}
    box_data["bedtime_schedules"][0]["childName"] = "Mia"
    diagnostics = await async_get_config_entry_diagnostics(hass, init_integration)
    assert diagnostics["last_update_success"]
    assert diagnostics["ici_connected"] is True
    assert diagnostics["notifications"] == 1
    household = diagnostics["households"][0]
    assert household["memberships"] == 2
    assert household["sources_ok"]["tonieboxes"]
    box = household["tonieboxes"][0]
    assert box["generation"] == "tng"
    assert box["max_volume"] == 75
    assert box["firmware"] == {"version": "2.5.0"}
    assert box["headphones"]["connected"][0]["battery"] == 70
    assert box["bedtime_schedules"][0]["wakeupTime"] == "06:45"
    assert household["creativetonies"][0]["chapter_count"] == 2

    text = json.dumps(diagnostics, default=str, ensure_ascii=False)
    for secret in (
        USERNAME, PASSWORD, f'"{HH_ID}"', f'"{CT_ID}"', f'"{CONTENT_ID}"', f'"{DISC_ID}"', '"tb1"',
        MAC_TNG, "11:22:33:44:55:66", "66:55:44:33:22:11", "Mia", "Heimnetz", "Kinderzimmer", "Kreativ-Hase", "Lied 1",
        "Schule", "Schlummerjaguar", "https://", "10000001", "sched1", "ch1",
    ):
        assert secret not in text, secret


async def test_diagnostics_without_ici(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """An account without a Toniebox 2 has no live connection."""
    init_integration.runtime_data.ici_client = None
    diagnostics = await async_get_config_entry_diagnostics(hass, init_integration)
    assert diagnostics["ici_connected"] is None
