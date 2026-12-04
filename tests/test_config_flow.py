"""Config flow, options flow and sign-in error handling."""

from unittest.mock import MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import requests

from custom_components.hildebrandglow_dcc import (
    _async_set_missing_unique_id,
    async_refresh_token,
    entry_options,
)
from custom_components.hildebrandglow_dcc.api import (
    CannotConnect,
    GlowClient,
    InvalidAuth,
)
from custom_components.hildebrandglow_dcc.const import (
    CONF_DAILY_INTERVAL,
    CONF_TARIFF_INTERVAL,
    DEFAULT_OPTIONS,
    DOMAIN,
)
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

USER_INPUT = {"username": "user@example.com", "password": "secret"}
FLOW_CLIENT = "custom_components.hildebrandglow_dcc.config_flow.GlowClient"


@pytest.fixture
def no_setup(recorder_mock, enable_custom_integrations):
    """Load the integration's flows without setting up its entries."""
    with (
        patch(
            "custom_components.hildebrandglow_dcc.async_setup_entry",
            return_value=True,
        ),
        patch(
            "custom_components.hildebrandglow_dcc.async_unload_entry",
            return_value=True,
        ),
    ):
        yield


async def _start(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_user_flow_creates_entry(
    recorder_mock, hass: HomeAssistant, no_setup
) -> None:
    """Valid details create an entry with the default options."""
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] is None or result["errors"] == {}

    with patch(FLOW_CLIENT):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == USER_INPUT
    assert result["options"] == DEFAULT_OPTIONS
    assert result["options"][CONF_DAILY_INTERVAL] == 30


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (InvalidAuth("HTTP 401"), "invalid_auth"),
        (CannotConnect("HTTP 503"), "cannot_connect"),
        (RuntimeError("surprise"), "unknown"),
    ],
)
async def test_user_flow_errors_then_recovers(
    recorder_mock, hass: HomeAssistant, no_setup, error, key
) -> None:
    """Each sign-in failure shows its own error, and the user can try again."""
    result = await _start(hass)
    with patch(FLOW_CLIENT, side_effect=error):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": key}

    with patch(FLOW_CLIENT):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_options_flow_rejects_short_intervals(
    recorder_mock, hass: HomeAssistant, no_setup
) -> None:
    """Intervals below the minimums show a translated error; valid ones save."""
    entry = MockConfigEntry(
        domain=DOMAIN, version=6, data=USER_INPUT, options=dict(DEFAULT_OPTIONS)
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_DAILY_INTERVAL: 14, CONF_TARIFF_INTERVAL: 29}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {
        CONF_DAILY_INTERVAL: "daily_interval_too_short",
        CONF_TARIFF_INTERVAL: "tariff_interval_too_short",
    }

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_DAILY_INTERVAL: 15, CONF_TARIFF_INTERVAL: 30}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_DAILY_INTERVAL] == 15
    assert entry.options[CONF_TARIFF_INTERVAL] == 30


def test_saved_intervals_below_minimum_are_raised(caplog) -> None:
    """Entries saved with 5 minute polling poll at the new minimums instead."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=6,
        data=USER_INPUT,
        options={**DEFAULT_OPTIONS, CONF_DAILY_INTERVAL: 5, CONF_TARIFF_INTERVAL: 5},
    )
    options = entry_options(entry)
    assert options[CONF_DAILY_INTERVAL] == 15
    assert options[CONF_TARIFF_INTERVAL] == 30
    assert "below the minimum" in caplog.text

    entry = MockConfigEntry(
        domain=DOMAIN, version=6, data=USER_INPUT, options=dict(DEFAULT_OPTIONS)
    )
    assert entry_options(entry) == DEFAULT_OPTIONS


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (InvalidAuth("HTTP 401"), ConfigEntryState.SETUP_ERROR),  # and reauth
        (CannotConnect("HTTP 503"), ConfigEntryState.SETUP_RETRY),
    ],
)
async def test_setup_tells_bad_details_from_outages(
    recorder_mock, hass: HomeAssistant, enable_custom_integrations, error, state
) -> None:
    """Rejected details stop setup; an outage is retried."""
    entry = MockConfigEntry(domain=DOMAIN, version=6, data=USER_INPUT)
    entry.add_to_hass(hass)
    with patch("custom_components.hildebrandglow_dcc.GlowClient", side_effect=error):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is state


def _client_with_response(status: int, body=None, exc=None) -> GlowClient:
    """Build a GlowClient whose sign-in request returns the given response."""
    client = GlowClient.__new__(GlowClient)
    client.username, client.password = USER_INPUT["username"], "secret"
    client.application = "app"
    client.url = "https://api.glowmarkt.com/api/v0-1/"
    client.session = MagicMock()
    if exc is not None:
        client.session.post.side_effect = exc
    else:
        resp = MagicMock(status_code=status)
        if isinstance(body, Exception):
            resp.json.side_effect = body
        else:
            resp.json.return_value = body
        client.session.post.return_value = resp
    return client


def test_authenticate_returns_token() -> None:
    """A valid sign-in returns the token, with a timeout on the request."""
    client = _client_with_response(200, {"valid": True, "token": "abc"})
    assert client.authenticate() == "abc"
    assert client.session.post.call_args.kwargs["timeout"] > 0


@pytest.mark.parametrize(
    ("status", "body", "exc", "expected"),
    [
        (401, None, None, InvalidAuth),
        (403, None, None, InvalidAuth),
        (400, None, None, InvalidAuth),
        (200, {"valid": False}, None, InvalidAuth),
        (500, None, None, CannotConnect),
        (429, None, None, CannotConnect),
        (200, ValueError("not json"), None, CannotConnect),
        (0, None, requests.exceptions.ConnectionError("offline"), CannotConnect),
        (0, None, requests.Timeout("slow"), CannotConnect),
    ],
)
def test_authenticate_errors(status, body, exc, expected) -> None:
    """Rejected details and outages raise different errors."""
    client = _client_with_response(status, body, exc)
    with pytest.raises(expected):
        client.authenticate()


async def test_same_account_cannot_be_added_twice(
    recorder_mock, hass: HomeAssistant, no_setup
) -> None:
    """The account email, in any case, is the entry's unique ID."""
    MockConfigEntry(
        domain=DOMAIN, version=6, data=USER_INPUT, unique_id="user@example.com"
    ).add_to_hass(hass)

    result = await _start(hass)
    with patch(FLOW_CLIENT) as client:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": " User@Example.com ", "password": "secret"},
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    client.assert_not_called()


