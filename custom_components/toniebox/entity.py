"""Base entities and shared action helpers for the Toniebox integration."""

from collections.abc import Awaitable, Callable, Coroutine, Iterable
from functools import wraps
from typing import Any, Concatenate, override

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import (
    SOURCE_PREFIXES,
    TonieboxConfigEntry,
    TonieboxDataUpdateCoordinator,
)
from .device_info import (
    content_tonie_device_info,
    creative_tonie_device_info,
    disc_device_info,
    forget_removed_ids,
    household_device_info,
    toniebox_device_info,
)
from .models import (
    ContentTonie,
    CreativeTonie,
    Disc,
    Household,
    PlacedTonie,
    Source,
    Toniebox,
)
from .tonie_client import CLOUD_ERRORS


def cloud_error(err: BaseException) -> HomeAssistantError:
    """Translate a Tonie Cloud error into a user-facing HomeAssistantError."""
    text = str(err) or type(err).__name__
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="cloud_request_failed",
        translation_placeholders={"error": text},
    )


async def async_call_cloud[_T](awaitable: Awaitable[_T]) -> _T:
    """Await a Tonie Cloud request, raising HomeAssistantError on failure."""
    try:
        return await awaitable
    except CLOUD_ERRORS as err:
        raise cloud_error(err) from err


def cloud_action[_E, **_P, _R](
    func: Callable[Concatenate[_E, _P], Awaitable[_R]],
) -> Callable[Concatenate[_E, _P], Coroutine[Any, Any, _R]]:
    """Decorate an entity action so cloud failures surface as HomeAssistantError.

    Without it a failing request ends up as an unhandled aiohttp exception with
    a stack trace in the log instead of a readable error in the UI.
    """

    @wraps(func)
    async def wrapper(self: _E, *args: _P.args, **kwargs: _P.kwargs) -> _R:
        return await async_call_cloud(func(self, *args, **kwargs))

    return wrapper


class TonieboxEntity(CoordinatorEntity[TonieboxDataUpdateCoordinator]):
    """Base class of all Toniebox entities.

    Being a CoordinatorEntity, every entity becomes unavailable while the
    Tonie Cloud cannot be polled and available again with the next good poll.
    """

    _attr_has_entity_name = True

    def __init__(self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str) -> None:
        """Initialize an entity of a household."""
        super().__init__(coordinator)
        self._hh_id = hh_id

    @property
    def _household(self) -> Household | None:
        """The household, None once it left the account."""
        return self.coordinator.data["households"].get(self._hh_id)

    @property
    @override
    def available(self) -> bool:
        """Return True while the cloud delivers the household."""
        return super().available and self._household is not None


class HouseholdEntity(TonieboxEntity):
    """Base class of the entities on the household device."""

    def __init__(self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, hh_id)
        self._attr_device_info = household_device_info(coordinator, hh_id)


class ItemEntity(TonieboxEntity):
    """Base class of the entities of a single box, Tonie or disc."""

    _source: Source

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, item_id: str
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, hh_id)
        self._item_id = item_id

    @property
    @override
    def available(self) -> bool:
        """Return True while the last poll delivered the item."""
        return (
            super().available
            and (household := self._household) is not None
            and household["sources_ok"][self._source]
            and self._item_id in household[self._source]
        )


class BoxEntity(ItemEntity):
    """Base class of the Toniebox entities."""

    _source: Source = "tonieboxes"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, item_id: str
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, hh_id, item_id)
        self._attr_device_info = toniebox_device_info(coordinator, hh_id, item_id)

    @property
    def _tb(self) -> Toniebox:
        """The box, empty once it left the household."""
        household = self._household
        return household["tonieboxes"].get(self._item_id, {}) if household else {}

    @property
    def _mac(self) -> str:
        """The MAC address commands are sent to."""
        return self._tb.get("mac_address") or ""

    @property
    def _placed_tonie(self) -> PlacedTonie:
        """The Tonie standing on the box, empty if there is none."""
        return self._tb.get("placement", {}).get("tonie", {})


class CreativeTonieEntity(ItemEntity):
    """Base class of the Creative Tonie entities."""

    _source: Source = "creativetonies"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, item_id: str
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, hh_id, item_id)
        self._attr_device_info = creative_tonie_device_info(coordinator, hh_id, item_id)

    @property
    def _tonie(self) -> CreativeTonie:
        """The Creative Tonie, empty once it left the household."""
        household = self._household
        return household["creativetonies"].get(self._item_id, {}) if household else {}


class ContentTonieEntity(ItemEntity):
    """Base class of the Content Tonie entities."""

    _source: Source = "contenttonies"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, item_id: str
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, hh_id, item_id)
        self._attr_device_info = content_tonie_device_info(coordinator, hh_id, item_id)

    @property
    def _tonie(self) -> ContentTonie:
        """The Content Tonie, empty once it left the household."""
        household = self._household
        return household["contenttonies"].get(self._item_id, {}) if household else {}


class DiscEntity(ItemEntity):
    """Base class of the Content Disc entities."""

    _source: Source = "discs"

    def __init__(
        self, coordinator: TonieboxDataUpdateCoordinator, hh_id: str, item_id: str
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, hh_id, item_id)
        self._attr_device_info = disc_device_info(coordinator, hh_id, item_id)

    @property
    def _tonie(self) -> Disc:
        """The disc, empty once it left the household."""
        household = self._household
        return household["discs"].get(self._item_id, {}) if household else {}


class OptimisticEntity[_ValueT](ItemEntity):
    """Mixin for settings that show a new value before the cloud confirmed it."""

    _optimistic: _ValueT | None = None

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Show the real value again."""
        self._optimistic = None
        super()._handle_coordinator_update()

    async def _async_apply(self, value: _ValueT, request: Awaitable[object]) -> None:
        """Show a new value and send it to the cloud."""
        self._optimistic = value
        self.async_write_ha_state()
        try:
            await async_call_cloud(request)
        except HomeAssistantError:
            # Don't keep showing a value the cloud never accepted.
            self._optimistic = None
            self.async_write_ha_state()
            raise
        await self.coordinator.async_request_refresh()


type ItemFactory = Callable[[str, str], Iterable[Entity]]


def async_add_item_entities(
    entry: TonieboxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    factories: dict[Source, ItemFactory],
    household_factory: Callable[[str], Iterable[Entity]] | None = None,
) -> None:
    """Add the entities of all items, now and whenever one joins the account.

    A factory gets the household id and the item id and returns the entities of
    that item.
    """
    coordinator = entry.runtime_data
    known_households: set[str] = set()
    known: dict[Source, set[tuple[str, str]]] = {source: set() for source in factories}

    @callback
    def _async_add_new() -> None:
        entities: list[Entity] = []
        households = coordinator.data["households"]
        if household_factory is not None:
            for hh_id in households.keys() - known_households:
                entities.extend(household_factory(hh_id))
            known_households.update(households)
        for source, factory in factories.items():
            forget_removed_ids(
                coordinator, known[source], source, SOURCE_PREFIXES[source]
            )
            for hh_id, household in households.items():
                for item_id in household[source]:
                    if (hh_id, item_id) not in known[source]:
                        known[source].add((hh_id, item_id))
                        entities.extend(factory(hh_id, item_id))
        if entities:
            async_add_entities(entities)

    _async_add_new()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new))
