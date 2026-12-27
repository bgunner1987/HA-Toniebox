"""Data update coordinator for the Toniebox integration.

Fetches all households, Tonieboxes and Tonies from the Tonie Cloud REST /
GraphQL API once per poll and merges the ICI (MQTT) real-time push into the
same data, so every platform builds its entities from one place.
"""

from collections.abc import Awaitable
from datetime import datetime, timedelta
from http import HTTPStatus
import logging
from typing import override

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    ICI_CMD_PLAYBACK,
    ICI_CMD_SLEEP_NOW,
    ICI_CMD_SLEEP_TIMER,
    ICI_CMD_VOLUME,
    ICI_TOPIC_BATTERY,
    ICI_TOPIC_BEDTIME,
    ICI_TOPIC_HEADPHONES,
    ICI_TOPIC_ONLINE,
    ICI_TOPIC_PLAYBACK,
    ICI_TOPIC_SETTINGS,
    ICI_TOPIC_VOLUME,
    ICI_VOLUME_MAX_LEVEL,
    SORT_BY_RANDOM,
    STALE_DEVICE_POLLS,
    STORAGE_KEY_SHUFFLE,
    STORAGE_VERSION,
    UPDATE_INTERVAL_MINUTES,
    is_tng_box,
)
from .ici_client import TonieboxIciClient
from .models import CloudData, Household, IciBox, JsonObject, Source, Toniebox
from .parsing import (
    add_placed_tonie,
    add_rest_tonies,
    enrich_placed_tonie,
    json_objects,
    known_tonie,
    new_household,
    parse_battery,
    parse_content_tonie,
    parse_disc,
    parse_ici_tonie,
    parse_playback_state,
    parse_toniebox,
    parse_volume,
    placed_tonie_id,
)
from .tonie_client import (
    CLOUD_ERRORS,
    REQUEST_ERRORS,
    TonieCloudAPIError,
    TonieCloudAuthError,
    TonieCloudClient,
    TonieCloudConnectionError,
)

_LOGGER = logging.getLogger(__name__)

# The GraphQL API uses Relay-style pagination: each "my*" query returns a
# connection with edges[].node instead of a plain list, capped at ~100 items per
# page. Field names verified via schema introspection. Content Tonies use `title`
# + `series { name }` (there is no `name`), `lock` (not `locked`), and
# `languageName`. Discs use `title`/`coverImageUrl`. The Toniebox node has NO
# `placement` field; placement comes from ICI, so it is not queried here.
_CONTENT_TONIE_FIELDS = """
    id householdId title imageUrl coverUrl lock languageName salesId
    series { name }
    chapters { id title seconds transcoding }
"""
_DISC_FIELDS = """
    id householdId title coverImageUrl discImageUrl lock language salesId
"""

# Device identifier prefix of each source, see device_info.py.
SOURCE_PREFIXES: dict[Source, str] = {
    "tonieboxes": "tb_",
    "creativetonies": "ct_",
    "contenttonies": "content_",
    "discs": "disc_",
}

type TonieboxConfigEntry = ConfigEntry[TonieboxDataUpdateCoordinator]
type ShuffleStore = Store[dict[str, dict[str, bool]]]


class TonieboxDataUpdateCoordinator(DataUpdateCoordinator[CloudData]):
    """Coordinator: fetches ALL data from Tonie Cloud + ICI real-time push."""

    config_entry: TonieboxConfigEntry

    def __init__(
        self, hass: HomeAssistant, client: TonieCloudClient, entry: TonieboxConfigEntry
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=UPDATE_INTERVAL_MINUTES),
        )
        self.client = client
        # bleColorId → preview thumbnail URL (GET /box-item-previews). Fetched
        # once during the first refresh, so the image platform needs no
        # network call of its own during setup.
        self.box_previews: dict[int, str] = {}
        self.ici_client: TonieboxIciClient | None = None
        self._ici_wanted = False
        self._token_refresh_unsub: CALLBACK_TYPE | None = None
        self._mac_to_tb: dict[str, tuple[str, str]] = {}  # mac → (hh_id, tb_id)
        # ICI messages received while a poll is running, None otherwise.
        self._pushes_during_poll: list[tuple[str, str, JsonObject]] | None = None
        # ── Shuffle on swap ──
        # Persisted per-Creative-Tonie toggle (tonie_id → bool).
        self.shuffle_enabled: dict[str, bool] = {}
        self._shuffle_store: ShuffleStore = Store(
            hass, STORAGE_VERSION, f"{STORAGE_KEY_SHUFFLE}_{entry.entry_id}"
        )
        # Last placed tonie per box (box_id → tonie_id | None), tracked in memory
        # to detect a *displacement* (one tonie replaced by a different one).
        self._last_placed: dict[str, str | None] = {}
        # Sources whose last answer reported errors along with its items. What it
        # holds is shown, but a missing item says nothing.
        self._incomplete_sources: set[Source] = set()
        # Number of completed cloud polls. Listeners also run on every ICI push;
        # this tells them whether there is a new poll to look at.
        self.poll_count = 0
        # Device registry id -> successful polls in a row without the device
        self._missing_polls: dict[str, int] = {}

    @override
    async def _async_setup(self) -> None:
        """Fetch data that only has to be loaded once, before the first poll.

        Runs as part of async_config_entry_first_refresh(). The previews are
        optional (the image entity falls back to CDN thumbnails and the
        box's own imageUrl), so a failure here never blocks the setup.
        """
        try:
            items = await self.client.get_box_item_previews()
        except CLOUD_ERRORS as err:
            _LOGGER.debug("Could not fetch Toniebox item previews: %s", err)
            return
        for item in json_objects(items):
            color_id = item.get("bleColorId")
            thumbnail = item.get("thumbnail")
            if isinstance(color_id, int) and thumbnail:
                self.box_previews[color_id] = thumbnail

    # ── Shuffle on swap ────────────────────────────────────────────────────────

    async def async_load_shuffle(self) -> None:
        """Load persisted 'shuffle on swap' switch states from the Store."""
        try:
            stored = await self._shuffle_store.async_load()
        except HomeAssistantError, OSError, ValueError:
            _LOGGER.warning("Could not load shuffle-on-swap state", exc_info=True)
            return
        if stored:
            self.shuffle_enabled = dict(stored.get("shuffleEnabled", {}))

    def is_shuffle_enabled(self, tonie_id: str) -> bool:
        """Return True if 'shuffle on swap' is active for this Creative Tonie."""
        return self.shuffle_enabled.get(tonie_id, False)

    async def async_set_shuffle_enabled(self, tonie_id: str, enabled: bool) -> None:
        """Persist the 'shuffle on swap' toggle for a Creative Tonie."""
        self.shuffle_enabled[tonie_id] = enabled
        self._shuffle_store.async_delay_save(
            lambda: {"shuffleEnabled": self.shuffle_enabled}, 1
        )

    def _should_shuffle(self, hh_id: str, tonie_id: str, data: CloudData) -> bool:
        """Return True for an enabled Creative Tonie with more than one chapter.

        Content Tonies and discs can't be reordered.
        """
        household = data["households"].get(hh_id)
        tonie = household["creativetonies"].get(tonie_id) if household else None
        return (
            self.is_shuffle_enabled(tonie_id)
            and tonie is not None
            and len(tonie.get("chapters", [])) > 1
        )

    def _note_placement(self, box: Toniebox, data: CloudData) -> None:
        """Update last-placed tracking for a box and shuffle the displaced Tonie.

        A shuffle is only triggered when a Creative Tonie with the switch enabled
        (and ≥ 2 chapters) is replaced on a box by a *different* Tonie. Merely
        removing a Tonie (box goes empty) never triggers a shuffle, so you can
        pick a figure up and later put it back to continue where it left off.
        """
        hh_id = box["household_id"]
        current_tonie_id = placed_tonie_id(box)
        old_tonie_id = self._last_placed.get(box["id"])
        self._last_placed[box["id"]] = current_tonie_id
        if (
            current_tonie_id
            and old_tonie_id
            and current_tonie_id != old_tonie_id
            and self._should_shuffle(hh_id, old_tonie_id, data)
        ):
            self.config_entry.async_create_task(
                self.hass, self._async_shuffle_on_swap(hh_id, old_tonie_id)
            )

    def _process_placements(self, data: CloudData) -> None:
        """Feed the current placement of every box into the swap detector."""
        for household in data["households"].values():
            for box in household["tonieboxes"].values():
                self._note_placement(box, data)

    async def _async_shuffle_on_swap(self, hh_id: str, tonie_id: str) -> None:
        """Shuffle a Creative Tonie's chapters after it was swapped out."""
        # Re-check right before executing: state/content may have changed.
        if not self._should_shuffle(hh_id, tonie_id, self.data):
            return
        try:
            await self.client.sort_chapters(hh_id, tonie_id, SORT_BY_RANDOM)
        except CLOUD_ERRORS as err:
            _LOGGER.warning(
                "Auto-shuffle failed for Creative Tonie %s: %s", tonie_id, err
            )
            return
        _LOGGER.info(
            "Auto-shuffled chapters of Creative Tonie %s after it was swapped out",
            tonie_id,
        )
        await self.async_request_refresh()

    # ── ICI connection ────────────────────────────────────────────────────────

    async def async_start_ici(self) -> None:
        """Start the live connection; it follows the boxes of every later poll."""
        self._ici_wanted = True
        await self._async_sync_ici(self.data)

    async def _async_sync_ici(self, data: CloudData) -> None:
        """Make the ICI connection cover all TNG boxes of the account."""
        boxes: list[IciBox] = []
        for hh_id, household in data["households"].items():
            for tb_id, box in household["tonieboxes"].items():
                if not (mac := (box.get("mac_address") or "").upper()):
                    continue
                self._mac_to_tb[mac] = (hh_id, tb_id)
                if is_tng_box(box):
                    boxes.append({"name": box["name"], "mac": mac})

        if self.ici_client is not None:
            self.ici_client.update_boxes(boxes)
            return
        if not boxes:
            _LOGGER.debug("No TNG boxes found, ICI not needed")
            return
        try:
            user_uuid = await self.client.get_user_uuid()
        except Exception:
            # Live data is an extra and must never keep the cloud data away.
            _LOGGER.exception("Could not start the ICI connection")
            return
        if not self._ici_wanted:
            # The config entry was unloaded in the meantime.
            return
        token = self.client.access_token
        if not user_uuid or not token:
            _LOGGER.debug("No user UUID or token available, trying again later")
            return

        self.ici_client = TonieboxIciClient(
            self.hass, self._on_ici_message, self._on_ici_auth_failed
        )
        self.client.add_token_listener(self.ici_client.on_token_refreshed)
        # The ICI broker drops the session once the token it connected with
        # expires. Refresh ahead of expiry, so ICI always reconnects with a
        # valid token instead of waiting for the next REST poll.
        self.client.add_token_listener(self._schedule_token_refresh)
        self._schedule_token_refresh()
        await self.ici_client.connect(user_uuid, token, boxes)
        _LOGGER.debug("ICI MQTT started for %d TNG boxes", len(boxes))

    @callback
    def _schedule_token_refresh(
        self, _token: str | None = None, delay: float | None = None
    ) -> None:
        """(Re)arm the proactive token refresh timer."""
        if self._token_refresh_unsub:
            self._token_refresh_unsub()
        if delay is None:
            delay = max(10.0, self.client.seconds_until_token_refresh())
        self._token_refresh_unsub = async_call_later(
            self.hass, delay, self._async_proactive_token_refresh
        )

    async def _async_proactive_token_refresh(self, _now: datetime) -> None:
        """Refresh the access token before it expires (keeps ICI authorised)."""
        self._token_refresh_unsub = None
        # On success the token listeners fire, which re-arms this timer and
        # reconnects ICI with the new token.
        if not await self._async_try_refresh_token() and self._ici_wanted:
            self._schedule_token_refresh(delay=60)

    async def _on_ici_auth_failed(self) -> None:
        """Renew the access token after the MQTT broker rejected it.

        Forces an immediate REST token refresh instead of waiting for the next
        poll cycle; the refresh notifies the ICI client's token listener, which
        reconnects with the new token.
        """
        await self._async_try_refresh_token()

    async def _async_try_refresh_token(self) -> bool:
        """Refresh the access token; return False if it is worth another try.

        An outage is reported by the next poll.
        """
        try:
            await self.client.async_refresh_token()
        except TonieCloudAuthError as err:
            # Sending a rejected password again and again could lock the
            # account. The entry is reloaded once the user entered the new one.
            _LOGGER.debug("Login for ICI rejected: %s", err)
            self.config_entry.async_start_reauth(self.hass)
        except REQUEST_ERRORS as err:
            _LOGGER.debug("Token refresh for ICI failed: %s", err)
            return False
        return True

    async def async_stop_ici(self) -> None:
        """Stop ICI and the proactive token refresh (config entry unload)."""
        self._ici_wanted = False
        self.client.remove_token_listener(self._schedule_token_refresh)
        if self._token_refresh_unsub:
            self._token_refresh_unsub()
            self._token_refresh_unsub = None
        if self.ici_client:
            self.client.remove_token_listener(self.ici_client.on_token_refreshed)
            await self.ici_client.disconnect()

    # ── ICI messages ──────────────────────────────────────────────────────────

    @callback
    def _on_ici_message(
        self, mac: str, subtopic: str, payload: JsonObject | None
    ) -> None:
        """Merge a live value into the data and notify the entities."""
        payload = payload or {}
        # A running poll builds new data from what ICI had reported when it
        # started; it applies the messages it missed at the end.
        if self._pushes_during_poll is not None:
            self._pushes_during_poll.append((mac, subtopic, payload))
        _, previous = self._find_box(self.data, mac)
        previous_tonie_id = placed_tonie_id(previous) if previous else None
        box = self._apply_push(self.data, mac, subtopic, payload)
        if box is None:
            return

        if subtopic == ICI_TOPIC_PLAYBACK and (tonie_id := placed_tonie_id(box)):
            # Real-time swap detection: shuffle a displaced Creative Tonie. The
            # box is empty for a moment while the figures are swapped, so an
            # empty push must not make it forget which Tonie stood there.
            self._note_placement(box, self.data)
            # MQTT gives us the identity of the placed Tonie immediately, but
            # not chapters/cover art: request a full coordinator refresh so
            # REST (get_playback_info) fills in the rest shortly after.
            if tonie_id != previous_tonie_id:
                self.config_entry.async_create_task(
                    self.hass, self.async_request_refresh()
                )
        # The box dict was updated in place; only notify the entities.
        # async_set_updated_data() would also mark the cloud poll as
        # successful and restart the poll timer, so ICI pushes during a
        # REST outage would flip entities back to available, re-log the
        # outage on every poll and postpone the next poll indefinitely.
        self.async_update_listeners()

    def _find_box(
        self, data: CloudData, mac: str
    ) -> tuple[Household | None, Toniebox | None]:
        """Return the box with this MAC address and its household."""
        hh_id, tb_id = self._mac_to_tb.get(mac.upper(), ("", ""))
        household = data["households"].get(hh_id)
        return household, household["tonieboxes"].get(tb_id) if household else None

    def _apply_push(
        self, data: CloudData, mac: str, subtopic: str, payload: JsonObject
    ) -> Toniebox | None:
        """Write a live value into `data` and return the box it changed."""
        household, box = self._find_box(data, mac)
        if household is None or box is None:
            _LOGGER.debug("ICI message for an unknown box")
            return None

        if subtopic == ICI_TOPIC_BATTERY:
            battery = parse_battery(payload)
            box["battery"] = battery
            # A Toniebox going offline sends a final battery payload with all
            # values null. Keep the last known-good reading for the "last
            # battery" sensors.
            if battery["percent"] is not None or battery["raw"] is not None:
                box["last_battery"] = battery
        elif subtopic == ICI_TOPIC_ONLINE:
            if not (state := payload.get("onlineState")):
                return None
            box["online_state"] = state
            if state == "connected":
                box["last_online_at"] = dt_util.utcnow()
        elif subtopic == ICI_TOPIC_HEADPHONES:
            speaker = payload.get("speaker")
            box["headphones"] = {
                "output": speaker.get("output") if isinstance(speaker, dict) else None,
                "connected": list(json_objects(payload.get("connected"))),
            }
        elif subtopic == ICI_TOPIC_SETTINGS:
            box["settings_applied"] = True
        elif subtopic == ICI_TOPIC_VOLUME:
            box["volume"] = parse_volume(payload)
        elif subtopic == ICI_TOPIC_BEDTIME:
            timer = payload.get("stl")
            box["sleep_timer"] = (
                {
                    "state": timer.get("state"),
                    "duration": timer.get("duration"),
                    "until": timer.get("until"),
                    "alarm": timer.get("alarm"),
                }
                if isinstance(timer, dict)
                else {}
            )
        elif subtopic == ICI_TOPIC_PLAYBACK:
            self._apply_playback(household, box, payload)
        else:
            return None
        box["last_seen"] = dt_util.utcnow()
        return box

    @staticmethod
    def _apply_playback(
        household: Household, box: Toniebox, payload: JsonObject
    ) -> None:
        """Handle a playback/state push; an empty one means the box is empty."""
        previous = box.get("placement", {}).get("tonie", {})
        tonie = parse_ici_tonie(payload)
        if tonie is None:
            box["placement"] = {}
        else:
            if previous.get("id") == tonie["id"]:
                # Re-sent on every chapter change with nothing but the id: keep
                # what the last poll found out about the Tonie.
                tonie = {**previous, "id": tonie["id"]}
            enrich_placed_tonie(tonie, household)
            box["placement"] = {"tonie": tonie}
        box["playback_state"] = parse_playback_state(payload) if payload else {}
        if placed_tonie_id(box) != previous.get("id"):
            # Title and chapters belong to the Tonie that left the box.
            box["playback_info"] = {}

    # ── ICI app-control commands (mirror the official Tonies app) ──────────────

    async def _async_ici_publish(
        self, mac: str, command_type: str, payload: JsonObject
    ) -> None:
        """Send an app-control command to a box via the ICI broker.

        Commands are only ever sent from actions, so a command that cannot be
        delivered raises instead of silently doing nothing.
        """
        # State topics are delivered on the upper-case MAC; commands use the same.
        if (
            not mac
            or self.ici_client is None
            or not await self.ici_client.publish_command(
                mac.upper(), command_type, payload
            )
        ):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="ici_not_connected",
                translation_placeholders={"command": command_type},
            )

    async def async_ici_playback(
        self, mac: str, action: str, chapter: int | None = None
    ) -> None:
        """Play/pause/seek. action = 'start' | 'pause' | 'setPosition'."""
        payload: JsonObject = {"action": action}
        if chapter is not None:
            payload |= {"chapter": chapter, "ms": 0}
        await self._async_ici_publish(mac, ICI_CMD_PLAYBACK, payload)

    async def async_ici_set_volume_level(self, mac: str, level: int) -> None:
        """Set the playback volume by discrete level (clamped to the box scale)."""
        level = max(0, min(ICI_VOLUME_MAX_LEVEL, level))
        await self._async_ici_publish(mac, ICI_CMD_VOLUME, {"level": level})

    async def async_ici_sleep_now(self, mac: str) -> None:
        """Put the box to sleep immediately (it goes offline).

        Mirrors the official app: set a short sleep timer, then send `sleep`.
        Waking the box back up over the cloud is not possible.
        """
        await self._async_ici_publish(
            mac, ICI_CMD_SLEEP_TIMER, {"state": "on", "duration": 300}
        )
        await self._async_ici_publish(mac, ICI_CMD_SLEEP_NOW, {})

    async def async_ici_set_sleep_timer(
        self,
        mac: str,
        seconds: int,
        alarm: JsonObject | None = None,
        one_time_alarm: bool = False,
    ) -> None:
        """Arm a sleep timer: the box falls asleep on its own after `seconds`.

        `seconds` is sent as a uint16 field, so it must stay below 65536
        (max 1092 minutes); larger values wrap on the box.

        `alarm` arms the alarm that fires when the timer ends, in the shape the
        official app sends: {"morningLight": bool, "tone": str, "volume": int}.
        Without it the box only ever gets a plain timer, never an alarm.
        """
        payload: JsonObject = {"state": "on", "duration": seconds}
        if one_time_alarm:
            payload["oneTimeAlarm"] = True
        if alarm:
            # the app sends this first; without it the box jumps to full volume
            await self._async_ici_publish(mac, "alarm-preview", {"tone": None})
            payload["alarm"] = alarm
        await self._async_ici_publish(mac, ICI_CMD_SLEEP_TIMER, payload)

    async def async_ici_cancel_sleep_timer(self, mac: str) -> None:
        """Cancel a running sleep timer."""
        await self._async_ici_publish(mac, ICI_CMD_SLEEP_TIMER, {"state": "off"})

    # ── Cloud poll ────────────────────────────────────────────────────────────

    @override
    async def _async_update_data(self) -> CloudData:
        """Poll the Tonie Cloud.

        Errors are raised, never logged here: DataUpdateCoordinator logs the
        first failure once, marks all entities unavailable and logs once more
        when the cloud answers again.
        """
        self._pushes_during_poll = []
        try:
            result = await self._fetch_all()
            if self._ici_wanted:
                await self._async_sync_ici(result)
            for push in self._pushes_during_poll:
                self._apply_push(result, *push)
        except TonieCloudAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="auth_failed",
            ) from err
        except REQUEST_ERRORS as err:
            error = UpdateFailedUnreachable if _is_outage(err) else UpdateFailed
            raise error(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": _describe_error(err)},
            ) from err
        finally:
            self._pushes_during_poll = None
        self.poll_count += 1
        # Detect Tonie swaps from the freshly polled placement and, if enabled,
        # shuffle any displaced Creative Tonie.
        self._process_placements(result)
        return result

    async def _fetch_all(self) -> CloudData:
        """Fetch everything the entities show."""
        # The household list comes first: without it there is nothing to
        # show, so a failure fails the whole poll (UpdateFailed → entities
        # unavailable) instead of returning an empty result. Asking for it
        # first also means an outage costs one request per poll, not five.
        raw_households: object = await self.client.get_households()
        if not isinstance(raw_households, list):
            raise TonieCloudAPIError(
                f"Unexpected household list: {type(raw_households).__name__}"
            )

        result: CloudData = {
            "me": await _optional(
                self.client.get_me(), self.data["me"] if self.data else {}, "profile"
            ),
            "households": {},
            "notifications": await _optional(
                self.client.get_notifications(), None, "notifications"
            ),
            "system_notifications": await _optional(
                self.client.get_system_notifications(), None, "system notifications"
            ),
            "invitations": await _optional(
                self.client.get_invitations(), None, "invitations"
            ),
            "households_ok": bool(raw_households),
        }
        # GraphQL answers for the whole account, so ask once for all households.
        self._incomplete_sources.clear()
        content_tonies = await self._fetch_nodes(
            "myContentTonies", _CONTENT_TONIE_FIELDS, "contenttonies"
        )
        discs = await self._fetch_nodes("myDiscs", _DISC_FIELDS, "discs")

        for raw in json_objects(raw_households):
            if hh_id := raw.get("id"):
                result["households"][hh_id] = await self._fetch_household(
                    hh_id, raw.get("name") or hh_id, content_tonies, discs
                )
        return result

    async def _fetch_nodes(
        self, field: str, selection: str, source: Source
    ) -> list[JsonObject] | None:
        """Fetch every node of a GraphQL connection; None if that failed.

        The official API doc states: "We use GraphQL for read-only requests".
        The REST list endpoints for Content Tonies and discs return 404.
        """
        query = f"""
            query($cursor: String) {{
              {field}(first: 100, after: $cursor) {{
                pageInfo {{ hasNextPage endCursor }}
                edges {{ node {{ {selection} }} }}
              }}
            }}
        """
        nodes: list[JsonObject] = []
        cursor: str | None = None
        try:
            while True:
                resp = await self.client.graphql_query(query, {"cursor": cursor})
                connection = (resp.get("data") or {}).get(field)
                if errors := resp.get("errors"):
                    _LOGGER.debug("GraphQL errors for %s: %s", field, errors)
                    # Whatever failed is missing or null in the answer.
                    self._incomplete_sources.add(source)
                edges = (
                    connection.get("edges") if isinstance(connection, dict) else None
                )
                if not isinstance(connection, dict) or not isinstance(edges, list):
                    # A failed fetch must not look like an empty list, which
                    # would mean that all Tonies were removed.
                    return None
                nodes.extend(
                    node
                    for edge in json_objects(edges)
                    if isinstance(node := edge.get("node"), dict) and node.get("id")
                )
                page_info = connection.get("pageInfo") or {}
                cursor = page_info.get("endCursor")
                if not page_info.get("hasNextPage") or not cursor:
                    return nodes
        except REQUEST_ERRORS as err:
            _LOGGER.debug("GraphQL query %s failed: %s", field, err)
            return None

    async def _fetch_household(
        self,
        hh_id: str,
        name: str,
        content_tonies: list[JsonObject] | None,
        discs: list[JsonObject] | None,
    ) -> Household:
        """Fetch one household.

        A source that fails keeps the items of the last poll. They are marked
        as outdated in sources_ok, which makes their entities unavailable.
        """
        household = new_household(hh_id, name)
        sources_ok = household["sources_ok"]
        # self.data is only set once the first poll succeeded.
        previous = self.data["households"].get(hh_id) if self.data else None

        creative_tonies = await _optional(
            self.client.get_creative_tonies(hh_id), None, "Creative Tonies"
        )
        if creative_tonies is not None:
            add_rest_tonies(household, creative_tonies)
            sources_ok["creativetonies"] = True
        elif previous:
            household["creativetonies"] = previous["creativetonies"]

        if content_tonies is not None:
            for node in content_tonies:
                if node.get("householdId") == hh_id:
                    household["contenttonies"].setdefault(
                        node["id"], parse_content_tonie(node, hh_id)
                    )
            sources_ok["contenttonies"] = True
        elif previous:
            household["contenttonies"] = {
                **previous["contenttonies"],
                **household["contenttonies"],
            }

        if discs is not None:
            for node in discs:
                if node.get("householdId") == hh_id:
                    household["discs"].setdefault(node["id"], parse_disc(node, hh_id))
            sources_ok["discs"] = True
        elif previous:
            household["discs"] = {**previous["discs"], **household["discs"]}

        boxes = await _optional(self.client.get_tonieboxes(hh_id), None, "Tonieboxes")
        if boxes is not None:
            for raw in json_objects(boxes):
                if tb_id := raw.get("id"):
                    household["tonieboxes"][tb_id] = await self._fetch_box(
                        household,
                        raw,
                        previous["tonieboxes"].get(tb_id, {}) if previous else {},
                    )
            sources_ok["tonieboxes"] = True
        elif previous:
            household["tonieboxes"] = previous["tonieboxes"]

        household["children"] = await _optional(
            self.client.get_children(hh_id), None, "children"
        )
        household["memberships"] = await _optional(
            self.client.get_memberships(hh_id), None, "memberships"
        )
        return household

    async def _fetch_box(
        self, household: Household, raw: JsonObject, previous: Toniebox
    ) -> Toniebox:
        """Complete a box of the REST answer with playback info and schedules."""
        hh_id = household["id"]
        box = parse_toniebox(raw, hh_id, previous)
        tb_id = box["id"]

        if tonie := box["placement"].get("tonie"):
            box["playback_info"] = await _optional(
                self.client.get_playback_info(tb_id, tonie["id"]),
                {},
                "playback info",
            )
            if known_tonie(household, tonie["id"]) is None:
                add_placed_tonie(household, tonie, box["playback_info"], tb_id)
            enrich_placed_tonie(tonie, household)

        if "sleepTimerAlarm" in box["features"]:
            schedules = await _optional(
                self.client.get_bedtime_schedules(hh_id, tb_id), None, "schedules"
            )
            if schedules is not None:
                box["bedtime_schedules"] = list(json_objects(schedules))
        return box

    # ── Stale device cleanup ───────────────────────────────────────────────────

    def active_device_identifiers(self) -> set[str]:
        """Return the device identifiers backed by the current cloud data."""
        active: set[str] = set()
        for hh_id, household in self.data["households"].items():
            active.add(f"hh_{hh_id}")
            for tb_id in household["tonieboxes"]:
                active.add(f"tb_{tb_id}")
                active.add(f"tb_{tb_id}_headphones")
            active.update(f"ct_{t_id}" for t_id in household["creativetonies"])
            active.update(f"content_{t_id}" for t_id in household["contenttonies"])
            active.update(f"disc_{d_id}" for d_id in household["discs"])
        return active

    def _cleanup_prefixes(self) -> tuple[str, ...]:
        """Identifier prefixes that may be cleaned up after this poll.

        A category is only eligible if its source was fetched successfully for
        every household; otherwise a missing item may just be an API hiccup.
        """
        households = self.data["households"]
        if not self.data["households_ok"] or not households:
            return ()
        return (
            "hh_",
            *(
                prefix
                for source, prefix in SOURCE_PREFIXES.items()
                if source not in self._incomplete_sources
                and all(hh["sources_ok"][source] for hh in households.values())
            ),
        )

    @callback
    def async_remove_stale_devices(self) -> None:
        """Remove devices whose Tonie / Toniebox left the household.

        Without this, a Tonie removed in the Tonies app stays in Home Assistant
        forever as an "unavailable" device with unavailable entities. A single
        answer without it is not enough: names and automations would be lost.
        """
        prefixes = self._cleanup_prefixes()
        if not prefixes:
            return
        active = self.active_device_identifiers()
        dev_reg = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(
            dev_reg, self.config_entry.entry_id
        ):
            idents = [i for d, i in device.identifiers if d == DOMAIN]
            if not idents or any(i in active for i in idents):
                self._missing_polls.pop(device.id, None)
                continue
            if not all(i.startswith(prefixes) for i in idents):
                continue
            missing = self._missing_polls.get(device.id, 0) + 1
            if missing < STALE_DEVICE_POLLS:
                self._missing_polls[device.id] = missing
                continue
            self._missing_polls.pop(device.id, None)
            _LOGGER.info(
                "Removing device %s (%s): no longer part of the Tonie household",
                device.name_by_user or device.name,
                ", ".join(idents),
            )
            dev_reg.async_remove_device(device.id)


async def _optional[_T, _D](request: Awaitable[_T], default: _D, what: str) -> _T | _D:
    """Await a request whose failure must not fail the whole poll.

    Debug only: a total outage already fails the request for the households,
    and DataUpdateCoordinator reports that once. Rejected credentials are not
    caught, they have to start the reauthentication.
    """
    try:
        return await request
    except REQUEST_ERRORS as err:
        _LOGGER.debug("Could not fetch %s: %s", what, err)
        return default


def _is_outage(err: BaseException) -> bool:
    """Return True if the cloud is down, False if it refused the request."""
    if isinstance(err, aiohttp.ClientResponseError):
        return (
            err.status >= HTTPStatus.INTERNAL_SERVER_ERROR
            or err.status == HTTPStatus.TOO_MANY_REQUESTS
        )
    return isinstance(
        err, (TonieCloudConnectionError, aiohttp.ClientError, TimeoutError)
    )


def _describe_error(err: BaseException) -> str:
    """Short text for an error whose str() may be empty (e.g. TimeoutError)."""
    text = str(err)
    return f"{type(err).__name__}: {text}" if text else type(err).__name__
