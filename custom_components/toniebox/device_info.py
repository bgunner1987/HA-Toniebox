"""Devices of the Toniebox integration.

Device hierarchy in Home Assistant:
  Household [Hub/Service]
    ├── Toniebox
    │     └── Headphones (Toniebox 2 only)
    ├── Creative Tonie
    ├── Content Tonie
    └── Content Disc

Everything that needs a device goes through these helpers, so the hierarchy is
defined in ONE place.
"""

from collections.abc import Iterator

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN, is_tng_box
from .coordinator import TonieboxDataUpdateCoordinator
from .models import Source, Tonie

_MANUFACTURER = "Boxine GmbH"


def _get_device(
    coordinator: TonieboxDataUpdateCoordinator, identifier: str
) -> dr.DeviceEntry | None:
    """Return this config entry's device with the given identifier, or None."""
    return dr.async_get(coordinator.hass).async_get_device_by_identifier(
        (DOMAIN, identifier), coordinator.config_entry.entry_id
    )


def device_exists(coordinator: TonieboxDataUpdateCoordinator, identifier: str) -> bool:
    """Return True while Home Assistant knows a device with this identifier."""
    return _get_device(coordinator, identifier) is not None


def _child_device(
    coordinator: TonieboxDataUpdateCoordinator,
    parent: str,
    identifier: str,
    name: str,
    model: str,
) -> DeviceInfo:
    """Describe a device that is reached through another one."""
    info = DeviceInfo(
        identifiers={(DOMAIN, identifier)},
        name=name,
        manufacturer=_MANUFACTURER,
        model=model,
    )
    if parent_device := _get_device(coordinator, parent):
        info.via_device_id = parent_device.id
    return info


def forget_removed_ids(
    coordinator: TonieboxDataUpdateCoordinator,
    known: set[tuple[str, str]],
    category: Source,
    prefix: str,
) -> None:
    """Drop (hh_id, item_id) keys whose item and device are both gone.

    Platforms remember which items they already created entities for. Once such
    a device was removed (automatically or by the user), the key must be
    forgotten so the entities are re-created if the item is ever added to the
    household again.
    """
    households = coordinator.data["households"]
    for key in list(known):
        hh_id, item_id = key
        if hh_id in households and item_id in households[hh_id][category]:
            continue
        if not device_exists(coordinator, f"{prefix}{item_id}"):
            known.discard(key)


def household_device_info(
    coordinator: TonieboxDataUpdateCoordinator, hh_id: str
) -> DeviceInfo:
    """Hub device — the Toniebox cloud household."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"hh_{hh_id}")},
        name=coordinator.data["households"][hh_id]["name"],
        manufacturer=_MANUFACTURER,
        model="Toniebox Cloud",
        entry_type=DeviceEntryType.SERVICE,
    )


def toniebox_device_info(
    coordinator: TonieboxDataUpdateCoordinator, hh_id: str, tb_id: str
) -> DeviceInfo:
    """Physical Toniebox speaker — child of household hub."""
    box = coordinator.data["households"][hh_id]["tonieboxes"][tb_id]
    firmware = box["firmware"]
    info = _child_device(
        coordinator, f"hh_{hh_id}", f"tb_{tb_id}", box["name"], "Toniebox"
    )
    info.serial_number = tb_id
    info.sw_version = (
        box["firmware_version"]
        or firmware.get("version")
        or firmware.get("toniesVersion")
    )
    if mac := box["mac_address"]:
        info.connections = {(dr.CONNECTION_NETWORK_MAC, mac.lower())}
    return info


def headphones_device_info(
    coordinator: TonieboxDataUpdateCoordinator, hh_id: str, tb_id: str
) -> DeviceInfo:
    """Headphones — reached through the Toniebox they are connected to."""
    box = coordinator.data["households"][hh_id]["tonieboxes"][tb_id]
    return _child_device(
        coordinator,
        f"tb_{tb_id}",
        f"tb_{tb_id}_headphones",
        f"{box['name']} Headphones",
        "Tonie Headphones",
    )


def _figure_device_info(
    coordinator: TonieboxDataUpdateCoordinator,
    hh_id: str,
    tonie: Tonie,
    prefix: str,
    model: str,
) -> DeviceInfo:
    """Describe a figure or disc — child of household hub."""
    return _child_device(
        coordinator, f"hh_{hh_id}", f"{prefix}{tonie['id']}", tonie["name"], model
    )


def creative_tonie_device_info(
    coordinator: TonieboxDataUpdateCoordinator, hh_id: str, t_id: str
) -> DeviceInfo:
    """Creative Tonie figurine."""
    tonie = coordinator.data["households"][hh_id]["creativetonies"][t_id]
    return _figure_device_info(coordinator, hh_id, tonie, "ct_", "Creative Tonie")


def content_tonie_device_info(
    coordinator: TonieboxDataUpdateCoordinator, hh_id: str, ct_id: str
) -> DeviceInfo:
    """Content Tonie figurine."""
    tonie = coordinator.data["households"][hh_id]["contenttonies"][ct_id]
    return _figure_device_info(coordinator, hh_id, tonie, "content_", "Content Tonie")


def disc_device_info(
    coordinator: TonieboxDataUpdateCoordinator, hh_id: str, disc_id: str
) -> DeviceInfo:
    """Content Disc."""
    disc = coordinator.data["households"][hh_id]["discs"][disc_id]
    return _figure_device_info(coordinator, hh_id, disc, "disc_", "Content Disc")


def _parents_first(
    coordinator: TonieboxDataUpdateCoordinator,
) -> Iterator[DeviceInfo]:
    """Describe every device; lazily, as children look up their parent's id."""
    for hh_id, household in coordinator.data["households"].items():
        yield household_device_info(coordinator, hh_id)
        for tb_id, box in household["tonieboxes"].items():
            yield toniebox_device_info(coordinator, hh_id, tb_id)
            if is_tng_box(box):
                yield headphones_device_info(coordinator, hh_id, tb_id)
        for t_id in household["creativetonies"]:
            yield creative_tonie_device_info(coordinator, hh_id, t_id)
        for ct_id in household["contenttonies"]:
            yield content_tonie_device_info(coordinator, hh_id, ct_id)
        for disc_id in household["discs"]:
            yield disc_device_info(coordinator, hh_id, disc_id)


@callback
def async_update_devices(coordinator: TonieboxDataUpdateCoordinator) -> None:
    """Create new devices and update names and firmware versions.

    Runs before the platforms add their entities, so every parent exists when a
    child device links to it.
    """
    registry = dr.async_get(coordinator.hass)
    for info in _parents_first(coordinator):
        registry.async_get_or_create_from_info(
            config_entry_id=coordinator.config_entry.entry_id, device_info=info
        )
