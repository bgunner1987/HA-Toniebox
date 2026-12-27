"""Turn Tonie Cloud answers into the typed data of models.py.

Pure functions without I/O. The cloud leaves out or nulls fields freely, so
every field is read defensively.
"""

from collections.abc import Iterable, Iterator
from typing import Any

from homeassistant.util import dt as dt_util

from .models import (
    Battery,
    Chapter,
    ContentTonie,
    CreativeTonie,
    Disc,
    Household,
    JsonObject,
    PlacedTonie,
    Placement,
    PlaybackState,
    Toniebox,
    Volume,
)

# Values the box reports over ICI; anything else says nothing about its state.
_ICI_ONLINE_STATES = ("connected", "offline")


def json_objects(raw: object) -> Iterator[JsonObject]:
    """Yield the objects of a JSON list and skip everything else."""
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                yield item


def new_household(hh_id: str, name: str) -> Household:
    """Return a household without any content."""
    return {
        "id": hh_id,
        "name": name,
        "creativetonies": {},
        "contenttonies": {},
        "discs": {},
        "tonieboxes": {},
        "children": None,
        "memberships": None,
        "sources_ok": {
            "creativetonies": False,
            "contenttonies": False,
            "discs": False,
            "tonieboxes": False,
        },
    }


def _chapters(raw: object) -> list[Chapter]:
    """Parse a chapter list."""
    return [
        {
            "id": ch.get("id") or "",
            "title": ch.get("title") or "",
            "seconds": ch.get("seconds") or 0,
            "transcoding": bool(ch.get("transcoding")),
        }
        for ch in json_objects(raw)
    ]


def _total_seconds(chapters: Iterable[Chapter]) -> float:
    """Return the playing time of all chapters."""
    return sum(chapter["seconds"] for chapter in chapters)


def _rest_disc(tonie: JsonObject, t_id: str, hh_id: str) -> Disc:
    """Parse a disc from the Creative Tonie list."""
    return {
        "id": t_id,
        "name": tonie.get("name") or t_id,
        "image_url": _rest_image_url(tonie),
        "household_id": hh_id,
        "sales_id": tonie.get("salesId") or tonie.get("sales_id"),
        "item_id": tonie.get("itemId") or tonie.get("item_id"),
        "locked": bool(tonie.get("locked", tonie.get("lock"))),
        "language": tonie.get("language"),
        "toniebox_id": tonie.get("tonieboxId") or tonie.get("toniebox_id"),
    }


def _rest_image_url(tonie: JsonObject) -> str | None:
    """Return the picture of a Tonie from the Creative Tonie list."""
    return tonie.get("imageUrl") or tonie.get("image_url") or tonie.get("image")


def add_rest_tonies(household: Household, raw: object) -> None:
    """Sort the items of the Creative Tonie list into a household.

    GET /households/{hh}/creativetonies is documented to return Creative Tonies
    only. In practice it may also return Content Tonies and discs, marked by an
    undocumented type field whose values vary, so match substrings.
    """
    hh_id = household["id"]
    for tonie in json_objects(raw):
        t_id = tonie.get("id")
        if not t_id:
            continue
        tonie_type = str(tonie.get("type") or tonie.get("tonieType") or "").lower()
        chapters = _chapters(tonie.get("chapters"))
        if "disc" in tonie_type or tonie_type == "tonieplay":
            household["discs"][t_id] = _rest_disc(tonie, t_id, hh_id)
        elif "content" in tonie_type:
            household["contenttonies"][t_id] = {
                "id": t_id,
                "name": tonie.get("name") or t_id,
                "image_url": _rest_image_url(tonie),
                "household_id": hh_id,
                "sales_id": tonie.get("salesId") or tonie.get("sales_id"),
                "item_id": tonie.get("itemId") or tonie.get("item_id"),
                "locked": bool(tonie.get("locked", tonie.get("lock"))),
                "language": tonie.get("language"),
                "chapters": chapters,
                "chapter_count": len(chapters),
                "total_seconds": _total_seconds(chapters),
                "transcoding": bool(tonie.get("transcoding")),
                "transcoding_errors": tonie.get("transcodingErrors") or [],
                "toniebox_id": tonie.get("tonieboxId") or tonie.get("toniebox_id"),
                "tune_id": tonie.get("tuneId") or tonie.get("tune_id"),
            }
        else:
            household["creativetonies"][t_id] = _creative_tonie(
                tonie, t_id, hh_id, chapters
            )


