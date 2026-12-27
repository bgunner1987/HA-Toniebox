"""Media Player platform — one per Creative Tonie + one per Toniebox."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any, override

from homeassistant.components.media_player import (
    BrowseMedia,
    MediaClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.translation import (
    async_get_cached_translations,
    async_get_translations,
)

from .const import DOMAIN, ICI_VOLUME_MAX_LEVEL, SORT_OPTIONS, is_tng_box
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .entity import (
    BoxEntity,
    CreativeTonieEntity,
    async_add_item_entities,
    cloud_action,
)
from .models import PlaybackState, Volume
from .parsing import json_objects, known_tonie, led_is_on

# Send one action at a time to the Tonie Cloud / ICI broker.
PARALLEL_UPDATES = 1

# English fallbacks for the "common" translation strings (see translations/*.json).
_DEFAULT_STRINGS = {
    "no_chapters": "No chapters",
    "chapter_summary": "{count} chapters · {minutes} min",
    "no_tonie_placed": "No Tonie placed",
    "chapter_number": "Chapter {number}",
    "chapters": "Chapters",
}


def _translate(hass: HomeAssistant, key: str, **placeholders: object) -> str:
    """Return a runtime string in the user's language (English if missing)."""
    cached = async_get_cached_translations(hass, hass.config.language, "common", DOMAIN)
    template = cached.get(f"component.{DOMAIN}.common.{key}") or _DEFAULT_STRINGS[key]
    return template.format(**placeholders)


def _unsupported_media(media_id: str) -> ServiceValidationError:
    """Return the error for a media ID the player doesn't know."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="unsupported_media",
        translation_placeholders={"media_id": media_id},
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TonieboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the media players."""
    coordinator = entry.runtime_data
    # Load the "common" strings so entities can translate runtime text.
    await async_get_translations(hass, hass.config.language, "common", {DOMAIN})
    async_add_item_entities(
        entry,
        async_add_entities,
        {
            "creativetonies": lambda hh_id, t_id: [
                CreativeToniePlayer(coordinator, hh_id, t_id)
            ],
            "tonieboxes": lambda hh_id, tb_id: [
                TonieboxPlayer(coordinator, hh_id, tb_id)
            ],
        },
    )


# ── Creative Tonie Player ─────────────────────────────────────────────────────


