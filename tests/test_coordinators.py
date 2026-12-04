"""Error handling in the coordinators and the API helpers they call.

pyglowmarkt raises a bare RuntimeError when Glowmarkt answers with an error,
and lets requests' Timeout and ConnectionError through. Each must leave the
sensors in a sensible state: keep the last value, or mark them unavailable.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
import requests

from custom_components.hildebrandglow_dcc import sensor
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed

ERRORS = [
    RuntimeError("Request failed"),
    requests.Timeout("slow"),
    requests.ConnectionError("offline"),
    requests.HTTPError("500", response=SimpleNamespace(status_code=500)),
]


class Resource:
    """A pyglowmarkt resource whose calls raise or return what a test sets."""

    def __init__(self, classifier="electricity.consumption", **behaviour):
        """Set what each call does: a value to return or an exception to raise."""
        self.classifier = classifier
        self.id = "res-1"
        self.behaviour = behaviour

    def _call(self, name, default):
        result = self.behaviour.get(name, default)
        if isinstance(result, BaseException):
            raise result
        return result

    def catchup(self):
        """Ask the DCC to catch up."""
        return self._call("catchup", {})

    def get_readings(self, *args, **kwargs):
        """Return readings."""
        return self._call(
            "readings", [[None, SimpleNamespace(value=1.5)], [None, None]]
        )

    def get_tariff(self):
        """Return the tariff."""
        return self._call("tariff", None)


@pytest.mark.parametrize("error", ERRORS)
async def test_failed_catchup_still_reads(hass: HomeAssistant, error) -> None:
    """A failed catch-up is logged and today's readings are still read."""
    total = await sensor.daily_data(hass, Resource(catchup=error))
    assert total.value == 1.5


@pytest.mark.parametrize("error", ERRORS)
async def test_failed_readings_keep_last_value(hass: HomeAssistant, error) -> None:
    """A failed read returns None, so the coordinator keeps its last value."""
    resource = Resource(readings=error)
    assert await sensor.daily_data(hass, resource, catchup=False) is None
    coordinator = sensor.DataCoordinator(hass, resource, 15)
    # pylint: disable-next=protected-access
    assert await coordinator._async_update_data() is None


async def test_no_readings_yet(hass: HomeAssistant) -> None:
    """No readings at all (just after midnight) is not an error."""
    resource = Resource(readings=[])
    assert await sensor.daily_data(hass, resource, catchup=False) is None


@pytest.mark.parametrize("error", ERRORS)
async def test_daily_coordinator_fails_on_unexpected_errors(
    hass: HomeAssistant, error
) -> None:
    """Errors that reach the coordinator mark its sensors unavailable."""
    coordinator = sensor.DataCoordinator(hass, Resource(), 15)
    with (
        patch.object(sensor, "daily_data", side_effect=error),
        pytest.raises(UpdateFailed),
    ):
        await coordinator._async_update_data()  # pylint: disable=protected-access


@pytest.mark.parametrize("error", ERRORS)
async def test_tariff_errors(hass: HomeAssistant, error) -> None:
    """A failed tariff read returns None and the coordinator reports a failure."""
    resource = Resource(tariff=error)
    assert await sensor.tariff_data(hass, resource) is None
    coordinator = sensor.TariffCoordinator(hass, resource, 60)
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()  # pylint: disable=protected-access


@pytest.mark.parametrize("error", ERRORS)
async def test_tariff_coordinator_fails_on_unexpected_errors(
    hass: HomeAssistant, error
) -> None:
    """Errors that reach the tariff coordinator become UpdateFailed."""
    coordinator = sensor.TariffCoordinator(hass, Resource(), 60)
    with (
        patch.object(sensor, "tariff_data", side_effect=error),
        pytest.raises(UpdateFailed),
    ):
        await coordinator._async_update_data()  # pylint: disable=protected-access


async def test_missing_tariff_warns_once(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """pyglowmarkt's UnboundLocalError for a meter without a tariff warns once."""
    resource = Resource(tariff=UnboundLocalError("tariff"))
    resource.id = "no-tariff-meter"
    sensor._NO_TARIFF_WARNED.discard(resource.id)  # pylint: disable=protected-access
    assert await sensor.tariff_data(hass, resource) is None
    assert await sensor.tariff_data(hass, resource) is None
    assert caplog.text.count("No tariff data found") == 1


@pytest.mark.parametrize("error", ERRORS)
async def test_lifetime_keeps_total_on_failed_read(hass: HomeAssistant, error) -> None:
    """The lifetime sensor shares the daily coordinator, so a failed read keeps
    its last total, like the "(today)" sensors, rather than going unavailable."""
    resource = Resource(readings=error)
    coordinator = sensor.DataCoordinator(hass, resource, 15, track_days=True)
    # pylint: disable-next=protected-access
    assert await coordinator._async_update_data() is None
    lifetime = sensor.LifetimeEnergy(
        coordinator, resource, SimpleNamespace(id="ve-1", name=None)
    )
    lifetime._attr_native_value = 12.5  # pylint: disable=protected-access
    coordinator.data = None
    with patch.object(lifetime, "async_write_ha_state"):
        lifetime._handle_coordinator_update()  # pylint: disable=protected-access
    assert lifetime.native_value == 12.5


def test_unknown_classifier() -> None:
    """An unexpected resource type is named 'unknown' rather than failing."""
    assert sensor.supply_type(Resource("water.consumption")) == "unknown"


async def test_standing_charge_and_rate_in_pounds(hass: HomeAssistant) -> None:
    """Tariff values arrive in pence and are shown in pounds."""
    coordinator = sensor.TariffCoordinator(hass, Resource(), 60)
    coordinator.data = SimpleNamespace(
        current_rates=SimpleNamespace(
            standing_charge=SimpleNamespace(value=44.71),
            rate=SimpleNamespace(value=24.9),
        )
    )
    virtual_entity = SimpleNamespace(id="ve-1", name=None)
    standing = sensor.Standing(coordinator, Resource(), virtual_entity)
    rate = sensor.Rate(coordinator, Resource(), virtual_entity)
    for entity in (standing, rate):
        with patch.object(entity, "async_write_ha_state"):
            entity._handle_coordinator_update()  # pylint: disable=protected-access
    assert standing.native_value == 0.4471
    assert rate.native_value == 0.249
