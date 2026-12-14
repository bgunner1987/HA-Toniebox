"""Shared fixtures for the Toniebox tests.

The Tonie Cloud client and the ICI (MQTT) client are replaced by mocks, so the
tests never touch the network. The cloud data below mirrors the shapes the
integration reads from the real API (REST + GraphQL).
"""

from __future__ import annotations

from collections.abc import Generator
import copy
import inspect
from typing import Any
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import pytest

from homeassistant.core import HomeAssistant

from custom_components.toniebox.const import CONF_PASSWORD, CONF_USERNAME, DOMAIN
from custom_components.toniebox.tonie_client import TonieCloudClient

from pytest_homeassistant_custom_component.common import MockConfigEntry

USERNAME = "parent@example.com"
PASSWORD = "secret"
HH_ID = "hh1"
TB_TNG = "tb1"          # Toniebox 2 (ICI, battery, sleep timer, bedtime alarms)
TB_CLASSIC = "tb2"      # classic Toniebox (REST only)
CT_ID = "ct1"           # Creative Tonie
CONTENT_ID = "cnt1"     # Content Tonie (GraphQL)
DISC_ID = "disc1"       # Content Disc (GraphQL)
MAC_TNG = "aa:bb:cc:dd:ee:ff"

HOUSEHOLDS = [{"id": HH_ID, "name": "Familie"}]

CREATIVE_TONIES = [
    {
        "id": CT_ID,
        "name": "Kreativ-Hase",
        "imageUrl": "https://img.example/ct1.png",
        "live": False,
        "private": True,
        "transcoding": False,
        "secondsRemaining": 4000,
        "secondsPresent": 1400,
        "chaptersRemaining": 97,
        "chaptersPresent": 2,
        "lastUpdate": "2026-12-01T10:00:00Z",
        "chapters": [
            {"id": "ch1", "title": "Lied 1", "seconds": 600, "transcoding": False},
            {"id": "ch2", "title": "Lied 2", "seconds": 800, "transcoding": False},
        ],
    }
]

CONTENT_TONIES = [
    {
        "id": CONTENT_ID,
        "householdId": HH_ID,
        "title": "Schlummerjaguar",
        "imageUrl": "https://img.example/cnt1.png",
        "lock": False,
        "languageName": "de-de",
        "salesId": "10000001",
        "series": {"name": "Schlummerbande"},
        "chapters": [{"id": "c1", "title": "Teil 1", "seconds": 300, "transcoding": False}],
    }
]

DISCS = [
    {
        "id": DISC_ID,
        "householdId": HH_ID,
        "title": "Tonie-Disc",
        "coverImageUrl": "https://img.example/disc1.png",
        "lock": True,
        "language": "de",
        "salesId": "20000001",
    }
]

TONIEBOXES = [
    {
        "id": TB_TNG,
        "name": "Kinderzimmer",
        "generation": "tng",
        "features": ["tngSettings", "sleepTimerAlarm", "headphones"],
        "macAddress": MAC_TNG,
        "bleColorId": 0,
        "imageUrl": "https://img.example/tb1.png",
        "onlineState": "connected",
        "firmwareVersion": "2.5.0",
        "ssid": "Heimnetz",
        "lastSeen": "2026-12-14T08:00:00Z",
        "registeredAt": "2025-01-01T00:00:00Z",
        "settingsApplied": True,
        "ledLevel": "on",
        "lightringBrightness": 80,
        "bedtimeLightringBrightness": 20,
        "bedtimeLightringColor": "#FF8800",
        "bedtimeMaxVolume": 40,
        "bedtimeMaxHeadphoneVolume": 30,
        "skippingEnabled": True,
        "skippingDirection": "right",
        "scrubbingEnabled": False,
        "maxVolume": 75,
        "maxHeadphoneVolume": 50,
        "language": "de",
        "timezone": "Europe/Berlin",
        "ageMode": "3+",
        "offlineMode": False,
        "placement": {"tonie": {"id": CT_ID}},
    },
    {
        "id": TB_CLASSIC,
        "name": "Wohnzimmer",
        "generation": "classic",
        "features": [],
        "macAddress": None,
        "imageUrl": "https://img.example/tb2.png",
        "onlineState": "unsupported",
        "firmware": {"version": "1.0"},
        "lastSeen": "2026-12-14T07:00:00Z",
        "ledLevel": "dimmed",
        "accelerometerEnabled": True,
        "tapDirection": "left",
        "maxVolume": 100,
        "maxHeadphoneVolume": 100,
        "timezone": "Europe/Berlin",
        "placement": {},
    },
]