class CreativeToniePlayer(CreativeTonieEntity, MediaPlayerEntity):
    """Media player representing a Creative Tonie (chapters, cover art)."""

    _attr_name = None  # entity name = device name
    _attr_media_content_type = MediaType.MUSIC
    _attr_media_image_remotely_accessible = True
    _attr_supported_features = (
        MediaPlayerEntityFeature.BROWSE_MEDIA | MediaPlayerEntityFeature.PLAY_MEDIA
    )

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, t_id: str
    ) -> None:
        """Initialize the player."""
        super().__init__(coordinator, hh_id, t_id)
        self._attr_unique_id = f"ct_{t_id}_player"

    @property
    @override
    def state(self) -> MediaPlayerState:
        """Return whether the Tonie holds chapters."""
        if self._tonie.get("transcoding"):
            return MediaPlayerState.BUFFERING
        if self._tonie.get("chapters"):
            return MediaPlayerState.ON
        return MediaPlayerState.IDLE

    @property
    def _total_minutes(self) -> float:
        """Playing time of all chapters."""
        return round(self._tonie.get("total_seconds", 0) / 60, 1)

    @property
    @override
    def media_title(self) -> str:
        """Return a summary of the chapters."""
        chapters = self._tonie.get("chapters")
        if not chapters:
            return _translate(self.hass, "no_chapters")
        return _translate(
            self.hass,
            "chapter_summary",
            count=len(chapters),
            minutes=self._total_minutes,
        )

    @property
    @override
    def media_image_url(self) -> str | None:
        """Return the picture of the Tonie."""
        return self._tonie.get("image_url")

    @override
    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """List the Tonie's chapters (read-only; a Creative Tonie can't play)."""
        return BrowseMedia(
            title=self._tonie.get("name") or _translate(self.hass, "chapters"),
            media_class=MediaClass.DIRECTORY,
            media_content_type="chapters",
            media_content_id="chapters",
            can_play=False,
            can_expand=True,
            children=[
                BrowseMedia(
                    title=chapter["title"]
                    or _translate(self.hass, "chapter_number", number=index + 1),
                    media_class=MediaClass.TRACK,
                    media_content_type=MediaType.MUSIC,
                    media_content_id=f"chapter:{chapter['id'] or index}",
                    can_play=False,
                    can_expand=False,
                )
                for index, chapter in enumerate(self._tonie.get("chapters", []))
            ],
            children_media_class=MediaClass.TRACK,
            thumbnail=self._tonie.get("image_url"),
        )

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any]:
        """Return the details."""
        tonie = self._tonie
        return {
            "household_id": self._hh_id,
            "tonie_id": self._item_id,
            "chapter_count": tonie.get("chapter_count", 0),
            "total_minutes": self._total_minutes,
            "transcoding": tonie.get("transcoding", False),
            "live": tonie.get("live", False),
            "private": tonie.get("private", False),
            "chapters": [
                {
                    "id": chapter["id"],
                    "title": chapter["title"],
                    "duration_seconds": chapter["seconds"],
                    "transcoding": chapter["transcoding"],
                }
                for chapter in tonie.get("chapters", [])
            ],
        }

    @cloud_action
    @override
    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Sort ("sort:<mode>") or delete ("clear") the chapters."""
        client = self.coordinator.client
        if media_id == "clear":
            await client.clear_chapters(self._hh_id, self._item_id)
        elif media_id.startswith("sort:") and media_id[5:] in SORT_OPTIONS:
            await client.sort_chapters(self._hh_id, self._item_id, media_id[5:])
        else:
            raise _unsupported_media(media_id)
        await self.coordinator.async_request_refresh()


# ── Toniebox Player ───────────────────────────────────────────────────────────


class TonieboxPlayer(BoxEntity, MediaPlayerEntity):
    """Media player representing a physical Toniebox.

    Shows the currently placed Tonie and live playback position when available.
    """

    _attr_name = None
    _attr_media_content_type = MediaType.MUSIC
    _attr_media_image_remotely_accessible = True

    # Live playback control (play/pause/skip/volume) works only over ICI, which
    # is exclusive to the Toniebox 2 (TNG). Classic boxes get no controls.
    _TNG_FEATURES = (
        MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.NEXT_TRACK
        | MediaPlayerEntityFeature.PREVIOUS_TRACK
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_STEP
        # TURN_OFF = put to sleep. TURN_ON = resume playback (the box cannot be
        # woken from sleep over the cloud, so it is a no-op while offline). Both
        # are advertised so media_player.toggle works — the toggle service
        # requires TURN_ON and TURN_OFF together (used by e.g. Bubble Card).
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.TURN_ON
        # Browse the placed Tonie's chapters and jump to any of them.
        | MediaPlayerEntityFeature.BROWSE_MEDIA
        | MediaPlayerEntityFeature.PLAY_MEDIA
    )

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, tb_id: str
    ) -> None:
        """Initialize the player."""
        super().__init__(coordinator, hh_id, tb_id)
        self._attr_unique_id = f"tb_{tb_id}_player"

    @property
    @override
    def supported_features(self) -> MediaPlayerEntityFeature:
        """Only a Toniebox 2 can be controlled remotely."""
        if is_tng_box(self._tb):
            return self._TNG_FEATURES
        return MediaPlayerEntityFeature(0)

    @property
    def _playback(self) -> PlaybackState:
        """Live playback state pushed via ICI (position/chapter/paused)."""
        return self._tb.get("playback_state", {})

    @property
    def _chapter(self) -> int | None:
        """0-based index of the current chapter, None if it is not known."""
        chapter = self._playback.get("chapter")
        return chapter if isinstance(chapter, int) and chapter >= 0 else None

    def _tonie_name(self) -> str | None:
        """Return the name of the placed Tonie."""
        tonie = self._placed_tonie
        if name := tonie.get("name"):
            return name
        household = self._household
        known = known_tonie(household, tonie.get("id")) if household else None
        return known.get("name") if known else None

    def _chapter_titles(self) -> list[str]:
        """Titles of the placed Tonie's chapters, "" for a chapter without one.

        Prefers the box's playback_info, falls back to the known Tonie
        (Creative Tonies carry their own chapter list).
        """
        chapters: object = self._tb.get("playback_info", {}).get("chapters")
        if not chapters and (household := self._household):
            known = known_tonie(household, self._placed_tonie.get("id"))
            chapters = known.get("chapters") if known else None
        return [
            chapter.get("title") or chapter.get("tuneTitle") or ""
            for chapter in json_objects(chapters)
        ]

    @property
    @override
    def state(self) -> MediaPlayerState:
        """Return the playback state."""
        # A box that is offline (e.g. put to sleep) reads as OFF.
        if self._tb.get("online_state") == "offline":
            return MediaPlayerState.OFF
        if not self._placed_tonie:
            if self._tb.get("last_seen"):
                return MediaPlayerState.ON
            return MediaPlayerState.OFF
        if self._playback.get("ended"):
            return MediaPlayerState.IDLE
        if self._playback.get("paused"):
            return MediaPlayerState.PAUSED
        return MediaPlayerState.PLAYING

    @property
    @override
    def media_title(self) -> str | None:
        """Main line: the current chapter (what's playing right now)."""
        if not self._placed_tonie:
            return _translate(self.hass, "no_tonie_placed")
        if (chapter := self._chapter) is None:
            # No live chapter info yet — fall back to the tonie's own name.
            return self._tonie_name() or self._placed_tonie.get("id")
        titles = self._chapter_titles()
        if chapter < len(titles) and titles[chapter]:
            return titles[chapter]
        # chapter is 0-based; show a human-friendly 1-based number.
        return _translate(self.hass, "chapter_number", number=chapter + 1)

    @property
    @override
    def media_artist(self) -> str | None:
        """Secondary line: the Tonie figure name (e.g. 'Rubie')."""
        return self._tonie_name()

    @property
    @override
    def media_image_url(self) -> str | None:
        """Return the picture of the placed Tonie."""
        return self._placed_tonie.get("imageUrl")

    @property
    @override
    def media_position(self) -> int | None:
        """Elapsed seconds within the current chapter (from ICI live state)."""
        position = self._playback.get("position")
        return None if position is None else int(position)

    @property
    @override
    def media_duration(self) -> int | None:
        """Duration of the current chapter in seconds (from ICI live state)."""
        duration = self._playback.get("chapter_duration")
        return None if duration is None else int(duration)

    @property
    @override
    def media_position_updated_at(self) -> datetime | None:
        """When media_position was last measured — lets HA extrapolate the bar."""
        return self._playback.get("updated_at")

    # ── Volume ────────────────────────────────────────────────────────────────

    @property
    def _volume(self) -> Volume:
        """Live playback volume pushed via ICI."""
        return self._tb.get("volume", {})

    @property
    @override
    def volume_level(self) -> float | None:
        """Current playback volume as 0.0 to 1.0 (from the box's live hardware %)."""
        if (percentage := self._volume.get("hardware_percentage")) is not None:
            return max(0.0, min(1.0, percentage / 100))
        if (level := self._volume.get("level")) is not None:
            return max(0.0, min(1.0, level / ICI_VOLUME_MAX_LEVEL))
        return None

    # ── Controls (published to the ICI broker, mirroring the Tonies app) ───────

    @override
    async def async_media_play(self) -> None:
        """Resume playback."""
        await self.coordinator.async_ici_playback(self._mac, "start")

    @override
    async def async_media_pause(self) -> None:
        """Pause playback."""
        await self.coordinator.async_ici_playback(self._mac, "pause")

    def _current_chapter(self) -> int:
        """Return the 0-based chapter to skip from."""
        if (chapter := self._chapter) is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="chapter_unknown"
            )
        return chapter

    @override
    async def async_media_next_track(self) -> None:
        """Skip to the next chapter."""
        await self.coordinator.async_ici_playback(
            self._mac, "setPosition", self._current_chapter() + 1
        )

    @override
    async def async_media_previous_track(self) -> None:
        """Skip to the previous chapter; nothing happens in the first one."""
        if chapter := self._current_chapter():
            await self.coordinator.async_ici_playback(
                self._mac, "setPosition", chapter - 1
            )

    @override
    async def async_set_volume_level(self, volume: float) -> None:
        """Set the volume to the closest level of the box."""
        await self.coordinator.async_ici_set_volume_level(
            self._mac, round(volume * ICI_VOLUME_MAX_LEVEL)
        )

    @override
    async def async_volume_up(self) -> None:
        """Turn the volume up by one level."""
        level = self._volume.get("level") or 0
        await self.coordinator.async_ici_set_volume_level(self._mac, level + 1)

    @override
    async def async_volume_down(self) -> None:
        """Turn the volume down by one level."""
        level = self._volume.get("level") or 0
        await self.coordinator.async_ici_set_volume_level(self._mac, level - 1)

    @override
    async def async_turn_off(self) -> None:
        """Put the Toniebox to sleep (it goes offline)."""
        await self.coordinator.async_ici_sleep_now(self._mac)

    @override
    async def async_turn_on(self) -> None:
        """Resume playback.

        The box can't be woken from sleep over the cloud, so this only has an
        effect while it is awake; it exists mainly so media_player.toggle is
        available (that service needs TURN_ON and TURN_OFF).
        """
        await self.coordinator.async_ici_playback(self._mac, "start")

    # ── Chapter browsing / jumping ─────────────────────────────────────────────

    @override
    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """Expose the placed Tonie's chapters as a browsable list.

        The box addresses chapters 0-based, so the media_content_id carries the
        0-based index while the label shows a human-friendly 1-based number.
        """
        children = []
        for index, chapter_title in enumerate(self._chapter_titles()):
            title = chapter_title or _translate(
                self.hass, "chapter_number", number=index + 1
            )
            children.append(
                BrowseMedia(
                    # Mark the chapter that is playing right now.
                    title=f"▶ {title}" if index == self._chapter else title,
                    media_class=MediaClass.TRACK,
                    media_content_type=MediaType.MUSIC,
                    media_content_id=f"chapter:{index}",
                    can_play=True,
                    can_expand=False,
                )
            )
        return BrowseMedia(
            title=self._placed_tonie.get("name") or _translate(self.hass, "chapters"),
            media_class=MediaClass.DIRECTORY,
            media_content_type="chapters",
            media_content_id="chapters",
            can_play=False,
            can_expand=True,
            children=children,
            children_media_class=MediaClass.TRACK,
        )

    @override
    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Jump to a chapter selected from the browse list (media_id 'chapter:N').

        N is the box's 0-based chapter index (see async_browse_media).
        """
        kind, _, index = media_id.partition(":")
        if kind != "chapter" or not index.isdecimal():
            raise _unsupported_media(media_id)
        await self.coordinator.async_ici_playback(self._mac, "setPosition", int(index))

    @property
    @override
    def extra_state_attributes(self) -> Mapping[str, Any]:
        """Return the details."""
        box = self._tb
        chapter = self._chapter
        attributes: dict[str, Any] = {
            "household_id": self._hh_id,
            "toniebox_id": self._item_id,
            "led": led_is_on(box),
            # The API has no such setting; kept for existing templates.
            "skip_mute_detection": False,
            "last_seen": box.get("last_seen"),
            "firmware": box.get("firmware", {}),
            "placement": box.get("placement", {}),
            # 1-based for humans; the box reports a 0-based chapter internally.
            "current_chapter": None if chapter is None else chapter + 1,
            "paused": self._playback.get("paused"),
        }
        if playback_info := box.get("playback_info"):
            attributes["playback_info"] = playback_info
        return attributes
