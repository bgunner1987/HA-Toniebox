"""Base entity and shared action helpers for the Toniebox integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine
from functools import wraps
from typing import Any, Concatenate

import aiohttp

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TonieboxDataUpdateCoordinator
from .tonie_client import TonieCloudAPIError, TonieCloudAuthError

# Errors the Tonie Cloud client can raise while talking to the cloud.
CLOUD_ERRORS: tuple[type[BaseException], ...] = (
    TonieCloudAPIError,
    TonieCloudAuthError,
    aiohttp.ClientError,
    TimeoutError,
)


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
        try:
            return await func(self, *args, **kwargs)
        except CLOUD_ERRORS as err:
            raise cloud_error(err) from err

    return wrapper


class TonieboxEntity(CoordinatorEntity[TonieboxDataUpdateCoordinator]):
    """Base class of all Toniebox entities.

    Being a CoordinatorEntity, every entity becomes unavailable while the
    Tonie Cloud cannot be polled and available again with the next good poll.
    """

    _attr_has_entity_name = True
