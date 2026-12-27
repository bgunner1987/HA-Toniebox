"""Typed data of the Toniebox integration.

``JsonObject`` is an unvalidated object from the Tonie Cloud. ``parsing.py``
turns those into the typed dictionaries below, which are what the coordinator
holds and the entities read.
"""

from datetime import datetime
from typing import Any, Literal, TypedDict

type JsonObject = dict[str, Any]

# The parts of a household that are fetched on their own. Each one can fail
# without failing the whole poll, see Household["sources_ok"].
type Source = Literal["creativetonies", "contenttonies", "discs", "tonieboxes"]


class Chapter(TypedDict):
    """A chapter of a Creative or Content Tonie."""

    id: str
    title: str
    seconds: float
    transcoding: bool


class Tonie(TypedDict, total=False):
    """What Creative Tonies, Content Tonies and Content Discs have in common."""

    id: str
    name: str
    image_url: str | None
    household_id: str


class TonieWithChapters(Tonie, total=False):
    """A Tonie that carries chapters."""

    chapters: list[Chapter]
    chapter_count: int
    total_seconds: float
    transcoding: bool
    transcoding_errors: list[Any]


class CreativeTonie(TonieWithChapters, total=False):
    """A Creative Tonie: a figure with the user's own recordings."""

    live: bool
    private: bool
    seconds_remaining: float | None
    seconds_present: float | None
    chapters_remaining: int | None
    chapters_present: int | None
    last_update: str | None


class PurchasedTonie(Tonie, total=False):
    """What Content Tonies and Content Discs have in common."""

    locked: bool
    language: str | None
    sales_id: str | None
    item_id: str | None
    toniebox_id: str | None


class ContentTonie(PurchasedTonie, TonieWithChapters, total=False):
    """A Content Tonie: a figure with bought content."""

    series: str | None
    tune_id: str | None


class Disc(PurchasedTonie, total=False):
    """A Content Disc."""


class PlacedTonie(TypedDict, total=False):
    """The Tonie standing on a box, with the cloud's own key names."""

    id: str
    name: str | None
    imageUrl: str | None
    type: str | None


class Placement(TypedDict, total=False):
    """What stands on a box; empty when nothing does."""

    tonie: PlacedTonie


class PlaybackState(TypedDict, total=False):
    """Live playback state pushed over ICI."""

    paused: bool | None
    ended: bool | None
    blocked: bool | None
    downloading: bool | None
    # 0-based index into the chapter list
    chapter: int | None
    chapter_duration: float | None
    position: float | None
    updated_at: datetime


class Battery(TypedDict):
    """Battery reading pushed over ICI."""

    percent: int | None
    raw: int | None
    status: str | None


class Headphones(TypedDict):
    """Audio output and connected headphones pushed over ICI."""

    output: str | None
    connected: list[JsonObject]


class Volume(TypedDict, total=False):
    """Playback volume pushed over ICI."""

    level: int | None
    hardware_percentage: float | None


class SleepTimer(TypedDict, total=False):
    """Sleep timer state pushed over ICI."""

    state: str | None
    duration: int | None
    until: float | None
    alarm: JsonObject | None


class Toniebox(TypedDict, total=False):
    """A Toniebox: settings from the REST API, live values from ICI."""

    id: str
    name: str
    household_id: str
    image_url: str | None
    generation: str | None
    product: str | None
    features: list[str]
    # State
    online_state: str | None
    battery: Battery | None
    last_battery: Battery | None
    last_online_at: datetime | None
    headphones: Headphones | None
    offline_mode: bool
    firmware_version: str | None
    firmware: JsonObject
    ssid: str | None
    ble_color_id: int | None
    mac_address: str | None
    item_id: str | None
    # An ISO 8601 string from the REST API, a datetime once ICI saw the box
    last_seen: datetime | str | None
    settings_applied: bool | None
    registered_at: str | None
    # Settings
    led_level: str | None
    lightring_brightness: int | None
    bedtime_lightring_brightness: int | None
    bedtime_lightring_color: str | None
    bedtime_max_volume: int | None
    bedtime_max_headphone_volume: int | None
    skipping_enabled: bool | None
    skipping_direction: str | None
    scrubbing_enabled: bool | None
    max_volume: int | None
    max_headphone_volume: int | None
    accelerometer_enabled: bool | None
    tap_direction: str | None
    language: str | None
    timezone: str | None
    age_mode: str | None
    extras: JsonObject
    bedtime_schedules: list[JsonObject]
    # Playback
    placement: Placement
    playback_state: PlaybackState
    playback_info: JsonObject
    volume: Volume
    sleep_timer: SleepTimer


class Household(TypedDict):
    """A household with everything in it."""

    id: str
    name: str
    creativetonies: dict[str, CreativeTonie]
    contenttonies: dict[str, ContentTonie]
    discs: dict[str, Disc]
    tonieboxes: dict[str, Toniebox]
    # None if they could not be fetched
    children: list[Any] | None
    memberships: list[Any] | None
    # Which sources were fetched completely in the last poll. The entities of a
    # failed source are unavailable, and its devices are never cleaned up, so
    # an API hiccup neither shows wrong values nor removes anything.
    sources_ok: dict[Source, bool]


class CloudData(TypedDict):
    """Everything the coordinator holds."""

    me: JsonObject
    households: dict[str, Household]
    # None if they could not be fetched
    notifications: list[Any] | None
    system_notifications: list[Any] | None
    invitations: list[Any] | None
    # True only if the household list was fetched and is not empty. Used to
    # decide whether stale devices may be removed safely.
    households_ok: bool


class IciBox(TypedDict):
    """A Toniebox as the ICI client needs it."""

    name: str
    mac: str
