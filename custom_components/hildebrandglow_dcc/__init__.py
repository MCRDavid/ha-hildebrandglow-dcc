"""The Hildebrand Glow (DCC) integration."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval

from .api import CannotConnect, GlowClient, InvalidAuth
from .config_flow import ConfigFlow, account_id
from .const import DEFAULT_OPTIONS, DOMAIN, MIN_INTERVALS
from .data import GlowConfigEntry, GlowRuntimeData

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]

# Glowmarkt tokens expire after 7 days and pyglowmarkt never renews them, so
# the shared client signs in again once a day, well before expiry.
TOKEN_REFRESH_INTERVAL = timedelta(days=1)


def entry_options(entry: ConfigEntry) -> dict[str, int]:
    """Return the entry's options, filling defaults and enforcing minimums."""
    options: dict[str, int] = {}
    for key, default in DEFAULT_OPTIONS.items():
        value = entry.options.get(key)
        if value is None:
            value = entry.data.get(key, default)
        options[key] = int(value)
        minimum = MIN_INTERVALS.get(key)
        if minimum is not None and options[key] < minimum:
            # Saved before the minimum was raised: poll no faster than allowed.
            _LOGGER.warning(
                "%s of %s minutes is below the minimum of %s; using %s. "
                "Change it in the integration's options to remove this warning",
                key,
                options[key],
                minimum,
                minimum,
            )
            options[key] = minimum
    return options


async def async_setup_entry(hass: HomeAssistant, entry: GlowConfigEntry) -> bool:
    """Set up Hildebrand Glow (DCC) from a config entry."""
    _LOGGER.debug("Starting async_setup_entry for %s", DOMAIN)
    _async_set_missing_unique_id(hass, entry)
    # Authenticate with the API
    try:
        _LOGGER.debug("Authenticating with Glowmarkt API...")
        glowmarkt = await hass.async_add_executor_job(
            GlowClient, entry.data["username"], entry.data["password"]
        )
    except InvalidAuth as ex:
        # Retrying cannot fix rejected details: ask the user to sign in again.
        raise ConfigEntryAuthFailed(
            "Glowmarkt rejected the email address or password"
        ) from ex
    except CannotConnect as ex:
        raise ConfigEntryNotReady(f"Cannot connect to Glowmarkt: {ex}") from ex
    except Exception as ex:  # pylint: disable=broad-except
        _LOGGER.exception("Unexpected exception during API authentication: %s", ex)
        raise ConfigEntryNotReady(f"Unexpected exception: {ex}") from ex
    else:
        _LOGGER.debug("Successful authentication. API object created.")

    # Keep the client and options on the entry, using options flow values if
    # they exist. HA drops runtime_data when the entry unloads.
    options = entry_options(entry)
    entry.runtime_data = GlowRuntimeData(
        client=glowmarkt,
        options=options,
        meters=await _async_get_meters(hass, glowmarkt),
    )
    _LOGGER.debug("Client and options stored. Forwarding setup to platforms...")

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    async def _async_refresh_token(_now: datetime) -> None:
        await async_refresh_token(hass, glowmarkt, entry)

    entry.async_on_unload(
        async_track_time_interval(hass, _async_refresh_token, TOKEN_REFRESH_INTERVAL)
    )

    _LOGGER.debug("Finished async_setup_entry successfully.")
    return True


async def async_refresh_token(
    hass: HomeAssistant, glowmarkt, entry: ConfigEntry | None = None
) -> None:
    """Sign in again so the token never reaches its 7 day expiry.

    If Glowmarkt rejects the saved details (the Bright password was changed),
    ask the user to sign in again rather than failing quietly until restart.
    """
    try:
        glowmarkt.token = await hass.async_add_executor_job(glowmarkt.authenticate)
    except InvalidAuth:
        _LOGGER.warning("Glowmarkt rejected the saved email address or password")
        if entry is not None:
            entry.async_start_reauth(hass)
    except Exception as ex:  # pylint: disable=broad-except
        _LOGGER.warning(
            "Could not renew the Glowmarkt token, will try again in %s: %s",
            TOKEN_REFRESH_INTERVAL,
            ex,
        )
    else:
        _LOGGER.debug("Renewed Glowmarkt token")


