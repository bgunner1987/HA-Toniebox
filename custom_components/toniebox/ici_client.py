"""ICI MQTT v5 client for real-time Toniebox data (TNG/TB2 only).

Connects to the Tonie Cloud ICI broker via MQTT v5 over WebSocket Secure (WSS)
and receives real-time push updates for battery, online state, and headphones.

One asyncio task owns the connection from the first attempt until disconnect().
There is never a second one, so neither a token refresh nor a dropped connection
can leave a stray client behind.
"""

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
import json
import logging
from types import TracebackType
from typing import Self, override
import uuid

import aiomqtt

from homeassistant.core import HomeAssistant
from homeassistant.util.ssl import client_context

from .const import (
    ICI_HOST,
    ICI_PORT,
    ICI_TOPIC_BATTERY,
    ICI_TOPIC_BEDTIME,
    ICI_TOPIC_HEADPHONES,
    ICI_TOPIC_ONLINE,
    ICI_TOPIC_PLAYBACK,
    ICI_TOPIC_SETTINGS,
    ICI_TOPIC_VOLUME,
)
from .models import IciBox, JsonObject

_LOGGER = logging.getLogger(__name__)

# Topics we subscribe to for each Toniebox
_SUBSCRIBE_TOPICS = (
    ICI_TOPIC_BATTERY,
    ICI_TOPIC_ONLINE,
    ICI_TOPIC_HEADPHONES,
    ICI_TOPIC_SETTINGS,
    ICI_TOPIC_PLAYBACK,
    ICI_TOPIC_VOLUME,
    ICI_TOPIC_BEDTIME,
)

_KEEPALIVE = 60
_RECONNECT_MIN_DELAY = 5.0
_RECONNECT_MAX_DELAY = 120.0
# A session that is closed earlier does not count as proof of a valid token.
_STABLE_SESSION = 30.0

# Reason codes of a CONNECT that was rejected because of the token.
_AUTH_FAILURE_CODES = frozenset({"bad user name or password", "not authorized"})