def _creative_tonie(
    tonie: JsonObject, t_id: str, hh_id: str, chapters: list[Chapter]
) -> CreativeTonie:
    """Parse a Creative Tonie."""
    return {
        "id": t_id,
        "name": tonie.get("name") or t_id,
        "image_url": _rest_image_url(tonie),
        "chapters": chapters,
        "chapter_count": len(chapters),
        "total_seconds": _total_seconds(chapters),
        "household_id": hh_id,
        "live": bool(tonie.get("live")),
        "private": bool(tonie.get("private")),
        "transcoding": bool(tonie.get("transcoding")),
        "transcoding_errors": tonie.get("transcodingErrors") or [],
        "seconds_remaining": tonie.get("secondsRemaining"),
        "seconds_present": tonie.get("secondsPresent"),
        "chapters_remaining": tonie.get("chaptersRemaining"),
        "chapters_present": tonie.get("chaptersPresent"),
        "last_update": tonie.get("lastUpdate"),
    }


def parse_content_tonie(node: JsonObject, hh_id: str) -> ContentTonie:
    """Parse a Content Tonie from GraphQL."""
    t_id: str = node["id"]
    chapters = _chapters(node.get("chapters"))
    series: str | None = (node.get("series") or {}).get("name")
    return {
        "id": t_id,
        # title is the specific content name (e.g. "Schlummerjaguar - …");
        # series.name is the product line ("Schlummerbande").
        "name": node.get("title") or series or t_id,
        "series": series,
        "image_url": node.get("imageUrl") or node.get("coverUrl"),
        "household_id": hh_id,
        "locked": bool(node.get("lock")),
        "language": node.get("languageName"),
        "chapters": chapters,
        "chapter_count": len(chapters),
        "total_seconds": _total_seconds(chapters),
        "transcoding": False,
        "transcoding_errors": [],
        "tune_id": None,
        "sales_id": node.get("salesId"),
        "item_id": None,
        "toniebox_id": None,
    }


def parse_disc(node: JsonObject, hh_id: str) -> Disc:
    """Parse a Content Disc from GraphQL."""
    d_id: str = node["id"]
    return {
        "id": d_id,
        "name": node.get("title") or d_id,
        "image_url": node.get("coverImageUrl") or node.get("discImageUrl"),
        "household_id": hh_id,
        "locked": bool(node.get("lock")),
        "language": node.get("language"),
        "sales_id": node.get("salesId"),
        "item_id": None,
        "toniebox_id": None,
    }


def known_tonie(
    household: Household, tonie_id: str | None
) -> CreativeTonie | ContentTonie | Disc | None:
    """Look up any kind of Tonie of a household by its id."""
    if not tonie_id:
        return None
    return (
        household["creativetonies"].get(tonie_id)
        or household["contenttonies"].get(tonie_id)
        or household["discs"].get(tonie_id)
    )


def placed_tonie_id(box: Toniebox) -> str | None:
    """Return the id of the Tonie standing on a box."""
    return box.get("placement", {}).get("tonie", {}).get("id")


def led_is_on(box: Toniebox) -> bool | None:
    """Return whether the LED of a box is on, None if the cloud doesn't say.

    Older boxes have an LED with three levels, newer ones a dimmable ring.
    """
    if (level := box.get("led_level")) is not None:
        return level != "off"
    if (brightness := box.get("lightring_brightness")) is not None:
        return brightness > 0
    return None


def box_with_tonie(household: Household, tonie_id: str) -> str | None:
    """Return the id of the box a Tonie stands on."""
    return next(
        (
            tb_id
            for tb_id, box in household["tonieboxes"].items()
            if placed_tonie_id(box) == tonie_id
        ),
        None,
    )


