"""The Toniebox integration — full API v2 with ICI real-time push."""

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .coordinator import TonieboxConfigEntry, TonieboxDataUpdateCoordinator
from .device_info import async_update_devices
from .services import async_setup_services
from .tonie_client import TonieCloudAPIError, TonieCloudAuthError, TonieCloudClient

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.IMAGE,
    Platform.MEDIA_PLAYER,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the Toniebox actions once, independent of any config entry."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TonieboxConfigEntry) -> None:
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
    entry.runtime_data = coordinator

    synced_poll = 0

    @callback
    def _async_sync_devices() -> None:
        """Add new devices and remove those that left, once per cloud poll."""
        nonlocal synced_poll
        if synced_poll == coordinator.poll_count:
            return
        synced_poll = coordinator.poll_count
        async_update_devices(coordinator)
        coordinator.async_remove_stale_devices()

    # Before the platforms, which link to these devices and add the entities of
    # new items in listeners of their own.
    _async_sync_devices()
    entry.async_on_unload(coordinator.async_add_listener(_async_sync_devices))

    # Start the real-time connection for TNG boxes
    entry.async_on_unload(coordinator.async_stop_ici)
    await coordinator.async_start_ici()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: TonieboxConfigEntry, device_entry: dr.AnyDeviceEntry
) -> bool:
    """Allow manual removal of a device that is no longer in the Tonie Cloud.

    Devices that still exist in the household are refused, because they would
    be re-created on the next poll anyway.
    """
    active = entry.runtime_data.active_device_identifiers()
    return not any(
        domain == DOMAIN and ident in active
        for domain, ident in device_entry.identifiers
    )


async def async_unload_entry(hass: HomeAssistant, entry: TonieboxConfigEntry) -> None:
    """Unload a config entry.

    ICI is stopped by the async_on_unload callback registered during setup.
    """
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