async def _async_get_meters(
    hass: HomeAssistant, glowmarkt: GlowClient
) -> list[tuple[Any, list[Any]]]:
    """Read the account's virtual entities and their resources.

    Done before the platforms are set up so that a Glowmarkt outage retries
    the whole entry. The sensor platform used to return False, which HA
    ignores, leaving a loaded entry with no sensors until a restart.
    """
    try:
        virtual_entities = await hass.async_add_executor_job(
            glowmarkt.get_virtual_entities
        )
        meters = []
        for virtual_entity in virtual_entities:
            resources = await hass.async_add_executor_job(virtual_entity.get_resources)
            meters.append((virtual_entity, resources))
    except Exception as ex:  # pylint: disable=broad-except
        # pyglowmarkt raises a bare RuntimeError for any failed request.
        raise ConfigEntryNotReady(
            f"Could not read the meters from Glowmarkt: {ex}"
        ) from ex
    _LOGGER.debug("Found %s virtual entities", len(meters))
    return meters


@callback
def _async_set_missing_unique_id(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Give entries made before unique IDs existed their account as unique ID.

    Skipped, with a warning, if another entry already holds it (the account
    was added twice before this check existed), so that both keep working.
    """
    if entry.unique_id is not None or "username" not in entry.data:
        return
    unique_id = account_id(entry.data["username"])
    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id != entry.entry_id and other.unique_id == unique_id:
            _LOGGER.warning(
                "This Bright account is set up more than once. Remove the "
                "duplicate to avoid doubled API use and statistics"
            )
            return
    hass.config_entries.async_update_entry(entry, unique_id=unique_id)


def _current_unique_id(entity: er.RegistryEntry) -> str | None:
    """Return the unique ID this integration uses for a HandyHat-named entity."""
    old = entity.unique_id
    if old.endswith("-rate"):
        return f"{old.removesuffix('-rate')}_rate"
    if old.endswith("-tariff"):
        return f"{old.removesuffix('-tariff')}_standing_charge"
    if "_" in old:
        return None
    if entity.original_device_class == "monetary":
        return f"{old}_cost_today"
    if entity.original_device_class == "energy":
        return f"{old}_usage_today"
    return None


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Bring entries from older versions, including HandyHat's version 1, up to date.

    HandyHat named sensors by bare resource ID ("<id>", "<id>-rate", "<id>-tariff").
    Moving them to this integration's IDs keeps their entity IDs, history and
    Energy dashboard settings.
    """
    if entry.version >= ConfigFlow.VERSION:
        return True
    _LOGGER.debug("Migrating config entry from version %s", entry.version)
    registry = er.async_get(hass)

    @callback
    def _migrate(entity: er.RegistryEntry) -> dict[str, str] | None:
        new = _current_unique_id(entity)
        if new is None:
            return None
        if registry.async_get_entity_id(entity.domain, DOMAIN, new):
            _LOGGER.warning(
                "Not migrating %s: unique ID %s is already in use",
                entity.entity_id,
                new,
            )
            return None
        return {"new_unique_id": new}

    await er.async_migrate_entries(hass, entry.entry_id, _migrate)
    hass.config_entries.async_update_entry(entry, version=ConfigFlow.VERSION)
    _LOGGER.info("Migrated config entry to version %s", ConfigFlow.VERSION)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: GlowConfigEntry) -> bool:
    """Unload a config entry."""
    _LOGGER.debug("Starting async_unload_entry for %s", DOMAIN)
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        _LOGGER.debug("Unload successful.")
    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry."""
    await hass.config_entries.async_reload(entry.entry_id)
