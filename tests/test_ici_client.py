"""ICI (MQTT) connection handling: reconnect after a token refresh.

paho's network thread is replaced by FakePaho; the tests call the paho
callbacks (_on_connect / _on_disconnect / _on_message) the way paho would.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Generator
import json
import logging
import time
from unittest.mock import AsyncMock, MagicMock, patch

from freezegun.api import FrozenDateTimeFactory
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCode
import pytest

from homeassistant.core import HomeAssistant

from custom_components.toniebox.ici_client import TonieboxIciClient

from .conftest import MAC_TNG

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

SUCCESS = ReasonCode(PacketTypes.CONNACK, "Success")
NOT_AUTHORIZED = ReasonCode(PacketTypes.CONNACK, "Not authorized")
SERVER_UNAVAILABLE = ReasonCode(PacketTypes.CONNACK, "Server unavailable")
BOXES = [{"id": "tb1", "name": "Kinderzimmer", "macAddress": MAC_TNG.upper(), "features": ["tngSettings"]}]


class FakePaho:
    """Stand-in for paho.mqtt.client.Client (no network thread)."""

    instances: list[FakePaho] = []

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.password: str | None = None
        self.subscribed: list[str] = []
        self.published: list[tuple[str, str]] = []
        self.disconnected = False
        self.started = False
        self.stopped = False
        FakePaho.instances.append(self)

    def ws_set_options(self, **kwargs) -> None:
        pass

    def tls_set_context(self, context) -> None:
        pass

    def username_pw_set(self, username: str, password: str) -> None:
        self.username = username
        self.password = password

    def reconnect_delay_set(self, **kwargs) -> None:
        pass

    def connect_async(self, host: str, port: int, keepalive: int) -> None:
        self.host = host

    def loop_start(self) -> None:
        # Called by TonieboxIciClient once the client is fully configured.
        self.started = True

    def loop_stop(self) -> None:
        self.stopped = True

    def disconnect(self) -> None:
        self.disconnected = True

    def subscribe(self, topic: str, qos: int) -> None:
        self.subscribed.append(topic)

    def publish(self, topic: str, payload: str, qos: int) -> MagicMock:
        self.published.append((topic, payload))
        return MagicMock(rc=0)


@pytest.fixture
def fake_paho() -> Generator[type[FakePaho]]:
    """Patch paho's client class."""
    FakePaho.instances = []
    with patch("custom_components.toniebox.ici_client.mqtt.Client", FakePaho):
        yield FakePaho


async def _wait_for(condition: Callable[[], bool]) -> None:
    """Wait until coroutines scheduled from 'paho' callbacks have run."""
    for _ in range(600):
        if condition():
            return
        # Let the executor thread (paho client setup) run, then the loop.
        # Wall-clock sleeps only: the loop clock may be frozen by freezegun.
        time.sleep(0.005)
        await asyncio.sleep(0)
    raise AssertionError("condition not met")


async def _settle() -> None:
    """Give scheduled coroutines a chance to run (to show nothing happens)."""
    for _ in range(20):
        time.sleep(0.005)
        await asyncio.sleep(0)


def _started(paho: type[FakePaho], count: int) -> Callable[[], bool]:
    """Condition: `count` paho clients exist and the last one is running."""
    return lambda: len(paho.instances) == count and paho.instances[-1].started