class _MqttClient(aiomqtt.Client):
    """An MQTT client that can be cancelled at any time.

    aiomqtt connects in an executor thread, which cannot be cancelled. Without
    this, a connection that is established after a timeout or after the config
    entry was unloaded would stay open for good.
    """

    @override
    async def __aenter__(self) -> Self:
        """Connect to the broker."""
        connecting = asyncio.ensure_future(super().__aenter__())
        try:
            await asyncio.wait({connecting})
        except asyncio.CancelledError:
            connecting.add_done_callback(self._drop)
            raise
        if connecting.exception():
            self._client.disconnect()
        return connecting.result()

    @override
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Disconnect from the broker."""
        # An error here would replace the cancellation that ends the connection,
        # and the config entry could never be unloaded.
        with contextlib.suppress(aiomqtt.MqttError):
            await super().__aexit__(exc_type, exc, tb)

    def _drop(self, connecting: asyncio.Future[Self]) -> None:
        """Close a connection nobody waits for any more."""
        if not connecting.cancelled():
            connecting.exception()
        self._client.disconnect()


class TonieboxIciClient:
    """MQTT v5 client for ICI real-time push data."""

    def __init__(
        self,
        hass: HomeAssistant,
        on_message: Callable[[str, str, JsonObject], None],
        on_auth_failed: Callable[[], Awaitable[None]],
    ) -> None:
        """Initialize the client; connect() starts it."""
        self._hass = hass
        self._on_message = on_message
        self._on_auth_failed = on_auth_failed
        self._user_uuid = ""
        self._token = ""
        self._boxes: list[IciBox] = []
        self._task: asyncio.Task[None] | None = None
        # The connected client, None while there is no connection.
        self._client: aiomqtt.Client | None = None
        # Set when the token or the boxes changed and the session has to be
        # built anew; ends the current session or the wait for the next one.
        self._restart = asyncio.Event()
        # Auth rejections since the last session that lasted. The first one is
        # usually just an expired token.
        self._auth_failures = 0
        # True once an outage was logged: further failures of the same outage
        # go to debug, and the next successful CONNECT is logged once.
        self._problem_logged = False

    @property
    def connected(self) -> bool:
        """Return True if currently connected to the ICI broker."""
        return self._client is not None

    async def connect(
        self, user_uuid: str, access_token: str, boxes: list[IciBox]
    ) -> None:
        """Keep a connection to the broker for these boxes from now on."""
        await self.disconnect()
        self._user_uuid = user_uuid
        self._token = access_token
        self._boxes = boxes
        self._task = self._hass.async_create_background_task(
            self._run(), "toniebox ICI connection"
        )

    async def disconnect(self) -> None:
        """Close the connection for good."""
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        await asyncio.wait({task})

    def on_token_refreshed(self, new_token: str) -> None:
        """Reconnect with a new access token.

        The broker drops a session when the token it was opened with expires.
        """
        self._token = new_token
        self._restart.set()

    def update_boxes(self, boxes: list[IciBox]) -> None:
        """Subscribe to boxes that joined the account later."""
        if {box["mac"] for box in boxes} != {box["mac"] for box in self._boxes}:
            self._restart.set()
        self._boxes = boxes

    async def publish_command(
        self, mac: str, command_type: str, payload: JsonObject
    ) -> bool:
        """Publish an app-control command to a Toniebox (QoS 1).

        Mirrors what the official Tonies app sends. Topic:
            external/toniebox/{MAC}/app-control/{command_type}
        The MAC must match the case used for subscriptions (upper-case, as the
        broker delivers state topics on the upper-case MAC). Returns True once
        the broker confirmed the command, False if it could not be delivered.
        """
        if self._client is None:
            _LOGGER.debug("ICI not connected, cannot send command %s", command_type)
            return False
        topic = f"external/toniebox/{mac}/app-control/{command_type}"
        try:
            await self._client.publish(topic, json.dumps(payload), qos=1)
        except aiomqtt.MqttError as err:
            _LOGGER.debug("ICI command %s not delivered: %s", topic, err)
            return False
        _LOGGER.debug("ICI PUBLISH %s: %s", topic, payload)
        return True

    # ── Connection ────────────────────────────────────────────────────────────

    async def _run(self) -> None:
        """Hold the connection until the task is cancelled."""
        delay = _RECONNECT_MIN_DELAY
        while True:
            self._restart.clear()
            try:
                async with self._create_client() as client:
                    await self._subscribe(client)
                    self._connection_established(client)
                    delay = _RECONNECT_MIN_DELAY
                    await self._listen(client)
                # The token or the boxes changed: connect again right away.
                continue
            except aiomqtt.MqttError as err:
                was_connected = self.connected
                self._client = None
                if _is_auth_failure(err):
                    await self._handle_auth_failure(err)
                    continue
                if was_connected:
                    _LOGGER.debug("ICI MQTT connection lost: %s", err)
                else:
                    self._log_problem("ICI MQTT connection failed: %s", err)
            except Exception:
                # Live data must come back by itself, whatever went wrong.
                _LOGGER.exception("Unexpected error in the ICI connection")
            finally:
                self._client = None
            await self._wait_for_restart(delay)
            delay = min(delay * 2, _RECONNECT_MAX_DELAY)

    def _create_client(self) -> aiomqtt.Client:
        """Create a client with the latest token."""
        return _MqttClient(
            ICI_HOST,
            ICI_PORT,
            username=self._user_uuid,
            password=self._token,
            identifier=f"{self._user_uuid}_ha_toniebox_{uuid.uuid4()}",
            protocol=aiomqtt.ProtocolVersion.V5,
            transport="websockets",
            websocket_path="/",
            keepalive=_KEEPALIVE,
            # Home Assistant's shared context: creating one reads the CA bundle
            # from disk, which must not happen in the event loop. This one offers
            # no ALPN protocol, which not every MQTT broker accepts.
            tls_context=client_context(),
        )

    async def _subscribe(self, client: aiomqtt.Client) -> None:
        """Subscribe to all relevant topics of all boxes."""
        for box in self._boxes:
            for subtopic in _SUBSCRIBE_TOPICS:
                await client.subscribe(
                    f"external/toniebox/{box['mac']}/{subtopic}", qos=1
                )
            _LOGGER.debug("ICI subscribed: %s", box["name"])

    def _connection_established(self, client: aiomqtt.Client) -> None:
        """Note a working connection."""
        self._client = client
        if self._problem_logged:
            self._problem_logged = False
            _LOGGER.info("ICI MQTT connection restored")
        else:
            # Reconnects with a fresh token happen every few minutes.
            _LOGGER.debug("ICI MQTT connected")

    async def _listen(self, client: aiomqtt.Client) -> None:
        """Handle messages until the connection has to be renewed."""

        async def receive() -> None:
            async for message in client.messages:
                self._handle_message(message)

        started = self._hass.loop.time()
        receiver = asyncio.ensure_future(receive())
        restart = asyncio.ensure_future(self._restart.wait())
        try:
            await asyncio.wait({receiver, restart}, return_when=asyncio.FIRST_COMPLETED)
            if receiver.done():
                receiver.result()
        finally:
            receiver.cancel()
            restart.cancel()
            if self._hass.loop.time() - started >= _STABLE_SESSION:
                self._auth_failures = 0

    async def _wait_for_restart(self, delay: float | None) -> None:
        """Wait for a new token or new boxes, at most `delay` seconds."""
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(delay):
                await self._restart.wait()

    async def _handle_auth_failure(self, err: aiomqtt.MqttError) -> None:
        """Ask for a fresh token once, then wait until there is one.

        Without asking, ICI would sit idle until the next scheduled token
        refresh. A fresh token that is rejected too is not renewed again, so a
        broker that keeps rejecting us can't drive a tight refresh loop.
        """
        self._auth_failures += 1
        if self._auth_failures == 1:
            _LOGGER.debug(
                "ICI MQTT token rejected (%s), most likely expired. "
                "Refreshing the access token and reconnecting",
                err,
            )
            if not self._restart.is_set():
                await self._on_auth_failed()
        else:
            self._log_problem(
                "ICI MQTT authentication failed (%s) even after a token "
                "refresh. Live updates are paused and resume with the "
                "next token refresh",
                err,
            )
        await self._wait_for_restart(None)

    def _log_problem(self, msg: str, *args: object) -> None:
        """Log a connection problem once per outage, then only at debug level."""
        level = logging.DEBUG if self._problem_logged else logging.INFO
        self._problem_logged = True
        _LOGGER.log(level, msg, *args)

    # ── Messages ──────────────────────────────────────────────────────────────

    def _handle_message(self, message: aiomqtt.Message) -> None:
        """Parse a message and hand it to the coordinator."""
        topic = message.topic.value
        # Topic format: external/toniebox/{MAC}/{subtopic}
        parts = topic.split("/", 3)
        if len(parts) < 4 or parts[0] != "external" or parts[1] != "toniebox":
            return
        try:
            payload = json.loads(message.payload) if message.payload else {}
        except ValueError:
            _LOGGER.debug("ICI: unparseable payload on %s", topic)
            return
        _LOGGER.debug("ICI message: %s → %s", topic, payload)
        try:
            self._on_message(
                parts[2], parts[3], payload if isinstance(payload, dict) else {}
            )
        except Exception:
            # One odd payload must not end the live updates of all boxes.
            _LOGGER.exception("Could not process the ICI message %s", parts[3])


def _is_auth_failure(err: aiomqtt.MqttError) -> bool:
    """Return True if the broker rejected the token."""
    # The reason why a running session was closed is only the cause of the error.
    return any(
        isinstance(error, aiomqtt.MqttCodeError)
        and str(error.rc).lower() in _AUTH_FAILURE_CODES
        for error in (err, err.__cause__)
    )
