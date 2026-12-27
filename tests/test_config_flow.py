"""Config flow: setup, errors, duplicate accounts and re-authentication."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from homeassistant.config_entries import ConfigEntryState, SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.toniebox.const import CONF_PASSWORD, CONF_USERNAME, DOMAIN
from custom_components.toniebox.tonie_client import (
    TonieCloudAuthError,
    TonieCloudConnectionError,
)

from .conftest import PASSWORD, USERNAME

from pytest_homeassistant.common import MockConfigEntry


@pytest.fixture(autouse=True)
def no_setup(mock_ici: MagicMock) -> None:
    """Entries created by the flow load against the mocked cloud."""


async def test_user_flow(hass: HomeAssistant, mock_client: MagicMock) -> None:
    """A valid login creates the entry, keyed by the lower-case e-mail."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: " Parent@Example.com ", CONF_PASSWORD: PASSWORD}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"Toniebox ({USERNAME})"
    assert result["data"] == {CONF_USERNAME: "Parent@Example.com", CONF_PASSWORD: PASSWORD}
    assert result["result"].unique_id == USERNAME


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TonieCloudAuthError("invalid_grant"), "invalid_auth"),
        (TonieCloudConnectionError("HTTP 503"), "cannot_connect"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_user_flow_errors_recover(
    hass: HomeAssistant, mock_client: MagicMock, error: Exception, reason: str
) -> None:
    """Errors are shown on the form and the user can try again."""
    mock_client.authenticate.side_effect = error
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: USERNAME, CONF_PASSWORD: "wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": reason}

    mock_client.authenticate.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_profile_unavailable(hass: HomeAssistant, mock_client: MagicMock) -> None:
    """Without /me the entry is named after the login."""
    mock_client.get_me.side_effect = TonieCloudConnectionError("HTTP 500")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"Toniebox ({USERNAME})"


async def test_user_flow_already_configured(
    hass: HomeAssistant, mock_client: MagicMock, config_entry: MockConfigEntry
) -> None:
    """The same account cannot be added twice."""
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: USERNAME.upper(), CONF_PASSWORD: PASSWORD}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    mock_client.authenticate.assert_not_awaited()


async def test_reauth_flow(
    hass: HomeAssistant, mock_client: MagicMock, config_entry: MockConfigEntry
) -> None:
    """Re-authentication only asks for the new password."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert result["description_placeholders"]["username"] == USERNAME

    mock_client.authenticate.side_effect = TonieCloudAuthError("invalid_grant")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "still-wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    mock_client.authenticate.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-secret"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data == {CONF_USERNAME: USERNAME, CONF_PASSWORD: "new-secret"}
    await hass.async_block_till_done()  # the entry is reloaded with the new password


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TonieCloudAuthError("invalid_grant"), "invalid_auth"),
        (TonieCloudConnectionError("HTTP 503"), "cannot_connect"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_reconfigure_flow(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    error: Exception,
    reason: str,
) -> None:
    """The password can be changed without a rejected login first."""
    result = await init_integration.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["description_placeholders"]["username"] == USERNAME

    mock_client.authenticate.side_effect = error
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"base": reason}
    assert init_integration.data[CONF_PASSWORD] == PASSWORD

    mock_client.authenticate.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-secret"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert init_integration.data == {CONF_USERNAME: USERNAME, CONF_PASSWORD: "new-secret"}
    await hass.async_block_till_done()
    assert init_integration.state is ConfigEntryState.LOADED
