"""Tests for how often the integration calls the Glowmarkt API."""

from datetime import timedelta
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.hildebrandglow_dcc import TOKEN_REFRESH_INTERVAL, sensor
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .test_setup import setup  # noqa: F401  pylint: disable=unused-import


class CountingResource:
    """A resource that counts catch-up requests."""

    classifier = "electricity.consumption"
    id = "res-1"

    def __init__(self):
        """Start counting."""
        self.catchups = 0

    def catchup(self):
        """Count a catch-up."""
        self.catchups += 1

    def get_readings(self, *args, **kwargs):
        """No readings."""
        return []


async def test_catchup_at_most_every_30_minutes(hass: HomeAssistant):
    """Readings can refresh every 15 minutes, but catch-up only every 30."""
    resource = CountingResource()
    coordinator = sensor.DataCoordinator(hass, resource, 15)
    start = dt_util.utcnow()
    for minutes in (0, 15, 30, 45, 60):
        with patch.object(
            sensor.dt_util, "utcnow", return_value=start + timedelta(minutes=minutes)
        ):
            await coordinator._async_update_data()  # pylint: disable=protected-access
    assert resource.catchups == 3


async def test_token_renewed_daily(setup):  # noqa: F811
    """The shared client signs in again before its token can expire."""
    hass, entry, _ = setup
    client = hass.data["hildebrandglow_dcc"][entry.entry_id]["client"]
    client.authenticate = lambda: "fresh-token"
    async_fire_time_changed(hass, dt_util.utcnow() + TOKEN_REFRESH_INTERVAL)
    await hass.async_block_till_done()
    assert client.token == "fresh-token"


async def test_options_reject_short_intervals(setup):  # noqa: F811
    """Intervals under 5 minutes are refused with a translated error."""
    hass, entry, _ = setup
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"daily_interval": 2, "tariff_interval": 60}
    )
    assert result["type"] == "form"
    assert result["errors"] == {"base": "interval_too_short"}
