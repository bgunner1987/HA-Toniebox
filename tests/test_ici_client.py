"""ICI (MQTT) connection handling: reconnect after a token refresh.

aiomqtt's client is replaced by FakeMqtt. A test decides how each connection
attempt ends (`outcomes`) and later drops the connection or sends messages.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Generator
import json
import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiomqtt
from freezegun.api import FrozenDateTimeFactory
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCode
import pytest

from homeassistant.core import HomeAssistant

from custom_components.toniebox import ici_client
from custom_components.toniebox.ici_client import TonieboxIciClient

from .conftest import MAC_TNG

from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

MAC = MAC_TNG.upper()
BOXES = [{"name": "Kinderzimmer", "mac": MAC}]
TOPICS = {
    f"external/toniebox/{MAC}/{topic}"
    for topic in (
        "metrics/battery",
        "online-state",
        "metrics/headphones",
        "settings-applied",
        "playback/state",
        "volume/state",
        "app-reply/bedtime-state",
    )
}


def _rejected(reason: str) -> aiomqtt.MqttCodeError:
    """The error aiomqtt raises for a CONNACK with this reason."""
    return aiomqtt.MqttCodeError(ReasonCode(PacketTypes.CONNACK, reason))


NOT_AUTHORIZED = _rejected("Not authorized")
SERVER_UNAVAILABLE = _rejected("Server unavailable")


class FakeMqtt:
    """Stand-in for the aiomqtt client."""

    instances: list[FakeMqtt] = []
    # How the next connection attempts end; None or no entry is a success.
    outcomes: list[Exception | None] = []

    def __init__(self, host: str, port: int, **kwargs: Any) -> None:
        self.host = host
        self.port = port
        self.kwargs = kwargs
        self.closed = False
        self.subscribed: list[tuple[str, int]] = []
        self.published: list[tuple[str, str, int]] = []
        self.publish_error: Exception | None = None
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self.messages = self._messages()
        FakeMqtt.instances.append(self)

    async def __aenter__(self) -> FakeMqtt:
        if FakeMqtt.outcomes and (error := FakeMqtt.outcomes.pop(0)):
            raise error
        return self

    async def __aexit__(self, *args: object) -> None:
        self.closed = True

    async def subscribe(self, topic: str, qos: int) -> None:
        self.subscribed.append((topic, qos))

    async def publish(self, topic: str, payload: str, qos: int) -> None:
        if self.publish_error:
            raise self.publish_error
        self.published.append((topic, payload, qos))

    async def _messages(self) -> AsyncIterator[MagicMock]:
        while True:
            item = await self._queue.get()
            if isinstance(item, Exception):
                raise item
            yield item

    def receive(self, topic: str, payload: bytes) -> None:
        """Deliver a message from the broker."""
        self._queue.put_nowait(MagicMock(topic=aiomqtt.Topic(topic), payload=payload))

    def drop(self, cause: Exception | None = None) -> None:
        """End the session from the broker's side."""
        error = aiomqtt.MqttError("Disconnected during message iteration")
        error.__cause__ = cause
        self._queue.put_nowait(error)


@pytest.fixture
def fake_mqtt() -> Generator[type[FakeMqtt]]:
    """Patch the MQTT client and shorten the pause before a new attempt."""
    FakeMqtt.instances = []
    FakeMqtt.outcomes = []
    with (
        patch.object(ici_client, "_MqttClient", FakeMqtt),
        patch.object(ici_client, "_RECONNECT_MIN_DELAY", 0.01),
        patch.object(ici_client, "_RECONNECT_MAX_DELAY", 0.02),
    ):
        yield FakeMqtt


async def _settle(seconds: float = 0) -> None:
    """Let the connection task run; `seconds` also lets it sit out a pause."""
    if seconds:
        await asyncio.sleep(seconds)
    for _ in range(30):
        await asyncio.sleep(0)


def _client(hass: HomeAssistant, on_auth_failed: AsyncMock | None = None) -> TonieboxIciClient:
    return TonieboxIciClient(hass, MagicMock(), on_auth_failed or AsyncMock())


