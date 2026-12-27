"""Config flow for Toniebox integration."""

from collections.abc import Mapping
import logging
from typing import Any, override

import probatio

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import CONF_PASSWORD, CONF_USERNAME, DOMAIN
from .tonie_client import (
    CLOUD_ERRORS,
    TonieCloudAPIError,
    TonieCloudAuthError,
    TonieCloudClient,
)

_LOGGER = logging.getLogger(__name__)

_PASSWORD_SELECTOR = TextSelector(
    TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
)

STEP_USER_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_USERNAME): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
        ),
        probatio.Required(probatio.Secret(CONF_PASSWORD)): _PASSWORD_SELECTOR,
    }
)

STEP_PASSWORD_DATA_SCHEMA = probatio.Schema(
    {probatio.Required(probatio.Secret(CONF_PASSWORD)): _PASSWORD_SELECTOR}
)


async def validate_input(hass: HomeAssistant, username: str, password: str) -> str:
    """Log in to the Tonie Cloud and return the account's display name.

    Raises TonieCloudAuthError on bad credentials and TonieCloudAPIError when
    the cloud cannot be reached.
    """
    client = TonieCloudClient(username, password, async_get_clientsession(hass))
    await client.authenticate()
    try:
        me = await client.get_me()
    except CLOUD_ERRORS as err:
        # The login worked and the name is cosmetic only.
        _LOGGER.debug("Could not fetch the account name: %s", err)
        return username
    return me.get("email") or username


class TonieboxConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Toniebox."""

    VERSION = 1

    async def _async_validate(
        self, username: str, password: str
    ) -> tuple[str, dict[str, str]]:
        """Validate credentials; return (display name, errors)."""
        errors: dict[str, str] = {}
        try:
            return await validate_input(self.hass, username, password), errors
        except TonieCloudAuthError:
            errors["base"] = "invalid_auth"
        except TonieCloudAPIError:
            errors["base"] = "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected error while logging in to the Tonie Cloud")
            errors["base"] = "unknown"
        return username, errors

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the Tonies account credentials."""
        errors: dict[str, str] = {}

        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            await self.async_set_unique_id(username.lower())
            self._abort_if_unique_id_configured()
            display_name, errors = await self._async_validate(
                username, user_input[CONF_PASSWORD]
            )
            if not errors:
                return self.async_create_entry(
                    title=f"Toniebox ({display_name})",
                    data={
                        CONF_USERNAME: username,
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_DATA_SCHEMA,
                {CONF_USERNAME: user_input[CONF_USERNAME]} if user_input else None,
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start re-authentication after the Tonie Cloud rejected the login."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password after a rejected login."""
        return await self._async_step_password(
            "reauth_confirm", self._get_reauth_entry(), user_input
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user change the password at any time."""
        return await self._async_step_password(
            "reconfigure", self._get_reconfigure_entry(), user_input
        )

    async def _async_step_password(
        self,
        step_id: str,
        entry: ConfigEntry,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Ask for the password of the configured account and store it.

        The username is the unique id of the entry, so it cannot be changed:
        another account is another entry.
        """
        username = entry.data[CONF_USERNAME]
        errors: dict[str, str] = {}

        if user_input is not None:
            _, errors = await self._async_validate(username, user_input[CONF_PASSWORD])
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )

        return self.async_show_form(
            step_id=step_id,
            data_schema=STEP_PASSWORD_DATA_SCHEMA,
            description_placeholders={"username": username},
            errors=errors,
        )