async def test_new_entry_gets_account_unique_id(
    recorder_mock, hass: HomeAssistant, no_setup
) -> None:
    """A new entry is created with the normalised email as unique ID."""
    result = await _start(hass)
    with patch(FLOW_CLIENT):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "User@Example.com", "password": "x"}
        )
    assert result["result"].unique_id == "user@example.com"


async def test_older_entries_get_unique_id(hass: HomeAssistant) -> None:
    """Entries made before unique IDs get one, unless it is already taken."""
    first = MockConfigEntry(domain=DOMAIN, version=6, data=USER_INPUT)
    second = MockConfigEntry(domain=DOMAIN, version=6, data=USER_INPUT)
    first.add_to_hass(hass)
    second.add_to_hass(hass)

    _async_set_missing_unique_id(hass, first)
    _async_set_missing_unique_id(hass, second)

    assert first.unique_id == "user@example.com"
    assert second.unique_id is None


async def test_setup_retries_when_meters_cannot_be_read(
    recorder_mock, hass: HomeAssistant, enable_custom_integrations
) -> None:
    """A failure reading the meters retries the entry instead of loading it empty."""
    entry = MockConfigEntry(domain=DOMAIN, version=6, data=USER_INPUT)
    entry.add_to_hass(hass)
    client = MagicMock()
    client.get_virtual_entities.side_effect = RuntimeError("Request failed")
    with patch("custom_components.hildebrandglow_dcc.GlowClient", return_value=client):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_reauth_updates_password(
    recorder_mock, hass: HomeAssistant, no_setup
) -> None:
    """Reauth checks the new password, saves it and reloads the entry."""
    entry = MockConfigEntry(
        domain=DOMAIN, version=6, data=USER_INPUT, unique_id="user@example.com"
    )
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    with patch(FLOW_CLIENT, side_effect=InvalidAuth("HTTP 401")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"password": "still-wrong"}
        )
    assert result["errors"] == {"base": "invalid_auth"}

    with patch(FLOW_CLIENT) as client:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"password": "new-secret"}
        )
    client.assert_called_once_with("user@example.com", "new-secret")
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == "new-secret"


async def test_rejected_details_start_reauth(
    recorder_mock, hass: HomeAssistant, enable_custom_integrations
) -> None:
    """Rejected details at setup open a reauth flow."""
    entry = MockConfigEntry(domain=DOMAIN, version=6, data=USER_INPUT)
    entry.add_to_hass(hass)
    with patch(
        "custom_components.hildebrandglow_dcc.GlowClient",
        side_effect=InvalidAuth("HTTP 401"),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]


async def test_token_renewal_rejected_starts_reauth(hass: HomeAssistant) -> None:
    """A rejected daily sign-in asks the user to sign in again."""
    entry = MockConfigEntry(domain=DOMAIN, version=6, data=USER_INPUT)
    entry.add_to_hass(hass)
    client = MagicMock()
    client.authenticate.side_effect = InvalidAuth("HTTP 401")
    with patch.object(entry, "async_start_reauth") as start_reauth:
        await async_refresh_token(hass, client, entry)
    start_reauth.assert_called_once_with(hass)


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (CannotConnect("HTTP 503"), "cannot_connect"),
        (RuntimeError("surprise"), "unknown"),
    ],
)
async def test_reauth_errors(
    recorder_mock, hass: HomeAssistant, no_setup, error, key
) -> None:
    """An outage or unexpected error during reauth shows its own message."""
    entry = MockConfigEntry(domain=DOMAIN, version=6, data=USER_INPUT)
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    with patch(FLOW_CLIENT, side_effect=error):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"password": "new-secret"}
        )
    assert result["errors"] == {"base": key}
    assert entry.data["password"] == USER_INPUT["password"]