def parse_placement(raw: object) -> Placement | None:
    """Parse the placement of a box; None if the answer holds none.

    The API may name the Tonie in a nested "tonie" object or in flat fields.
    Fields it adds are kept, they are part of the player's attributes.
    """
    if not isinstance(raw, dict) or not raw:
        return None
    tonie = raw.get("tonie")
    if not isinstance(tonie, dict) or not tonie.get("id"):
        flat_id = raw.get("tonieId") or raw.get("tonie_id") or raw.get("id")
        if not flat_id:
            return None
        tonie = {
            "id": flat_id,
            "name": raw.get("tonieName") or raw.get("name"),
            "imageUrl": raw.get("tonieImageUrl")
            or raw.get("imageUrl")
            or raw.get("image_url"),
            "type": raw.get("tonieType") or raw.get("type"),
        }
    placement: Any = {**raw, "tonie": dict(tonie)}
    result: Placement = placement
    return result


def add_placed_tonie(
    household: Household, tonie: PlacedTonie, playback_info: JsonObject, tb_id: str
) -> None:
    """Add a Tonie that is only known because it stands on a box."""
    t_id = tonie["id"]
    name = (
        tonie.get("name")
        # series = Tonie character name (e.g. "Benjamin Blümchen"),
        # title = content title (longer form)
        or playback_info.get("series")
        or playback_info.get("title")
        or t_id
    )
    image_url = (
        playback_info.get("tonieImageUrl")
        or playback_info.get("coverUrl")
        or tonie.get("imageUrl")
    )
    tonie_type = (
        playback_info.get("tonieType")
        or playback_info.get("type")
        or tonie.get("type")
        or "content"
    )
    if str(tonie_type).lower() == "disc":
        household["discs"][t_id] = {
            "id": t_id,
            "name": name,
            "image_url": image_url,
            "household_id": household["id"],
            "toniebox_id": tb_id,
            "locked": False,
            "language": None,
            "sales_id": None,
            "item_id": None,
        }
        return
    household["contenttonies"][t_id] = {
        "id": t_id,
        "name": name,
        "image_url": image_url,
        "household_id": household["id"],
        "toniebox_id": tb_id,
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


def enrich_placed_tonie(tonie: PlacedTonie, household: Household) -> None:
    """Fill the name and picture of a placed Tonie from the known Tonies."""
    if known := known_tonie(household, tonie.get("id")):
        tonie["name"] = tonie.get("name") or known.get("name")
        tonie["imageUrl"] = tonie.get("imageUrl") or known.get("image_url")


def _online_state(previous: Toniebox, rest_state: str | None) -> str | None:
    """Prefer the state ICI reported while the REST API does not know one."""
    ici_state = previous.get("online_state")
    if rest_state in (None, "unsupported") and ici_state in _ICI_ONLINE_STATES:
        return ici_state
    return rest_state


def parse_toniebox(box: JsonObject, hh_id: str, previous: Toniebox) -> Toniebox:
    """Parse a Toniebox from the REST API.

    `previous` is the box of the last poll. It holds the values that only ICI
    delivers, which would otherwise be lost with every poll.
    """
    tb_id: str = box["id"]
    return {
        "id": tb_id,
        "name": box.get("name") or tb_id,
        "household_id": hh_id,
        "image_url": box.get("imageUrl") or box.get("image_url"),
        "generation": box.get("generation"),
        "product": box.get("product"),
        "features": box.get("features") or [],
        "online_state": _online_state(previous, box.get("onlineState")),
        "battery": previous.get("battery"),
        "last_battery": previous.get("last_battery"),
        "last_online_at": previous.get("last_online_at"),
        "headphones": previous.get("headphones"),
        "offline_mode": bool(box.get("offlineMode")),
        "firmware_version": box.get("firmwareVersion"),
        "firmware": box.get("firmware") or {},
        "ssid": box.get("ssid"),
        "ble_color_id": box.get("bleColorId"),
        "mac_address": box.get("macAddress"),
        "item_id": box.get("itemId"),
        "last_seen": box.get("lastSeen") or box.get("last_seen"),
        "settings_applied": box.get("settingsApplied", True),
        "registered_at": box.get("registeredAt"),
        "led_level": box.get("ledLevel"),
        "lightring_brightness": box.get("lightringBrightness"),
        "bedtime_lightring_brightness": box.get("bedtimeLightringBrightness"),
        "bedtime_lightring_color": box.get("bedtimeLightringColor"),
        "bedtime_max_volume": box.get("bedtimeMaxVolume"),
        "bedtime_max_headphone_volume": box.get("bedtimeMaxHeadphoneVolume"),
        "skipping_enabled": box.get("skippingEnabled"),
        "skipping_direction": box.get("skippingDirection"),
        "scrubbing_enabled": box.get("scrubbingEnabled"),
        "max_volume": box.get("maxVolume"),
        "max_headphone_volume": box.get("maxHeadphoneVolume"),
        "accelerometer_enabled": box.get("accelerometerEnabled"),
        "tap_direction": box.get("tapDirection"),
        "language": box.get("language"),
        "timezone": box.get("timezone"),
        "age_mode": box.get("ageMode"),
        "extras": box.get("extras") or {},
        "bedtime_schedules": previous.get("bedtime_schedules", []),
        # The REST API usually has no placement and GraphQL knows none either,
        # so the one ICI reported survives the poll.
        "placement": parse_placement(box.get("placement"))
        or previous.get("placement", {}),
        "playback_state": previous.get("playback_state", {}),
        "playback_info": {},
        "volume": previous.get("volume", {}),
        "sleep_timer": previous.get("sleep_timer", {}),
    }


# ── ICI payloads ──────────────────────────────────────────────────────────────


def parse_battery(payload: JsonObject) -> Battery:
    """Parse a metrics/battery payload."""
    return {
        "percent": payload.get("percent"),
        "raw": payload.get("raw"),
        "status": payload.get("status"),
    }


def parse_volume(payload: JsonObject) -> Volume:
    """Parse a volume/state payload."""
    return {
        "level": payload.get("level"),
        "hardware_percentage": _number(payload.get("hardwarePercentage")),
    }


def parse_ici_tonie(payload: JsonObject) -> PlacedTonie | None:
    """Return the Tonie a playback/state payload names.

    Verified against a live account: "tonie" is a flat id string. The other
    forms are accepted in case a firmware sends them.
    """
    tonie = payload.get("tonie")
    if isinstance(tonie, dict):
        return _placed_tonie(tonie) if tonie.get("id") else None
    tonie_id = tonie or payload.get("tonieId") or payload.get("id")
    return {"id": str(tonie_id)} if tonie_id else None


def _placed_tonie(raw: JsonObject) -> PlacedTonie:
    """Parse a nested Tonie object."""
    return {
        "id": str(raw["id"]),
        "name": raw.get("name"),
        "imageUrl": raw.get("imageUrl"),
        "type": raw.get("type"),
    }


def parse_playback_state(payload: JsonObject) -> PlaybackState:
    """Derive a live playback state from a playback/state payload.

    chapterUntilMs is an absolute epoch-ms timestamp for when the current
    chapter ends; combined with chapterDuration this gives the elapsed position
    at message-receipt time. With updated_at, Home Assistant extrapolates the
    progress bar forward while playing and freezes it while paused.
    """
    now = dt_util.utcnow()
    duration = _number(payload.get("chapterDuration"))
    until_ms = _number(payload.get("chapterUntilMs"))
    position_ms = _number(payload.get("chapterPositionMs"))
    position: float | None = None
    if position_ms is not None:
        # Paused: the box reports an exact position within the chapter.
        position = position_ms / 1000
        if duration is not None:
            position = max(0.0, min(duration, position))
    elif duration is not None and until_ms is not None:
        # Playing: derive elapsed from the chapter's absolute end timestamp.
        remaining = until_ms / 1000 - now.timestamp()
        position = max(0.0, min(duration, duration - remaining))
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


def _number(value: object) -> float | None:
    """Return a JSON number, None for anything else."""
    return value if isinstance(value, (int, float)) else None
