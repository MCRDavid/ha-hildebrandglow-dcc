"""Config flow for Hildebrand Glow (DCC) integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult

from .api import CannotConnect, GlowClient, InvalidAuth
from .const import (
    CONF_BACKFILL_DAYS,
    CONF_DAILY_INTERVAL,
    CONF_LOOKBACK_HOURS,
    CONF_STATISTICS_INTERVAL,
    CONF_TARIFF_INTERVAL,
    DEFAULT_BACKFILL_DAYS,
    DEFAULT_LOOKBACK_HOURS,
    DEFAULT_OPTIONS,
    DEFAULT_STATISTICS_INTERVAL,
    DOMAIN,
    MAX_BACKFILL_DAYS,
    MAX_LOOKBACK_HOURS,
    MIN_DAILY_INTERVAL,
    MIN_TARIFF_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required("username"): str,
        vol.Required("password"): str,
    }
)

REAUTH_DATA_SCHEMA = vol.Schema({vol.Required("password"): str})

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_DAILY_INTERVAL): vol.All(vol.Coerce(int), vol.Range(min=1)),
        vol.Optional(CONF_TARIFF_INTERVAL): vol.All(vol.Coerce(int), vol.Range(min=1)),
        vol.Optional(
            CONF_STATISTICS_INTERVAL, default=DEFAULT_STATISTICS_INTERVAL
        ): vol.All(vol.Coerce(int), vol.Range(min=15, max=1440)),
        vol.Optional(CONF_LOOKBACK_HOURS, default=DEFAULT_LOOKBACK_HOURS): vol.All(
            vol.Coerce(int), vol.Range(min=24, max=MAX_LOOKBACK_HOURS)
        ),
        vol.Optional(CONF_BACKFILL_DAYS, default=DEFAULT_BACKFILL_DAYS): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=MAX_BACKFILL_DAYS)
        ),
    }
)


def account_id(username: str) -> str:
    """Return the config entry unique ID for a Bright account email address."""
    return username.strip().lower()


async def validate_input(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Check that the credentials sign in to Glowmarkt.

    Raises InvalidAuth or CannotConnect. Data has the keys from
    STEP_USER_DATA_SCHEMA with values provided by the user.
    """
    await hass.async_add_executor_job(GlowClient, data["username"], data["password"])

    # Return title of the entry to be added
    return {"title": "Hildebrand Glow (DCC)"}


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Hildebrand Glow (DCC)."""

    VERSION = 6

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        if user_input is None:
            return self.async_show_form(
                step_id="user", data_schema=STEP_USER_DATA_SCHEMA
            )

        errors = {}

        # One entry per Bright account: a second entry would double the API
        # load and import every statistic twice.
        await self.async_set_unique_id(account_id(user_input["username"]))
        self._abort_if_unique_id_configured()

        try:
            info = await validate_input(self.hass, user_input)
        except CannotConnect as ex:
            _LOGGER.debug("Cannot connect: %s", ex)
            errors["base"] = "cannot_connect"
        except InvalidAuth as ex:
            _LOGGER.debug("Authentication failed: %s", ex)
            errors["base"] = "invalid_auth"
        except Exception:  # pylint: disable=broad-except
            _LOGGER.exception("Unexpected exception")
            errors["base"] = "unknown"
        else:
            return self.async_create_entry(
                title=info["title"],
                data=user_input,
                options=dict(DEFAULT_OPTIONS),
            )

        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_DATA_SCHEMA, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start signing in again after Glowmarkt rejected the saved details."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the Bright password again and check it."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, "password": user_input["password"]}
            try:
                await validate_input(self.hass, data)
            except CannotConnect as ex:
                _LOGGER.debug("Cannot connect: %s", ex)
                errors["base"] = "cannot_connect"
            except InvalidAuth as ex:
                _LOGGER.debug("Authentication failed: %s", ex)
                errors["base"] = "invalid_auth"
            except Exception:  # pylint: disable=broad-except
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={"password": user_input["password"]}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_DATA_SCHEMA,
            description_placeholders={"username": entry.data["username"]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        """Get the options flow for this handler.

        The Home Assistant core calls this method, passing the config_entry.
        The OptionsFlowHandler is then instantiated and the framework
        internally handles providing the config_entry to it.
        """
        return OptionsFlowHandler()


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Handle an options flow for Hildebrand Glow (DCC)."""

    async def async_step_init(self, user_input=None):
        """Handle the options flow."""
        errors = {}

        if user_input is not None:
            daily_interval = user_input.get(CONF_DAILY_INTERVAL)
            tariff_interval = user_input.get(CONF_TARIFF_INTERVAL)

            # Protects the Glowmarkt API from being overloaded.
            if daily_interval is None or int(daily_interval) < MIN_DAILY_INTERVAL:
                errors[CONF_DAILY_INTERVAL] = "daily_interval_too_short"
            if tariff_interval is None or int(tariff_interval) < MIN_TARIFF_INTERVAL:
                errors[CONF_TARIFF_INTERVAL] = "tariff_interval_too_short"

            if not errors:
                return self.async_create_entry(data=user_input)

        data_schema = self.add_suggested_values_to_schema(
            OPTIONS_SCHEMA,
            self.config_entry.options,
        )

        return self.async_show_form(
            step_id="init", data_schema=data_schema, errors=errors
        )