def _own(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [
        r.getMessage() for r in caplog.records
        if r.name.startswith("custom_components.toniebox") and r.levelno >= level
    ]


async def test_reconnects_with_refreshed_token(
    hass: HomeAssistant, fake_paho: type[FakePaho], caplog: pytest.LogCaptureFixture
) -> None:
    """An expired token is refreshed once and ICI reconnects by itself."""
    caplog.set_level(logging.DEBUG)
    ici: TonieboxIciClient

    async def refresh() -> None:
        # What TonieCloudClient does after a refresh: notify the listeners.
        ici.on_token_refreshed("token-2")

    on_auth_failed = AsyncMock(side_effect=refresh)
    ici = TonieboxIciClient(MagicMock(), hass.loop, on_auth_failed=on_auth_failed)
    await ici.connect("user-uuid", "token-1", BOXES)
    first = fake_paho.instances[0]
    assert first.password == "token-1"

    first.on_connect(first, None, None, SUCCESS, None)
    assert ici.connected
    assert f"external/toniebox/{MAC_TNG.upper()}/playback/state" in first.subscribed

    # The broker drops the session when the token expires; paho's own retry
    # then presents the expired token and is rejected.
    first.on_connect(first, None, None, NOT_AUTHORIZED, None)
    assert not ici.connected
    await _wait_for(_started(fake_paho, 2))
    on_auth_failed.assert_awaited_once()
    second = fake_paho.instances[1]
    assert second.password == "token-2"
    assert first.stopped

    second.on_connect(second, None, None, SUCCESS, None)
    assert ici.connected
    # An expired token is routine: nothing above debug level.
    assert not _own(caplog, logging.INFO)

    await ici.disconnect()
    assert second.stopped


async def test_rejected_fresh_token_waits_for_next_refresh(
    hass: HomeAssistant, fake_paho: type[FakePaho], caplog: pytest.LogCaptureFixture
) -> None:
    """A rejected fresh token pauses ICI (one warning) until the next refresh."""
    ici: TonieboxIciClient

    async def refresh() -> None:
        ici.on_token_refreshed("token-2")

    on_auth_failed = AsyncMock(side_effect=refresh)
    ici = TonieboxIciClient(MagicMock(), hass.loop, on_auth_failed=on_auth_failed)
    await ici.connect("user-uuid", "token-1", BOXES)
    client = fake_paho.instances[0]
    client.on_connect(client, None, None, NOT_AUTHORIZED, None)
    await _wait_for(_started(fake_paho, 2))

    # The broker rejects the fresh token as well (e.g. broker trouble).
    client = fake_paho.instances[1]
    client.on_connect(client, None, None, NOT_AUTHORIZED, None)
    await _settle()
    assert on_auth_failed.await_count == 1  # no refresh loop
    assert len(fake_paho.instances) == 2    # suspended, no reconnect
    # paho reports the disconnect it was told to do; no reconnect either.
    client.on_disconnect(client, None, None, NOT_AUTHORIZED, None)
    await _settle()
    assert len(fake_paho.instances) == 2
    warnings = _own(caplog, logging.WARNING)
    assert len(warnings) == 1
    assert "even after a token refresh" in warnings[0]

    # The next token refresh (proactive timer or REST poll) resumes ICI.
    ici.on_token_refreshed("token-3")
    await _wait_for(_started(fake_paho, 3))
    client = fake_paho.instances[2]
    assert client.password == "token-3"
    caplog.clear()
    client.on_connect(client, None, None, SUCCESS, None)
    assert ici.connected
    assert _own(caplog, logging.INFO) == ["ICI MQTT connection restored"]
    await ici.disconnect()


async def test_connection_failures_logged_once(
    hass: HomeAssistant, fake_paho: type[FakePaho], caplog: pytest.LogCaptureFixture
) -> None:
    """Repeated broker failures give one warning and one 'restored' message."""
    ici = TonieboxIciClient(MagicMock(), hass.loop)
    await ici.connect("user-uuid", "token-1", BOXES)
    client = fake_paho.instances[0]
    for _ in range(5):
        client.on_connect(client, None, None, SERVER_UNAVAILABLE, None)
    assert _own(caplog, logging.WARNING) == ["ICI MQTT connection failed: Server unavailable"]
    client.on_connect(client, None, None, SUCCESS, None)
    assert _own(caplog, logging.INFO)[-1] == "ICI MQTT connection restored"
    await ici.disconnect()


async def test_unexpected_disconnect_reconnects(
    hass: HomeAssistant, fake_paho: type[FakePaho]
) -> None:
    """A dropped connection is rebuilt with the latest token."""
    ici = TonieboxIciClient(MagicMock(), hass.loop)
    await ici.connect("user-uuid", "token-1", BOXES)
    client = fake_paho.instances[0]
    client.on_connect(client, None, None, SUCCESS, None)
    ici._last_token = "token-9"
    client.on_disconnect(client, None, None, SERVER_UNAVAILABLE, None)
    await _wait_for(_started(fake_paho, 2))
    assert fake_paho.instances[1].password == "token-9"
    await ici.disconnect()


async def test_messages_and_commands(hass: HomeAssistant, fake_paho: type[FakePaho]) -> None:
    """Messages are parsed and handed to the loop; commands are published."""
    on_message = MagicMock()
    ici = TonieboxIciClient(on_message, hass.loop)
    assert not ici.publish_command(MAC_TNG.upper(), "playback", {})  # not connected yet
    await ici.connect("user-uuid", "token-1", BOXES)
    client = fake_paho.instances[0]
    client.on_connect(client, None, None, SUCCESS, None)

    def msg(topic: str, payload: bytes) -> MagicMock:
        return MagicMock(topic=topic, payload=payload)

    client.on_message(client, None, msg(f"external/toniebox/{MAC_TNG}/metrics/battery", b'{"percent": 80}'))
    client.on_message(client, None, msg("other/topic/x/y", b"{}"))
    client.on_message(client, None, msg(f"external/toniebox/{MAC_TNG}/online-state", b"not json"))
    client.on_message(client, None, msg(f"external/toniebox/{MAC_TNG}/playback/state", b""))
    await asyncio.sleep(0)
    assert on_message.call_args_list[0].args == (MAC_TNG, "metrics/battery", {"percent": 80})
    assert on_message.call_args_list[1].args == (MAC_TNG, "playback/state", {})
    assert on_message.call_count == 2

    assert ici.publish_command(MAC_TNG.upper(), "volume", {"level": 5})
    assert client.published == [
        (f"external/toniebox/{MAC_TNG.upper()}/app-control/volume", json.dumps({"level": 5}))
    ]
    await ici.disconnect()


async def test_no_tng_boxes(hass: HomeAssistant, fake_paho: type[FakePaho]) -> None:
    """Without a Toniebox 2 there is nothing to connect to."""
    ici = TonieboxIciClient(MagicMock(), hass.loop)
    await ici.connect("user-uuid", "token-1", [{"id": "tb2", "features": []}])
    assert not fake_paho.instances
    await ici.reconnect("token-2")
    assert not fake_paho.instances


async def test_integration_reconnects_after_token_refresh(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    fake_paho: type[FakePaho],
    freezer: FrozenDateTimeFactory,
) -> None:
    """End to end: broker rejects the token, the integration refreshes it and
    ICI reconnects; the proactive refresh timer also renews the connection."""
    listeners: list[Callable[[str], None]] = []
    tokens = iter(["token-2", "token-3", "token-4"])

    async def refresh() -> None:
        token = next(tokens)
        mock_client.access_token = token
        for listener in list(listeners):
            listener(token)

    mock_client.add_token_listener.side_effect = listeners.append
    mock_client.remove_token_listener.side_effect = listeners.remove
    mock_client.async_refresh_token.side_effect = refresh

    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    await _wait_for(_started(fake_paho, 1))
    client = fake_paho.instances[0]
    assert client.password == "token-1"
    client.on_connect(client, None, None, SUCCESS, None)

    # 1) Token rejected → immediate refresh → reconnect with the new token.
    client.on_connect(client, None, None, NOT_AUTHORIZED, None)
    await _wait_for(_started(fake_paho, 2))
    assert fake_paho.instances[1].password == "token-2"
    fake_paho.instances[1].on_connect(fake_paho.instances[1], None, None, SUCCESS, None)

    # 2) Proactive refresh shortly before the token expires.
    freezer.tick(mock_client.seconds_until_token_refresh.return_value + 1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    await _wait_for(_started(fake_paho, 3))
    assert fake_paho.instances[2].password == "token-3"

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert fake_paho.instances[2].stopped
    assert listeners == []


async def test_robustness(
    hass: HomeAssistant, fake_paho: type[FakePaho], caplog: pytest.LogCaptureFixture
) -> None:
    """Failures inside the client are contained and logged."""
    ici = TonieboxIciClient(MagicMock())  # loop taken from the running loop
    ici.on_token_refreshed("ignored")     # not connected yet → nothing to do
    boxes = BOXES + [{"id": "tb3", "features": ["tngSettings"]}]  # no MAC
    await ici.connect("user-uuid", "token-1", boxes)
    client = fake_paho.instances[0]
    client.on_connect(client, None, None, SUCCESS, None)
    assert len(client.subscribed) == 7  # only the box with a MAC
    ici._subscribe_all(None)

    # A broken publish is reported as "not sent".
    client.publish = MagicMock(side_effect=RuntimeError("socket closed"))
    assert not ici.publish_command(MAC_TNG.upper(), "volume", {"level": 1})

    # Teardown and setup errors are logged, never raised.
    client.loop_stop = MagicMock(side_effect=RuntimeError("thread gone"))
    await ici.connect("user-uuid", "token-2", BOXES)  # disconnects the old one
    assert fake_paho.instances[-1].password == "token-2"
    with patch.object(FakePaho, "tls_set_context", side_effect=OSError("no certs")):
        await ici.reconnect("token-3")
    assert "Failed to connect to ICI broker" in caplog.text

    # A failing refresh callback after an auth rejection is contained.
    ici._on_auth_failed = MagicMock(side_effect=RuntimeError("refresh failed"))
    await ici._handle_auth_failure(refresh=True)
    await ici.disconnect()
