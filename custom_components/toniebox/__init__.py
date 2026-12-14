"""The Toniebox integration — full API v2 with ICI real-time push."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .const import CONF_PASSWORD, CONF_USERNAME, DOMAIN
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .services import async_setup_services
from .tonie_client import TonieCloudAPIError, TonieCloudAuthError, TonieCloudClient

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BUTTON,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.IMAGE,
    Platform.MEDIA_PLAYER,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the Toniebox actions once, independent of any config entry."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TonieboxConfigEntry) -> bool:
    """Set up Toniebox from a config entry."""
    client = TonieCloudClient(
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        async_get_clientsession(hass),
    )

    try:
        await client.authenticate()
    except TonieCloudAuthError as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="auth_failed"
        ) from err
    except TonieCloudAPIError as err:
        # Login endpoint down or not reachable: retry later, the credentials
        # may be perfectly fine.
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"error": str(err)},
        ) from err

    coordinator = TonieboxDataUpdateCoordinator(hass, client, entry)
    # Fetches everything the platforms need exactly once. Raises
    # ConfigEntryNotReady / ConfigEntryAuthFailed itself; the platforms then
    # only build entities from coordinator.data and do no I/O of their own.
    await coordinator.async_config_entry_first_refresh()

    # Load persisted "shuffle on swap" switch states before platforms are set up.
    await coordinator.async_load_shuffle()

    # Start ICI real-time connection for TNG boxes
    await coordinator.async_start_ici()
    entry.async_on_unload(coordinator.async_stop_ici)

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Remove devices of Tonies / Tonieboxes that are no longer part of the
    # household (instead of leaving them behind as "unavailable"). Runs once
    # now and after every successful cloud poll.
    coordinator.async_remove_stale_devices()
    entry.async_on_unload(
        coordinator.async_add_listener(coordinator.async_remove_stale_devices)
    )
    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: TonieboxConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Allow manual removal of a device that is no longer in the Tonie Cloud.

    Devices that still exist in the household are refused, because they would
    be re-created on the next poll anyway.
    """
    coordinator = entry.runtime_data
    if not coordinator.data:
        return True
    active = coordinator.active_device_identifiers()
    return not any(
        domain == DOMAIN and ident in active
        for domain, ident in device_entry.identifiers
    )


async def async_unload_entry(hass: HomeAssistant, entry: TonieboxConfigEntry) -> bool:
    """Unload a config entry.

    ICI is stopped by the async_on_unload callback registered during setup.
    """
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