BEDTIME_SCHEDULES = [
    {
        "id": "sched1",
        "name": "Schule",
        "sleepTime": "19:30",
        "wakeupTime": "06:45",
        "days": ["monday", "tuesday", "wednesday", "thursday", "friday"],
        "enabled": True,
        "alarmEnabled": True,
    }
]


def graphql_response(query: str, variables: dict | None = None) -> dict:
    """Answer the GraphQL queries the coordinator sends."""
    if "myContentTonies" in query:
        field, nodes = "myContentTonies", CONTENT_TONIES
    elif "myDiscs" in query:
        field, nodes = "myDiscs", DISCS
    else:  # pragma: no cover - unexpected query
        return {"data": {}}
    return {
        "data": {
            field: {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "edges": [{"node": copy.deepcopy(n)} for n in nodes],
            }
        }
    }


def make_client(**overrides: Any) -> MagicMock:
    """A TonieCloudClient mock that returns the household above."""
    client = MagicMock(spec=TonieCloudClient)
    for name, member in vars(TonieCloudClient).items():
        if inspect.iscoroutinefunction(member):
            setattr(client, name, AsyncMock(return_value={}))
    client.authenticate.return_value = None
    client.get_me.return_value = {"email": USERNAME, "uuid": "user-uuid"}
    client.get_user_uuid.return_value = "user-uuid"
    client.get_notifications.return_value = [{"id": "n1", "title": "Hallo"}]
    client.get_system_notifications.return_value = []
    client.get_invitations.return_value = []
    client.get_households.side_effect = lambda: copy.deepcopy(HOUSEHOLDS)
    client.get_creative_tonies.side_effect = lambda hh: copy.deepcopy(CREATIVE_TONIES)
    client.graphql_query.side_effect = graphql_response
    client.get_tonieboxes.side_effect = lambda hh: copy.deepcopy(TONIEBOXES)
    client.get_playback_info.return_value = {"series": "Kreativ-Hase", "title": "Lied 1"}
    client.get_bedtime_schedules.side_effect = lambda hh, tb: copy.deepcopy(BEDTIME_SCHEDULES)
    client.get_children.return_value = [{"id": "child1"}]
    client.get_memberships.return_value = [{"id": "m1"}, {"id": "m2"}]
    client.get_box_item_previews.return_value = [
        {"bleColorId": 0, "thumbnail": "https://img.example/preview-blue.png"},
        {"bleColorId": "x", "thumbnail": "ignored"},
    ]
    client.access_token = "token-1"
    client.seconds_until_token_refresh.return_value = 240.0
    for key, value in overrides.items():
        setattr(client, key, value)
    return client


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the custom integration from custom_components/."""


@pytest.fixture
def entity_registry_enabled_by_default() -> Generator[None]:
    """Create entities that are disabled by default as enabled."""
    with patch(
        "homeassistant.helpers.entity.Entity.entity_registry_enabled_default",
        new_callable=PropertyMock,
        return_value=True,
    ):
        yield


@pytest.fixture
def mock_client() -> Generator[MagicMock]:
    """Patch the Tonie Cloud client used by setup and the config flow."""
    client = make_client()
    with (
        patch("custom_components.toniebox.TonieCloudClient", return_value=client),
        patch("custom_components.toniebox.config_flow.TonieCloudClient", return_value=client),
    ):
        yield client


@pytest.fixture
def mock_ici() -> Generator[MagicMock]:
    """Replace the ICI MQTT client by a mock (no broker connection)."""
    with patch("custom_components.toniebox.coordinator.TonieboxIciClient") as cls:
        ici = cls.return_value
        ici.connect = AsyncMock()
        ici.disconnect = AsyncMock()
        ici.publish_command = MagicMock(return_value=True)
        ici.on_token_refreshed = MagicMock()
        yield ici


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """The config entry of the test account."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"Toniebox ({USERNAME})",
        unique_id=USERNAME,
        data={CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD},
        entry_id="01TONIEBOXENTRY",
    )


@pytest.fixture
async def init_integration(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    mock_ici: MagicMock,
) -> MockConfigEntry:
    """Set up the integration with the mocked cloud."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry
