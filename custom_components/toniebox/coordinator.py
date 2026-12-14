"""Data update coordinator for the Toniebox integration.

Fetches all households, Tonieboxes and Tonies from the Tonie Cloud REST /
GraphQL API once per poll and merges the ICI (MQTT) real-time push into the
same data, so every platform builds its entities from one place.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DOMAIN, UPDATE_INTERVAL_MINUTES,
    ICI_TOPIC_BATTERY, ICI_TOPIC_ONLINE, ICI_TOPIC_HEADPHONES, ICI_TOPIC_SETTINGS,
    ICI_TOPIC_PLAYBACK, ICI_TOPIC_VOLUME, ICI_TOPIC_BEDTIME,
    ICI_CMD_PLAYBACK, ICI_CMD_VOLUME, ICI_VOLUME_MAX_LEVEL,
    ICI_CMD_SLEEP_TIMER, ICI_CMD_SLEEP_NOW,
    SORT_BY_RANDOM, STORAGE_VERSION, STORAGE_KEY_SHUFFLE,
    is_tng_box,
)
from .ici_client import TonieboxIciClient
from .tonie_client import TonieCloudClient, TonieCloudAuthError, TonieCloudAPIError

_LOGGER = logging.getLogger(__name__)

type TonieboxConfigEntry = ConfigEntry[TonieboxDataUpdateCoordinator]


class TonieboxDataUpdateCoordinator(DataUpdateCoordinator[dict]):
    """Coordinator: fetches ALL data from Tonie Cloud + ICI real-time push."""

    config_entry: TonieboxConfigEntry

    def __init__(
        self, hass: HomeAssistant, client: TonieCloudClient, entry: TonieboxConfigEntry
    ) -> None:
        self.client = client
        self.entry = entry
        # bleColorId → preview thumbnail URL (GET /box-item-previews). Fetched
        # once during the first refresh, so the image platform needs no
        # network call of its own during setup.
        self.box_previews: dict[int, str] = {}
        self.ici_client: TonieboxIciClient | None = None
        self._token_refresh_unsub: CALLBACK_TYPE | None = None
        self._mac_to_tb: dict[str, tuple[str, str]] = {}  # mac → (hh_id, tb_id)
        # ── Shuffle on swap ──
        # Persisted per-Creative-Tonie toggle (tonie_id → bool).
        self.shuffle_enabled: dict[str, bool] = {}
        self._shuffle_store: Store | None = None
        # Last placed tonie per box (box_id → tonie_id | None), tracked in memory
        # to detect a *displacement* (one tonie replaced by a different one).
        self._last_placed: dict[str, str | None] = {}
        # ── Stale device cleanup ──
        # Incremented on every completed cloud poll; cleanup runs once per poll
        # (not on every ICI push, which also notifies coordinator listeners).
        self._poll_seq = 0
        self._cleanup_seq = -1
        super().__init__(
            hass, _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=UPDATE_INTERVAL_MINUTES),
        )

    async def _async_setup(self) -> None:
        """Fetch data that only has to be loaded once, before the first poll.

        Runs as part of async_config_entry_first_refresh(). The previews are
        optional (the image entity falls back to CDN thumbnails and the
        box's own imageUrl), so a failure here never blocks the setup.
        """
        try:
            items = await self.client.get_box_item_previews()
        except Exception as err:  # noqa: BLE001 - optional data
            _LOGGER.debug("Could not fetch Toniebox item previews: %s", err)
            return
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            color_id = item.get("bleColorId")
            thumbnail = item.get("thumbnail")
            if isinstance(color_id, int) and thumbnail:
                self.box_previews[color_id] = thumbnail

    # ── Shuffle on swap ────────────────────────────────────────────────────────

    async def async_load_shuffle(self) -> None:
        """Load persisted 'shuffle on swap' switch states from the Store."""
        self._shuffle_store = Store(
            self.hass, STORAGE_VERSION, f"{STORAGE_KEY_SHUFFLE}_{self.entry.entry_id}"
        )
        try:
            stored = await self._shuffle_store.async_load()
        except Exception:
            _LOGGER.warning("Could not load shuffle-on-swap state", exc_info=True)
            stored = None
        enabled = (stored or {}).get("shuffleEnabled")
        if isinstance(enabled, dict):
            self.shuffle_enabled = {k: bool(v) for k, v in enabled.items()}

    def is_shuffle_enabled(self, tonie_id: str) -> bool:
        """Return True if 'shuffle on swap' is active for this Creative Tonie."""
        return bool(self.shuffle_enabled.get(tonie_id))

    async def async_set_shuffle_enabled(self, tonie_id: str, enabled: bool) -> None:
        """Persist the 'shuffle on swap' toggle for a Creative Tonie."""
        self.shuffle_enabled[tonie_id] = enabled
        if self._shuffle_store:
            self._shuffle_store.async_delay_save(
                lambda: {"shuffleEnabled": self.shuffle_enabled}, 1
            )

    def _find_creative_tonie(self, tonie_id: str, data: dict) -> tuple[str | None, dict | None]:
        """Return (household_id, tonie_dict) for a Creative Tonie id, or (None, None)."""
        for hh_id, hh in (data or {}).get("households", {}).items():
            tonie = hh.get("creativetonies", {}).get(tonie_id)
            if tonie is not None:
                return hh_id, tonie
        return None, None

    def _note_placement(self, tb_id: str, current_tonie_id: str | None, data: dict) -> None:
        """Update last-placed tracking for a box and shuffle the displaced Tonie.

        A shuffle is only triggered when a Creative Tonie with the switch enabled
        (and ≥ 2 chapters) is replaced on a box by a *different* Tonie. Merely
        removing a Tonie (box goes empty) never triggers a shuffle, so you can
        pick a figure up and later put it back to continue where it left off.
        """
        old_tonie_id = self._last_placed.get(tb_id)
        self._last_placed[tb_id] = current_tonie_id

        if not current_tonie_id:
            return  # box emptied → removal only, never a shuffle
        if old_tonie_id is None:
            return  # first placement seen for this box → no predecessor
        if old_tonie_id == current_tonie_id:
            return  # no real change
        # old_tonie_id was displaced by a different tonie → maybe shuffle it
        if not self.is_shuffle_enabled(old_tonie_id):
            return
        hh_id, tonie = self._find_creative_tonie(old_tonie_id, data)
        if tonie is None:
            return  # not a Creative Tonie (content tonies/discs can't be reordered)
        chapter_count = tonie.get("chapter_count")
        if chapter_count is None:
            chapter_count = len(tonie.get("chapters", []))
        if chapter_count < 2:
            return
        self.hass.async_create_task(self._async_shuffle_on_swap(hh_id, old_tonie_id))

    def _process_placements(self, data: dict) -> None:
        """Feed the current placement of every box into the swap detector."""
        for hh in data.get("households", {}).values():
            for tb_id, tb in hh.get("tonieboxes", {}).items():
                placed = (tb.get("placement") or {}).get("tonie") or {}
                tonie_id = placed.get("id") if isinstance(placed, dict) else None
                self._note_placement(tb_id, tonie_id, data)

    async def _async_shuffle_on_swap(self, hh_id: str, tonie_id: str) -> None:
        """Shuffle a Creative Tonie's chapters after it was swapped out."""
        # Re-check right before executing — state/content may have changed.
        if not self.is_shuffle_enabled(tonie_id):
            return
        found_hh, tonie = self._find_creative_tonie(tonie_id, self.data or {})
        hh_id = found_hh or hh_id
        if tonie is None:
            return
        chapter_count = tonie.get("chapter_count")
        if chapter_count is None:
            chapter_count = len(tonie.get("chapters", []))
        if chapter_count < 2:
            return
        try:
            await self.client.sort_chapters(hh_id, tonie_id, SORT_BY_RANDOM)
            _LOGGER.info(
                "Auto-shuffled chapters of Creative Tonie %s after it was swapped out",
                tonie_id,
            )
            await self.async_request_refresh()
        except Exception as err:
            _LOGGER.warning("Auto-shuffle failed for Creative Tonie %s: %s", tonie_id, err)

    async def async_start_ici(self) -> None:
        """Start ICI MQTT connection for real-time TNG box data."""
        try:
            user_uuid = await self.client.get_user_uuid()
            if not user_uuid:
                _LOGGER.debug("No user UUID available, skipping ICI")
                return

            # Collect all TNG boxes with their MAC addresses
            all_boxes = []
            for hh_id, hh in self.data.get("households", {}).items():
                for tb_id, tb in hh.get("tonieboxes", {}).items():
                    mac = tb.get("mac_address") or ""
                    if mac:
                        self._mac_to_tb[mac.upper()] = (hh_id, tb_id)
                    all_boxes.append({
                        "id": tb_id,
                        "name": tb.get("name", tb_id),
                        "macAddress": mac,
                        "generation": tb.get("generation"),
                        "features": tb.get("features", []),
                    })

            tng_boxes = [b for b in all_boxes if is_tng_box(b)]
            if not tng_boxes:
                _LOGGER.debug("No TNG boxes found, ICI not needed")
                return

            self.ici_client = TonieboxIciClient(
                on_message_callback=self._on_ici_message,
                loop=asyncio.get_running_loop(),
                on_auth_failed=self._on_ici_auth_failed,
            )
            self.client.add_token_listener(self.ici_client.on_token_refreshed)
            # The ICI broker drops the session once the token it connected with
            # expires; paho's auto-reconnect then retries with that expired token
            # and is rejected. Refresh ahead of expiry so ICI always reconnects
            # with a valid token instead of waiting for the next REST poll.
            self.client.add_token_listener(self._schedule_token_refresh)
            self._schedule_token_refresh()

            token = self.client.access_token
            if token:
                await self.ici_client.connect(user_uuid, token, all_boxes)
                _LOGGER.info("ICI MQTT started for %d TNG boxes", len(tng_boxes))
        except Exception:
            _LOGGER.warning("Failed to start ICI MQTT", exc_info=True)

    @callback
    def _schedule_token_refresh(self, _token: str | None = None, delay: float | None = None) -> None:
        """(Re)arm the proactive token refresh timer."""
        if self._token_refresh_unsub:
            self._token_refresh_unsub()
        if delay is None:
            delay = max(10.0, self.client.seconds_until_token_refresh())
        self._token_refresh_unsub = async_call_later(
            self.hass, delay, self._async_proactive_token_refresh
        )

    async def _async_proactive_token_refresh(self, _now) -> None:
        """Refresh the access token before it expires (keeps ICI authorised)."""
        self._token_refresh_unsub = None
        try:
            # On success the token listeners fire, which re-arms this timer and
            # reconnects ICI with the new token.
            await self.client.async_refresh_token()
        except Exception:
            _LOGGER.debug("Proactive token refresh failed, retrying in 60s", exc_info=True)
            self._schedule_token_refresh(delay=60)

    async def async_stop_ici(self) -> None:
        """Stop ICI and the proactive token refresh (config entry unload)."""
        if self._token_refresh_unsub:
            self._token_refresh_unsub()
            self._token_refresh_unsub = None
        self.client.remove_token_listener(self._schedule_token_refresh)
        if self.ici_client:
            await self.ici_client.disconnect()
            self.client.remove_token_listener(self.ici_client.on_token_refreshed)

    async def _on_ici_auth_failed(self) -> None:
        """Called by the ICI client when the MQTT broker rejects the access token.

        Forces an immediate REST token refresh instead of waiting for the next
        poll cycle; the refresh notifies the ICI client's token listener, which
        reconnects with the new token.
        """
        try:
            await self.client.async_refresh_token()
        except Exception:
            _LOGGER.debug("Proactive token refresh after ICI auth failure failed", exc_info=True)

    @staticmethod
    def _parse_playback_state(payload: dict) -> dict:
        """Derive a media-player-friendly live playback state from an ICI
        playback/state payload.

        chapterUntilMs is an absolute epoch-ms timestamp for when the current
        chapter ends; combined with chapterDuration we compute the elapsed
        position *at message-receipt time* and store updated_at, so Home
        Assistant extrapolates the progress bar forward while playing and
        freezes it while paused.
        """
        now = datetime.now(timezone.utc)
        duration = payload.get("chapterDuration")
        until_ms = payload.get("chapterUntilMs")
        position_ms = payload.get("chapterPositionMs")
        position = None
        if isinstance(position_ms, (int, float)):
            # Paused: box reports an exact position within the chapter.
            position = position_ms / 1000
            if isinstance(duration, (int, float)):
                position = max(0.0, min(float(duration), position))
        elif isinstance(duration, (int, float)) and isinstance(until_ms, (int, float)):
            # Playing: derive elapsed from the chapter's absolute end timestamp.
            remaining = until_ms / 1000 - now.timestamp()
            position = max(0.0, min(float(duration), float(duration) - remaining))
        return {
            "paused": payload.get("paused"),
            "ended": payload.get("ended"),
            "blocked": payload.get("blocked"),
            "downloading": payload.get("downloading"),
            "chapter": payload.get("chapter"),
            "chapter_duration": duration,
            "position": position,
            "updated_at": now,
        }

    @staticmethod
    def _enrich_placed_tonie(tonie: dict, tb: dict, hh_data: dict) -> dict:
        """Fill name/image/type of an ICI-reported placed Tonie.

        ICI playback/state only carries the Tonie ID and is re-sent on every
        chapter change. Without this, each push would replace the enriched
        placement from the last poll with a bare {"id": ...}, so the current
        Tonie sensor drops to unknown until the follow-up refresh re-enriches it.
        """
        tonie_id = tonie.get("id")
        prev = (tb.get("placement") or {}).get("tonie") or {}
        known = (
            hh_data.get("creativetonies", {}).get(tonie_id)
            or hh_data.get("contenttonies", {}).get(tonie_id)
            or hh_data.get("discs", {}).get(tonie_id)
            or {}
        )
        base = dict(prev) if prev.get("id") == tonie_id else {}
        merged = {**base, **{k: v for k, v in tonie.items() if v}}
        merged["name"] = merged.get("name") or known.get("name")
        merged["imageUrl"] = merged.get("imageUrl") or known.get("image_url")
        return merged

    def _on_ici_message(self, mac: str, subtopic: str, payload: dict) -> None:
        """Handle an ICI MQTT message (called from the event loop)."""
        lookup_mac = mac.upper()
        tb_ref = self._mac_to_tb.get(lookup_mac)
        if not tb_ref:
            _LOGGER.debug("ICI message for unknown MAC %s", mac)
            return

        hh_id, tb_id = tb_ref
        data = self.data
        if not data:
            return

        tb = (
            data.get("households", {})
            .get(hh_id, {})
            .get("tonieboxes", {})
            .get(tb_id)
        )
        if not tb:
            return

        updated = False

        if subtopic == ICI_TOPIC_BATTERY and isinstance(payload, dict):
            battery = {
                "percent": payload.get("percent"),
                "raw": payload.get("raw"),
                "status": payload.get("status"),
            }
            tb["battery"] = battery
            # A Toniebox going offline sends a final battery payload with all
            # values null. Don't let that null out last_battery — keep the
            # last known-good reading so consumers (e.g. RestoreEntity-backed
            # sensors) don't lose it.
            if battery.get("percent") is not None or battery.get("raw") is not None:
                tb["last_battery"] = battery.copy()
            updated = True

        elif subtopic == ICI_TOPIC_ONLINE and isinstance(payload, dict):
            state = payload.get("onlineState")
            if state:
                tb["online_state"] = state
                if state == "connected":
                    tb["last_online_at"] = datetime.now(timezone.utc)
                updated = True

        elif subtopic == ICI_TOPIC_HEADPHONES and isinstance(payload, dict):
            tb["headphones"] = {
                "output": payload.get("speaker", {}).get("output") if isinstance(payload.get("speaker"), dict) else None,
                "connected": payload.get("connected", []),
            }
            updated = True

        elif subtopic == ICI_TOPIC_SETTINGS:
            tb["settings_applied"] = True
            updated = True

        elif subtopic == ICI_TOPIC_VOLUME and isinstance(payload, dict):
            # Live playback volume: {"level": N, "hardwarePercentage": P}.
            tb["volume"] = {
                "level": payload.get("level"),
                "hardware_percentage": payload.get("hardwarePercentage"),
            }
            updated = True

        elif subtopic == ICI_TOPIC_BEDTIME:
            # {"stl": {"state": "on"|"off"|"completed", "duration": <s>, "until": <epoch>}}
            stl = payload.get("stl") if isinstance(payload, dict) else None
            if isinstance(stl, dict):
                tb["sleep_timer"] = {
                    "state": stl.get("state"),
                    "duration": stl.get("duration"),
                    "until": stl.get("until"),
                    "alarm": stl.get("alarm"),
                }
            else:
                tb["sleep_timer"] = {}
            updated = True

        elif subtopic == ICI_TOPIC_PLAYBACK:
            # Verified against a live account: {"tonie": "<id>", "paused": bool,
            # "chapter": int, "chapterUntilMs": <epoch ms>, "chapterDuration":
            # <seconds>, "ended": bool, ...} — "tonie" is a flat ID string, not a
            # nested object. An empty/None payload means the Tonie was removed.
            if not payload:
                tb["placement"] = {}
                tb["playback_state"] = {}
            elif isinstance(payload, dict):
                raw_tonie = payload.get("tonie")
                if isinstance(raw_tonie, dict):
                    tonie = raw_tonie if raw_tonie.get("id") else None
                elif isinstance(raw_tonie, str) and raw_tonie:
                    tonie = {"id": raw_tonie}
                else:
                    flat_id = payload.get("tonieId") or payload.get("id")
                    tonie = {"id": flat_id} if flat_id else None
                if tonie:
                    tonie = self._enrich_placed_tonie(tonie, tb, data.get("households", {}).get(hh_id, {}))
                tb["placement"] = {"tonie": tonie} if tonie else {}
                tb["playback_state"] = self._parse_playback_state(payload)
                # Real-time swap detection: shuffle a displaced Creative Tonie.
                try:
                    self._note_placement(
                        tb_id, tonie.get("id") if tonie else None, data
                    )
                except Exception:
                    _LOGGER.warning("Shuffle-on-swap push processing failed", exc_info=True)
            updated = True
            # MQTT gives us the identity of the placed Tonie immediately, but not
            # chapters/cover art — request a full coordinator refresh so REST/
            # GraphQL (get_playback_info) fills in the rest shortly after.
            self.hass.async_create_task(self.async_request_refresh())

        if updated:
            tb["last_seen"] = datetime.now(timezone.utc)
            # The box dict was updated in place; only notify the entities.
            # async_set_updated_data() would also mark the cloud poll as
            # successful and restart the poll timer, so ICI pushes during a
            # REST outage would flip entities back to available, re-log the
            # outage on every poll and postpone the next poll indefinitely.
            self.async_update_listeners()

    # ── ICI app-control commands (mirror the official Tonies app) ──────────────

    def _ici_publish(self, mac: str, command_type: str, payload: dict) -> bool:
        """Send an app-control command to a box via the ICI broker.

        Commands are only ever sent from actions, so a command that cannot be
        delivered raises instead of silently doing nothing.
        """
        # State topics are delivered on the upper-case MAC; commands use the same.
        if (
            not self.ici_client
            or not mac
            or not self.ici_client.publish_command(mac.upper(), command_type, payload)
        ):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="ici_not_connected",
                translation_placeholders={"command": command_type},
            )
        return True

    def ici_playback_command(
        self, mac: str, action: str,
        chapter: int | None = None, ms: int | None = None,
    ) -> bool:
        """Play/pause/seek. action = 'start' | 'pause' | 'setPosition'."""
        payload: dict = {"action": action}
        if chapter is not None:
            payload["chapter"] = chapter
        if ms is not None:
            payload["ms"] = ms
        return self._ici_publish(mac, ICI_CMD_PLAYBACK, payload)

    def ici_set_volume_level(self, mac: str, level: int) -> bool:
        """Set the playback volume by discrete level (clamped to the box scale)."""
        level = max(0, min(ICI_VOLUME_MAX_LEVEL, int(level)))
        return self._ici_publish(mac, ICI_CMD_VOLUME, {"level": level})

    def ici_sleep_now(self, mac: str) -> bool:
        """Put the box to sleep immediately (it goes offline).

        Mirrors the official app: set a short sleep timer, then send `sleep`.
        Waking the box back up over the cloud is not possible.
        """
        self._ici_publish(mac, ICI_CMD_SLEEP_TIMER, {"state": "on", "duration": 300})
        return self._ici_publish(mac, ICI_CMD_SLEEP_NOW, {})

    def ici_set_sleep_timer(
        self,
        mac: str,
        seconds: int,
        alarm: dict | None = None,
        one_time_alarm: bool = False,
    ) -> bool:
        """Arm a sleep timer: the box falls asleep on its own after `seconds`.

        `seconds` is sent as a uint16 field, so it must stay below 65536
        (max 1092 minutes); larger values wrap on the box.

        `alarm` arms the alarm that fires when the timer ends, in the shape the
        official app sends: {"morningLight": bool, "tone": str, "volume": int}.
        Without it the box only ever gets a plain timer, never an alarm.
        """
        payload: dict = {"state": "on", "duration": int(seconds)}
        if one_time_alarm:
            payload["oneTimeAlarm"] = True
        if alarm:
            # the app sends this first; without it the box jumps to full volume
            self._ici_publish(mac, "alarm-preview", {"tone": None})
            payload["alarm"] = alarm
        return self._ici_publish(mac, ICI_CMD_SLEEP_TIMER, payload)

    def ici_cancel_sleep_timer(self, mac: str) -> bool:
        """Cancel a running sleep timer."""
        return self._ici_publish(mac, ICI_CMD_SLEEP_TIMER, {"state": "off"})

    async def _async_update_data(self) -> dict:
        """Poll the Tonie Cloud.

        Errors are raised, never logged here: DataUpdateCoordinator logs the
        first failure once as an error, marks all entities unavailable and
        logs once more when the cloud answers again.
        """
        try:
            result = await self._fetch_all()
        except TonieCloudAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="auth_failed",
            ) from err
        except Exception as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": _describe_error(err)},
            ) from err
        self._poll_seq += 1
        # Detect Tonie swaps from the freshly polled placement and, if enabled,
        # shuffle any displaced Creative Tonie. Never let this break the poll.
        try:
            self._process_placements(result)
        except Exception:
            _LOGGER.warning("Shuffle-on-swap poll processing failed", exc_info=True)
        return result

    # ── Stale device cleanup ───────────────────────────────────────────────────

    def active_device_identifiers(self) -> set[str]:
        """Return the device identifiers backed by the current cloud data."""
        active: set[str] = set()
        for hh_id, hh in (self.data or {}).get("households", {}).items():
            active.add(f"hh_{hh_id}")
            for tb_id in hh.get("tonieboxes", {}):
                active.add(f"tb_{tb_id}")
                active.add(f"tb_{tb_id}_headphones")
            for t_id in hh.get("creativetonies", {}):
                active.add(f"ct_{t_id}")
            for t_id in hh.get("contenttonies", {}):
                active.add(f"content_{t_id}")
            for d_id in hh.get("discs", {}):
                active.add(f"disc_{d_id}")
        return active

    def _cleanup_prefixes(self) -> tuple[str, ...]:
        """Identifier prefixes that may be cleaned up after this poll.

        A category is only eligible if its source was fetched successfully for
        every household; otherwise a missing item may just be an API hiccup.
        """
        data = self.data or {}
        households = data.get("households", {})
        if not data.get("households_ok") or not households:
            return ()

        def _ok(source: str) -> bool:
            return all(
                hh.get("sources_ok", {}).get(source) for hh in households.values()
            )

        prefixes: list[str] = ["hh_"]
        if _ok("tonieboxes"):
            prefixes.append("tb_")
        if _ok("creativetonies"):
            prefixes.append("ct_")
        if _ok("contenttonies"):
            prefixes.append("content_")
        if _ok("discs"):
            prefixes.append("disc_")
        return tuple(prefixes)

    @callback
    def async_remove_stale_devices(self) -> None:
        """Remove devices whose Tonie / Toniebox left the household.

        Without this, a Tonie removed in the Tonies app stays in Home Assistant
        forever as an "unavailable" device with unavailable entities.
        """
        if not self.last_update_success or self._cleanup_seq == self._poll_seq:
            return
        self._cleanup_seq = self._poll_seq

        prefixes = self._cleanup_prefixes()
        if not prefixes:
            return
        active = self.active_device_identifiers()
        dev_reg = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(dev_reg, self.entry.entry_id):
            idents = [i for d, i in device.identifiers if d == DOMAIN]
            if not idents or any(i in active for i in idents):
                continue
            if not all(i.startswith(prefixes) for i in idents):
                continue
            _LOGGER.info(
                "Removing device %s (%s): no longer part of the Tonie household",
                device.name_by_user or device.name, ", ".join(idents),
            )
            # A device belongs to a single config entry, so remove the device
            # itself. Detaching it via remove_config_entry_id is deprecated
            # and stops working in Home Assistant 2027.8.
            dev_reg.async_remove_device(device.id)

    async def _fetch_bedtime_schedules(
        self, hh_id: str, tb_id: str, box: dict, prev_tb: dict
    ) -> list:
        """Bedtime schedules of an alarm-capable box.

        Fetched on its own so a failing request never drops the box from the
        poll; the last known schedules are kept instead.
        """
        if "sleepTimerAlarm" not in box.get("features", []):
            return []
        try:
            schedules = await self.client.get_bedtime_schedules(hh_id, tb_id)
        except Exception as e:
            _LOGGER.debug("Could not fetch bedtime schedules for %s: %s", tb_id, e)
            return prev_tb.get("bedtime_schedules") or []
        return schedules if isinstance(schedules, list) else []

    async def _fetch_all(self) -> dict:
        result: dict = {
            "me": {},
            "households": {},
            "notifications": [],
            "system_notifications": [],
            "invitations": [],
            # True only if the household list itself was fetched successfully.
            # Used to decide whether stale devices may be removed safely.
            "households_ok": False,
        }

        # The household list comes first: without it there is nothing to
        # show, so a failure fails the whole poll (UpdateFailed → entities
        # unavailable) instead of returning an empty result. Asking for it
        # first also means an outage costs one request per poll, not five.
        households = await self.client.get_households()
        if not isinstance(households, list):
            raise TonieCloudAPIError(
                f"Unexpected household list: {type(households).__name__}"
            )
        result["households_ok"] = bool(households)

        # User profile
        try:
            result["me"] = await self.client.get_me()
        except Exception as e:
            _LOGGER.debug("Could not fetch /me: %s", e)

        # Notifications
        try:
            result["notifications"] = await self.client.get_notifications()
        except Exception as e:
            _LOGGER.debug("Could not fetch notifications: %s", e)

        # System notifications
        try:
            result["system_notifications"] = await self.client.get_system_notifications()
        except Exception as e:
            _LOGGER.debug("Could not fetch system notifications: %s", e)

        # Pending invitations
        try:
            result["invitations"] = await self.client.get_invitations()
        except Exception as e:
            _LOGGER.debug("Could not fetch invitations: %s", e)

        # Households + all nested data
        for hh in households:
            if not isinstance(hh, dict):
                continue
            hh_id = hh.get("id", "")
            if not hh_id:
                continue

            hh_data: dict = {
                "id": hh_id,
                "name": hh.get("name", hh_id),
                "creativetonies": {},
                "contenttonies": {},
                "discs": {},
                "tonieboxes": {},
                "children": [],
                "memberships": [],
                # Which sources were fetched completely in this poll. Devices of
                # a category are only cleaned up when its source succeeded, so a
                # transient API error never removes anything.
                "sources_ok": {
                    "creativetonies": False,
                    "contenttonies": False,
                    "discs": False,
                    "tonieboxes": False,
                },
            }

            # ── Creative Tonies ───────────────────────────────────────────────
            # GET /households/{hh}/creativetonies returns creative tonies.
            # In practice the API may also return content tonies / discs here
            # with an undocumented "type" field — handle that opportunistically
            # with flexible matching, then supplement with dedicated endpoints.
            try:
                all_tonies = await self.client.get_creative_tonies(hh_id)
                _LOGGER.debug("get_creative_tonies(%s): %d items", hh_id, len(all_tonies))
                for tonie in all_tonies:
                    if not isinstance(tonie, dict):
                        continue
                    t_id = tonie.get("id", "")
                    if not t_id:
                        continue

                    # Flexible type detection — the field is undocumented and
                    # its values vary.  Match substrings case-insensitively.
                    tonie_type_raw = (
                        tonie.get("type")
                        or tonie.get("tonieType")
                        or ""
                    ).lower()

                    chapters = [
                        {
                            "id": ch.get("id", ""),
                            "title": ch.get("title", ""),
                            "seconds": ch.get("seconds", 0),
                            "transcoding": ch.get("transcoding", False),
                        }
                        for ch in tonie.get("chapters", [])
                        if isinstance(ch, dict)
                    ]
                    image_url = (
                        tonie.get("imageUrl")
                        or tonie.get("image_url")
                        or tonie.get("image")
                    )

                    if "disc" in tonie_type_raw or tonie_type_raw in ("tonieplay",):
                        hh_data["discs"][t_id] = {
                            "id": t_id,
                            "name": tonie.get("name", t_id),
                            "image_url": image_url,
                            "household_id": hh_id,
                            "sales_id": tonie.get("salesId") or tonie.get("sales_id"),
                            "item_id": tonie.get("itemId") or tonie.get("item_id"),
                            "locked": tonie.get("locked", tonie.get("lock", False)),
                            "language": tonie.get("language"),
                            "toniebox_id": tonie.get("tonieboxId") or tonie.get("toniebox_id"),
                        }
                    elif "content" in tonie_type_raw:
                        hh_data["contenttonies"][t_id] = {
                            "id": t_id,
                            "name": tonie.get("name", t_id),
                            "image_url": image_url,
                            "household_id": hh_id,
                            "sales_id": tonie.get("salesId") or tonie.get("sales_id"),
                            "item_id": tonie.get("itemId") or tonie.get("item_id"),
                            "locked": tonie.get("locked", tonie.get("lock", False)),
                            "language": tonie.get("language"),
                            "chapters": chapters,
                            "chapter_count": len(chapters),
                            "total_seconds": sum(c["seconds"] for c in chapters),
                            "transcoding": tonie.get("transcoding", False),
                            "transcoding_errors": tonie.get("transcodingErrors", []),
                            "toniebox_id": tonie.get("tonieboxId") or tonie.get("toniebox_id"),
                            "tune_id": tonie.get("tuneId") or tonie.get("tune_id"),
                        }
                    else:
                        # "creative" or unknown type → creative tonie bucket
                        hh_data["creativetonies"][t_id] = {
                            "id": t_id,
                            "name": tonie.get("name", t_id),
                            "image_url": image_url,
                            "chapters": chapters,
                            "chapter_count": len(chapters),
                            "total_seconds": sum(c["seconds"] for c in chapters),
                            "household_id": hh_id,
                            "live": tonie.get("live", False),
                            "private": tonie.get("private", False),
                            "transcoding": tonie.get("transcoding", False),
                            "transcoding_errors": tonie.get("transcodingErrors", []),
                            "seconds_remaining": tonie.get("secondsRemaining"),
                            "seconds_present": tonie.get("secondsPresent"),
                            "chapters_remaining": tonie.get("chaptersRemaining"),
                            "chapters_present": tonie.get("chaptersPresent"),
                            "last_update": tonie.get("lastUpdate"),
                        }

                hh_data["sources_ok"]["creativetonies"] = True
            except Exception as e:
                # Debug only: a total outage already fails the poll above, and
                # DataUpdateCoordinator reports that once.
                _LOGGER.debug("Could not fetch creative tonies for %s: %s", hh_id, e)

            # ── Content Tonies, Discs & Placement via GraphQL ─────────────────
            # The official API doc states: "We use GraphQL for read-only requests".
            # The REST list endpoints for content tonies and discs return 404, and
            # the Toniebox REST response contains no placement data.
            # All three are available via GraphQL at /v2/graphql.
            try:
                # The GraphQL API uses Relay-style pagination: each "my*" query
                # returns a Connection type with edges[].node instead of a plain
                # list, capped at ~100 items per page. Field names verified via
                # schema introspection. Content tonies use `title` + `series {
                # name }` (there is no `name`), `lock` (not `locked`), and
                # `languageName`. Discs use `title`/`coverImageUrl`. The Toniebox
                # node has NO `placement` field — placement comes from ICI (see
                # _on_ici_message), so it is not queried here.
                async def _fetch_relay_all(field: str, node_selection: str) -> list:
                    """Fetch every node of a Relay-paginated `field` query,
                    following pageInfo.hasNextPage until it's exhausted."""
                    nodes: list = []
                    cursor: str | None = None
                    while True:
                        resp = await self.client.graphql_query(
                            f"""
                                query($cursor: String) {{
                                  {field}(first: 100, after: $cursor) {{
                                    pageInfo {{ hasNextPage endCursor }}
                                    edges {{ node {{ {node_selection} }} }}
                                  }}
                                }}
                            """,
                            {"cursor": cursor},
                        )
                        errors = resp.get("errors")
                        if errors:
                            _LOGGER.debug("GraphQL returned errors for %s: %s", field, errors)
                        connection = (resp.get("data") or {}).get(field)
                        if not isinstance(connection, dict):
                            # No usable data — treat as a failed fetch instead
                            # of an empty list (which would look like "all
                            # Tonies were removed").
                            raise TonieCloudAPIError(
                                f"GraphQL {field} returned no data: {errors}"
                            )
                        edges = connection.get("edges") or []
                        nodes.extend(
                            e["node"] for e in edges
                            if isinstance(e, dict) and isinstance(e.get("node"), dict)
                        )
                        page_info = connection.get("pageInfo") or {}
                        cursor = page_info.get("endCursor")
                        if not page_info.get("hasNextPage") or not cursor:
                            break
                    return nodes

                content_tonies = await _fetch_relay_all(
                    "myContentTonies",
                    """
                    id
                    householdId
                    title
                    imageUrl
                    coverUrl
                    lock
                    languageName
                    salesId
                    series { name }
                    chapters { id title seconds transcoding }
                    """,
                )

                # Content Tonies
                for tonie in content_tonies:
                    if tonie.get("householdId") != hh_id:
                        continue
                    t_id = tonie.get("id", "")
                    if not t_id or t_id in hh_data["contenttonies"]:
                        continue
                    chapters = [
                        {
                            "id": ch.get("id", ""),
                            "title": ch.get("title", ""),
                            "seconds": ch.get("seconds", 0),
                            "transcoding": ch.get("transcoding", False),
                        }
                        for ch in (tonie.get("chapters") or [])
                        if isinstance(ch, dict)
                    ]
                    series_name = (tonie.get("series") or {}).get("name")
                    hh_data["contenttonies"][t_id] = {
                        "id": t_id,
                        # title is the specific content name (e.g. "Schlummerjaguar
                        # - …"); series.name is the product line ("Schlummerbande").
                        "name": tonie.get("title") or series_name or t_id,
                        "series": series_name,
                        "image_url": tonie.get("imageUrl") or tonie.get("coverUrl"),
                        "household_id": hh_id,
                        "locked": tonie.get("lock", False),
                        "language": tonie.get("languageName"),
                        "chapters": chapters,
                        "chapter_count": len(chapters),
                        "total_seconds": sum(c["seconds"] for c in chapters),
                        "transcoding": False,
                        "transcoding_errors": [],
                        "tune_id": None,
                        "sales_id": tonie.get("salesId"),
                        "item_id": None,
                        "toniebox_id": None,
                    }

                hh_data["sources_ok"]["contenttonies"] = True

                # Discs — fetched separately so a failing myDiscs query keeps
                # the Content Tonies loaded above (and only blocks disc cleanup).
                try:
                    discs = await _fetch_relay_all(
                        "myDiscs",
                        """
                        id
                        householdId
                        title
                        coverImageUrl
                        discImageUrl
                        lock
                        language
                        salesId
                        """,
                    )
                    for disc in discs:
                        if disc.get("householdId") != hh_id:
                            continue
                        d_id = disc.get("id", "")
                        if not d_id or d_id in hh_data["discs"]:
                            continue
                        hh_data["discs"][d_id] = {
                            "id": d_id,
                            "name": disc.get("title") or d_id,
                            "image_url": disc.get("coverImageUrl") or disc.get("discImageUrl"),
                            "household_id": hh_id,
                            "locked": disc.get("lock", False),
                            "language": disc.get("language"),
                            "sales_id": disc.get("salesId"),
                            "item_id": None,
                            "toniebox_id": None,
                        }
                    hh_data["sources_ok"]["discs"] = True
                except Exception as e:
                    _LOGGER.debug("GraphQL discs query failed for %s: %s", hh_id, e)
            except Exception as e:
                _LOGGER.debug("GraphQL query failed for %s: %s", hh_id, e)

            _LOGGER.debug(
                "household %s: %d creative, %d content, %d discs",
                hh_id,
                len(hh_data["creativetonies"]),
                len(hh_data["contenttonies"]),
                len(hh_data["discs"]),
            )

            # Tonieboxes
            try:
                boxes = await self.client.get_tonieboxes(hh_id)
                for box in boxes:
                    b_id = box.get("id", "")
                    if not b_id:
                        continue

                    # Previous coordinator data for this box — holds the ICI
                    # real-time values (battery, online, placement) that REST/
                    # GraphQL don't reliably provide.
                    prev_tb = (
                        (self.data or {})
                        .get("households", {}).get(hh_id, {})
                        .get("tonieboxes", {}).get(b_id, {})
                    )

                    # REST API does not include placement, and GraphQL has no
                    # placement field on the Toniebox node. Fall back to the ICI
                    # real-time placement (set by _on_ici_message) so the currently
                    # placed Tonie survives a poll cycle instead of being wiped to {}.
                    placement = box.get("placement") or prev_tb.get("placement") or {}
                    placed_tonie = placement.get("tonie") or {}

                    # Normalize: API may return tonieId/tonie_id/id flat instead of
                    # a nested "tonie" sub-object.  Build a synthetic tonie dict and
                    # inject it back so all downstream code can use placement["tonie"].
                    if not placed_tonie.get("id"):
                        flat_id = (
                            placement.get("tonieId")
                            or placement.get("tonie_id")
                            or placement.get("id")
                        )
                        if flat_id:
                            placed_tonie = {
                                "id": flat_id,
                                "name": (
                                    placement.get("tonieName")
                                    or placement.get("name")
                                ),
                                "imageUrl": (
                                    placement.get("tonieImageUrl")
                                    or placement.get("imageUrl")
                                    or placement.get("image_url")
                                ),
                                "type": (
                                    placement.get("tonieType")
                                    or placement.get("type")
                                ),
                            }
                            placement = {**placement, "tonie": placed_tonie}

                    # Playback info — only fetch when a tonie is actively placed
                    playback_info: dict = {}
                    if placed_tonie and placed_tonie.get("id"):
                        try:
                            playback_info = await self.client.get_playback_info(
                                b_id, placed_tonie["id"]
                            )
                        except Exception as e:
                            _LOGGER.debug(
                                "Playback info not available for box %s: %s", b_id, e
                            )

                    # If placed tonie is not a known creative tonie, add it to
                    # contenttonies or discs (derived from placement + playback_info)
                    if isinstance(placed_tonie, dict) and placed_tonie.get("id"):
                        placed_id = placed_tonie["id"]
                        already_known = (
                            placed_id in hh_data["creativetonies"]
                            or placed_id in hh_data["contenttonies"]
                            or placed_id in hh_data["discs"]
                        )
                        if not already_known:
                            pi_type = (
                                playback_info.get("tonieType")
                                or playback_info.get("type")
                                or placed_tonie.get("type")
                                or placed_tonie.get("tonieType")
                                or "content"
                            ).lower()
                            image_url = (
                                playback_info.get("tonieImageUrl")
                                or playback_info.get("coverUrl")
                                or placed_tonie.get("imageUrl")
                                or placed_tonie.get("image_url")
                            )
                            # API: series = Tonie character name (e.g. "Benjamin Blümchen")
                            #      title  = content title (longer form)
                            name = (
                                placed_tonie.get("name")
                                or playback_info.get("series")
                                or playback_info.get("title")
                                or placed_id
                            )
                            _LOGGER.debug(
                                "Adding %s tonie %s (%s) from placement on box %s",
                                pi_type, placed_id, name, b_id,
                            )
                            entry = {
                                "id": placed_id,
                                "name": name,
                                "image_url": image_url,
                                "household_id": hh_id,
                                "toniebox_id": b_id,
                            }
                            if pi_type == "disc":
                                hh_data["discs"][placed_id] = {
                                    **entry,
                                    "locked": False,
                                    "language": None,
                                    "sales_id": None,
                                    "item_id": None,
                                }
                            else:
                                hh_data["contenttonies"][placed_id] = {
                                    **entry,
                                    "chapters": [],
                                    "chapter_count": 0,
                                    "total_seconds": 0,
                                    "locked": False,
                                    "language": None,
                                    "transcoding": False,
                                    "transcoding_errors": [],
                                    "tune_id": None,
                                    "sales_id": None,
                                    "item_id": None,
                                }

                    # Enrich placed tonie with name/image from known tonies
                    if isinstance(placed_tonie, dict) and placed_tonie.get("id"):
                        placed_id = placed_tonie["id"]
                        known = (
                            hh_data["creativetonies"].get(placed_id)
                            or hh_data["contenttonies"].get(placed_id)
                            or hh_data["discs"].get(placed_id)
                        )
                        if known:
                            placed_tonie["name"] = placed_tonie.get("name") or known.get("name")
                            placed_tonie["imageUrl"] = placed_tonie.get("imageUrl") or known.get("image_url")

                    # Preserve ICI real-time online state across REST polling
                    # (prev_tb was looked up above, before placement resolution).
                    ici_online = prev_tb.get("online_state")
                    rest_online = box.get("onlineState")
                    # Keep ICI value if REST returns "unsupported" or None
                    effective_online = (
                        ici_online
                        if ici_online in ("connected", "offline") and rest_online in (None, "unsupported")
                        else rest_online
                    )

                    hh_data["tonieboxes"][b_id] = {
                        # Identity
                        "id": b_id,
                        "name": box.get("name", b_id),
                        "household_id": hh_id,
                        "image_url": box.get("imageUrl") or box.get("image_url"),
                        "generation": box.get("generation"),
                        "product": box.get("product"),
                        "features": box.get("features", []),
                        # State
                        "online_state": effective_online,
                        # ICI real-time data (preserved across REST polling)
                        "battery": prev_tb.get("battery"),
                        "last_battery": prev_tb.get("last_battery"),
                        "last_online_at": prev_tb.get("last_online_at"),
                        "headphones": prev_tb.get("headphones"),
                        "offline_mode": box.get("offlineMode", False),
                        "firmware_version": box.get("firmwareVersion"),
                        "ssid": box.get("ssid"),
                        "ble_color_id": box.get("bleColorId"),
                        "mac_address": box.get("macAddress"),
                        "item_id": box.get("itemId"),
                        "last_seen": box.get("lastSeen") or box.get("last_seen"),
                        "settings_applied": box.get("settingsApplied", True),
                        "registered_at": box.get("registeredAt"),
                        # LED
                        "led_level": box.get("ledLevel"),
                        "lightring_brightness": box.get("lightringBrightness"),
                        # Bedtime (tng only)
                        "bedtime_lightring_brightness": box.get("bedtimeLightringBrightness"),
                        "bedtime_lightring_color": box.get("bedtimeLightringColor"),
                        "bedtime_max_volume": box.get("bedtimeMaxVolume"),
                        "bedtime_max_headphone_volume": box.get("bedtimeMaxHeadphoneVolume"),
                        # Playback behaviour
                        "skipping_enabled": box.get("skippingEnabled"),
                        "skipping_direction": box.get("skippingDirection"),
                        "scrubbing_enabled": box.get("scrubbingEnabled"),
                        # Volume limits
                        "max_volume": box.get("maxVolume"),
                        "max_headphone_volume": box.get("maxHeadphoneVolume"),
                        # Older boxes only
                        "accelerometer_enabled": box.get("accelerometerEnabled"),
                        "tap_direction": box.get("tapDirection"),
                        # Language / locale
                        "language": box.get("language"),
                        "timezone": box.get("timezone"),
                        "age_mode": box.get("ageMode"),
                        # Legacy / unchanged
                        "firmware": box.get("firmware", {}),
                        "placement": placement,
                        # Live playback state from ICI (position/chapter/paused);
                        # REST/GraphQL don't provide it, so carry it across polls.
                        "playback_state": prev_tb.get("playback_state") or {},
                        # Live playback volume from ICI (level/hardware %).
                        "volume": prev_tb.get("volume") or {},
                        # Live sleep-timer state from ICI (stl).
                        "sleep_timer": prev_tb.get("sleep_timer") or {},
                        "extras": box.get("extras", {}),
                        "playback_info": playback_info,
                        "bedtime_schedules": await self._fetch_bedtime_schedules(
                            hh_id, b_id, box, prev_tb
                        ),
                    }
                hh_data["sources_ok"]["tonieboxes"] = True
            except Exception as e:
                _LOGGER.debug("Could not fetch tonieboxes for %s: %s", hh_id, e)

            # Children
            try:
                hh_data["children"] = await self.client.get_children(hh_id)
            except Exception as e:
                _LOGGER.debug("Could not fetch children for %s: %s", hh_id, e)

            # Memberships
            try:
                hh_data["memberships"] = await self.client.get_memberships(hh_id)
            except Exception as e:
                _LOGGER.debug("Could not fetch memberships for %s: %s", hh_id, e)

            result["households"][hh_id] = hh_data

        return result


def _describe_error(err: BaseException) -> str:
    """Short text for an error whose str() may be empty (e.g. TimeoutError)."""
    text = str(err)
    return f"{type(err).__name__}: {text}" if text else type(err).__name__