def _own(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [
        r.getMessage() for r in caplog.records
        if r.name.startswith("custom_components.toniebox") and r.levelno >= level
    ]


async def test_connection_parameters(hass: HomeAssistant, fake_mqtt: type[FakeMqtt]) -> None:
    """The broker gets the user id, the token and a session of its own."""
    ici = _client(hass)
    await ici.connect("user-uuid", "token-1", BOXES)
    await _settle()
    client = fake_mqtt.instances[0]
    assert (client.host, client.port) == ("ici.tonie.cloud", 443)
    assert client.kwargs["username"] == "user-uuid"
    assert client.kwargs["password"] == "token-1"
    assert client.kwargs["identifier"].startswith("user-uuid_ha_toniebox_")
    assert client.kwargs["protocol"] is aiomqtt.ProtocolVersion.V5
    assert client.kwargs["transport"] == "websockets"
    assert client.kwargs["websocket_path"] == "/"
    assert client.kwargs["tls_context"].check_hostname
    assert set(client.subscribed) == {(topic, 1) for topic in TOPICS}
    await ici.disconnect()
    assert client.closed
    assert not ici.connected


async def test_reconnects_with_refreshed_token(
    hass: HomeAssistant, fake_mqtt: type[FakeMqtt], caplog: pytest.LogCaptureFixture
) -> None:
    """An expired token is refreshed once and ICI reconnects by itself."""
    caplog.set_level(logging.DEBUG)

    async def refresh() -> None:
        # What TonieCloudClient does after a refresh: notify the listeners.
        ici.on_token_refreshed("token-2")

    on_auth_failed = AsyncMock(side_effect=refresh)
    ici = _client(hass, on_auth_failed)
    await ici.connect("user-uuid", "token-1", BOXES)
    await _settle()
    assert ici.connected

    # The broker drops the session when the token expires, and the next attempt
    # presents the expired token and is rejected.
    fake_mqtt.outcomes = [NOT_AUTHORIZED]
    fake_mqtt.instances[0].drop()
    await _settle()
    assert not ici.connected
    await _settle(0.05)
    on_auth_failed.assert_awaited_once()
    assert [c.kwargs["password"] for c in fake_mqtt.instances] == ["token-1", "token-1", "token-2"]
    assert fake_mqtt.instances[0].closed
    assert ici.connected
    # An expired token is routine: nothing above debug level.
    assert not _own(caplog, logging.INFO)

    await ici.disconnect()
    assert fake_mqtt.instances[2].closed


async def test_session_closed_as_not_authorized(
    hass: HomeAssistant, fake_mqtt: type[FakeMqtt]
) -> None:
    """A broker that names the reason of the disconnect saves an attempt."""
    async def refresh() -> None:
        ici.on_token_refreshed("token-2")

    ici = _client(hass, AsyncMock(side_effect=refresh))
    await ici.connect("user-uuid", "token-1", BOXES)
    await _settle()
    fake_mqtt.instances[0].drop(NOT_AUTHORIZED)
    await _settle()
    assert [c.kwargs["password"] for c in fake_mqtt.instances] == ["token-1", "token-2"]
    await ici.disconnect()


async def test_kicked_right_after_connect(
    hass: HomeAssistant, fake_mqtt: type[FakeMqtt]
) -> None:
    """A broker that takes the token and then drops us can't drive a refresh loop."""
    async def refresh() -> None:
        ici.on_token_refreshed(f"token-{len(fake_mqtt.instances) + 1}")

    on_auth_failed = AsyncMock(side_effect=refresh)
    ici = _client(hass, on_auth_failed)
    await ici.connect("user-uuid", "token-1", BOXES)
    for _ in range(5):
        await _settle(0.03)
        fake_mqtt.instances[-1].drop(NOT_AUTHORIZED)
    await _settle(0.03)
    assert on_auth_failed.await_count == 1
    assert len(fake_mqtt.instances) == 2

    # The next scheduled refresh resumes; a session that lasted counts as success.
    with patch.object(ici_client, "_STABLE_SESSION", 0):
        ici.on_token_refreshed("token-3")
        await _settle()
        assert ici.connected
        fake_mqtt.instances[-1].drop(NOT_AUTHORIZED)
        await _settle()
    assert on_auth_failed.await_count == 2
    assert ici.connected
    await ici.disconnect()


async def test_token_refresh_renews_connection(
    hass: HomeAssistant, fake_mqtt: type[FakeMqtt]
) -> None:
    """A new token replaces the running session, never adds a second one."""
    ici = _client(hass)
    await ici.connect("user-uuid", "token-1", BOXES)
    await _settle()
    ici.on_token_refreshed("token-2")
    ici.on_token_refreshed("token-3")
    await _settle()
    assert [c.kwargs["password"] for c in fake_mqtt.instances] == ["token-1", "token-3"]
    assert [c.closed for c in fake_mqtt.instances] == [True, False]
    assert ici.connected
    await ici.disconnect()


async def test_rejected_fresh_token_waits_for_next_refresh(
    hass: HomeAssistant, fake_mqtt: type[FakeMqtt], caplog: pytest.LogCaptureFixture
) -> None:
    """A rejected fresh token pauses ICI (one message) until the next refresh."""
    caplog.set_level(logging.INFO)

    async def refresh() -> None:
        ici.on_token_refreshed("token-2")

    on_auth_failed = AsyncMock(side_effect=refresh)
    ici = _client(hass, on_auth_failed)
    # The broker rejects the fresh token as well (e.g. broker trouble).
    fake_mqtt.outcomes = [NOT_AUTHORIZED, _rejected("Bad user name or password")]
    await ici.connect("user-uuid", "token-1", BOXES)
    await _settle(0.05)
    assert on_auth_failed.await_count == 1  # no refresh loop
    assert len(fake_mqtt.instances) == 2    # suspended, no reconnect
    messages = _own(caplog, logging.INFO)
    assert len(messages) == 1
    assert "even after a token refresh" in messages[0]

    # The next token refresh (proactive timer or REST poll) resumes ICI.
    caplog.clear()
    ici.on_token_refreshed("token-3")
    await _settle()
    assert fake_mqtt.instances[2].kwargs["password"] == "token-3"
    assert ici.connected
    assert _own(caplog, logging.INFO) == ["ICI MQTT connection restored"]
    await ici.disconnect()


async def test_connection_failures_logged_once(
    hass: HomeAssistant, fake_mqtt: type[FakeMqtt], caplog: pytest.LogCaptureFixture
) -> None:
    """Repeated broker failures give one message and one 'restored' message."""
    caplog.set_level(logging.INFO)
    ici = _client(hass)
    fake_mqtt.outcomes = [SERVER_UNAVAILABLE] * 5
    await ici.connect("user-uuid", "token-1", BOXES)
    await _settle(0.2)
    assert len(fake_mqtt.instances) == 6
    messages = _own(caplog, logging.INFO)
    assert len(messages) == 2
    assert messages[0].startswith("ICI MQTT connection failed: ")
    assert "Server unavailable" in messages[0]
    assert messages[1] == "ICI MQTT connection restored"
    assert not _own(caplog, logging.WARNING)
    await ici.disconnect()


async def test_pause_between_attempts_grows(
    hass: HomeAssistant, fake_mqtt: type[FakeMqtt]
) -> None:
    """A broker that is down is asked less and less often."""
    ici = _client(hass)
    fake_mqtt.outcomes = [SERVER_UNAVAILABLE] * 7
    pauses: list[float | None] = []

    async def pause(delay: float | None) -> None:
        pauses.append(delay)

    with (
        patch.object(ici, "_wait_for_restart", pause),
        patch.object(ici_client, "_RECONNECT_MIN_DELAY", 5.0),
        patch.object(ici_client, "_RECONNECT_MAX_DELAY", 120.0),
    ):
        await ici.connect("user-uuid", "token-1", BOXES)
        await _settle()
        assert pauses == [5.0, 10.0, 20.0, 40.0, 80.0, 120.0, 120.0]
        # A connection that worked starts from the short pause again.
        fake_mqtt.instances[-1].drop()
        await _settle()
        assert pauses[-1] == 5.0
        await ici.disconnect()


async def test_unexpected_disconnect_reconnects(
    hass: HomeAssistant, fake_mqtt: type[FakeMqtt]
) -> None:
    """A dropped connection is rebuilt with the latest token."""
    ici = _client(hass)
    await ici.connect("user-uuid", "token-1", BOXES)
    await _settle()
    fake_mqtt.instances[0].drop(SERVER_UNAVAILABLE)
    await _settle()
    assert not ici.connected
    assert len(fake_mqtt.instances) == 1  # only after a pause
    ici._token = "token-9"
    await _settle(0.05)
    assert fake_mqtt.instances[1].kwargs["password"] == "token-9"
    assert ici.connected
    await ici.disconnect()


async def test_new_box_is_subscribed(hass: HomeAssistant, fake_mqtt: type[FakeMqtt]) -> None:
    """A box that joins the account later is subscribed, a known one is not again."""
    ici = _client(hass)
    await ici.connect("user-uuid", "token-1", BOXES)
    await _settle()
    ici.update_boxes([{"name": "Umbenannt", "mac": MAC}])
    await _settle()
    assert len(fake_mqtt.instances) == 1
    ici.update_boxes([*BOXES, {"name": "Neu", "mac": "11:22:33:44:55:66"}])
    await _settle()
    assert len(fake_mqtt.instances) == 2
    assert len(fake_mqtt.instances[1].subscribed) == 14
    await ici.disconnect()


async def test_messages_and_commands(hass: HomeAssistant, fake_mqtt: type[FakeMqtt]) -> None:
    """Messages are parsed and handed over; commands are published."""
    on_message = MagicMock()
    ici = TonieboxIciClient(hass, on_message, AsyncMock())
    assert not await ici.publish_command(MAC, "playback", {})  # not connected yet
    await ici.connect("user-uuid", "token-1", BOXES)
    await _settle()
    client = fake_mqtt.instances[0]

    client.receive(f"external/toniebox/{MAC_TNG}/metrics/battery", b'{"percent": 80}')
    client.receive("other/topic/x/y", b"{}")
    client.receive("external/toniebox/short", b"{}")
    client.receive(f"external/toniebox/{MAC_TNG}/online-state", b"not json")
    client.receive(f"external/toniebox/{MAC_TNG}/playback/state", b"")
    client.receive(f"external/toniebox/{MAC_TNG}/playback/state", b"null")
    await _settle()
    assert [call.args for call in on_message.call_args_list] == [
        (MAC_TNG, "metrics/battery", {"percent": 80}),
        (MAC_TNG, "playback/state", {}),
        (MAC_TNG, "playback/state", {}),
    ]

    assert await ici.publish_command(MAC, "volume", {"level": 5})
    assert client.published == [
        (f"external/toniebox/{MAC}/app-control/volume", json.dumps({"level": 5}), 1)
    ]
    # A command the broker never confirmed is reported as "not sent".
    client.publish_error = aiomqtt.MqttError("Operation timed out")
    assert not await ici.publish_command(MAC, "volume", {"level": 1})
    await ici.disconnect()
    assert not await ici.publish_command(MAC, "volume", {"level": 1})


async def test_robustness(
    hass: HomeAssistant, fake_mqtt: type[FakeMqtt], caplog: pytest.LogCaptureFixture
) -> None:
    """Failures inside the client are contained and logged."""
    on_message = MagicMock(side_effect=[KeyError("odd"), None])
    ici = TonieboxIciClient(hass, on_message, AsyncMock())
    await ici.disconnect()               # nothing to stop yet
    ici.on_token_refreshed("ignored")    # not connected yet → nothing to do
    assert not fake_mqtt.instances
    fake_mqtt.outcomes = [RuntimeError("no such thing")]
    await ici.connect("user-uuid", "token-1", BOXES)
    await _settle(0.05)
    assert "Unexpected error in the ICI connection" in caplog.text
    assert fake_mqtt.instances[1].kwargs["password"] == "token-1"

    # A message that can't be processed does not end the live updates.
    for _ in range(2):
        fake_mqtt.instances[1].receive(f"external/toniebox/{MAC}/online-state", b"{}")
    await _settle()
    assert "Could not process the ICI message" in caplog.text
    assert not [message for message in _own(caplog, logging.INFO) if MAC in message]
    assert on_message.call_count == 2
    assert ici.connected

    # A second connect() replaces the first connection.
    await ici.connect("user-uuid", "token-2", BOXES)
    await _settle()
    assert [c.closed for c in fake_mqtt.instances] == [False, True, False]
    await ici.disconnect()


async def test_integration_reconnects_after_token_refresh(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_client: MagicMock,
    fake_mqtt: type[FakeMqtt],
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
    mock_client.remove_token_listener.side_effect = lambda cb: (
        listeners.remove(cb) if cb in listeners else None
    )
    mock_client.async_refresh_token.side_effect = refresh

    # 1) Token rejected → immediate refresh → reconnect with the new token.
    fake_mqtt.outcomes = [NOT_AUTHORIZED]
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    await _settle()
    assert [c.kwargs["password"] for c in fake_mqtt.instances] == ["token-1", "token-2"]
    assert config_entry.runtime_data.ici_client.connected

    # Live values arrive in the entities, commands leave through the broker.
    fake_mqtt.instances[1].receive(f"external/toniebox/{MAC}/metrics/battery", b'{"percent": 42}')
    await _settle()
    assert hass.states.get("sensor.kinderzimmer_current_battery").state == "42"
    await hass.services.async_call(
        "media_player", "media_pause", {"entity_id": "media_player.kinderzimmer"}, blocking=True
    )
    assert fake_mqtt.instances[1].published == [
        (f"external/toniebox/{MAC}/app-control/playback", '{"action": "pause"}', 1)
    ]

    # 2) Proactive refresh shortly before the token expires.
    freezer.tick(mock_client.seconds_until_token_refresh.return_value + 1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    await _settle()
    assert fake_mqtt.instances[2].kwargs["password"] == "token-3"

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert all(c.closed for c in fake_mqtt.instances[1:])
    assert listeners == []


# ── The real aiomqtt client ───────────────────────────────────────────────────


@pytest.fixture
async def real_client(hass: HomeAssistant, socket_enabled: None) -> ici_client._MqttClient:
    """The client class on top of aiomqtt; nothing listens on its port."""
    return ici_client._MqttClient("127.0.0.1", 1, transport="websockets", websocket_path="/")


async def test_cancelled_while_connecting(real_client: ici_client._MqttClient) -> None:
    """Unloading during a connection attempt neither waits nor leaves a socket."""
    connected = asyncio.Event()

    async def slow_connect(self: aiomqtt.Client) -> aiomqtt.Client:
        await connected.wait()
        return self

    with (
        patch.object(aiomqtt.Client, "__aenter__", slow_connect),
        patch.object(real_client._client, "disconnect") as disconnect,
    ):
        task = asyncio.ensure_future(real_client.__aenter__())
        await _settle()
        task.cancel()
        await asyncio.wait({task}, timeout=1)
        assert task.cancelled()
        disconnect.assert_not_called()
        connected.set()  # The thread gets its connection after all.
        await _settle()
        disconnect.assert_called_once()


async def test_failed_connect_closes_socket(real_client: ici_client._MqttClient) -> None:
    """A CONNECT that is never answered must not keep its socket."""
    with (
        patch.object(aiomqtt.Client, "__aenter__", AsyncMock(side_effect=aiomqtt.MqttError("timeout"))),
        patch.object(real_client._client, "disconnect") as disconnect,
        pytest.raises(aiomqtt.MqttError),
    ):
        await real_client.__aenter__()
    disconnect.assert_called_once()


async def test_cancel_survives_failing_disconnect(real_client: ici_client._MqttClient) -> None:
    """A disconnect that times out must not swallow the cancellation."""
    with (
        patch.object(aiomqtt.Client, "__aenter__", AsyncMock(return_value=real_client)),
        patch.object(aiomqtt.Client, "__aexit__", AsyncMock(side_effect=aiomqtt.MqttError("timeout"))),
    ):
        async def session() -> None:
            async with real_client:
                await asyncio.Event().wait()

        task = asyncio.ensure_future(session())
        await _settle()
        task.cancel()
        await asyncio.wait({task}, timeout=1)
    assert task.cancelled()
