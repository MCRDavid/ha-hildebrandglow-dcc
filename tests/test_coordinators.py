"""Error handling in the coordinators and the API helpers they call.

pyglowmarkt raises a bare RuntimeError when Glowmarkt answers with an error,
and lets requests' Timeout and ConnectionError through. Each must leave the
sensors in a sensible state: Glowmarkt failures mark them unavailable with a
one-line message (no traceback), and real bugs still reach the coordinator.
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
async def test_failed_readings_are_reported_as_glowmarkt(
    hass: HomeAssistant, error, caplog: pytest.LogCaptureFixture
) -> None:
    """A failed read marks the sensors unavailable, blaming Glowmarkt, no traceback."""
    coordinator = sensor.DataCoordinator(hass, Resource(readings=error), 15)
    with pytest.raises(UpdateFailed, match="Glowmarkt did not return readings"):
        await coordinator._async_update_data()  # pylint: disable=protected-access
    assert "Traceback" not in caplog.text
    assert "open an issue" not in caplog.text


async def test_failed_catchup_logs_quietly(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A Glowmarkt catch-up failure is a debug line, not an error with a traceback."""
    await sensor.daily_data(hass, Resource(catchup=RuntimeError("Request failed")))
    assert not [r for r in caplog.records if r.levelname in ("ERROR", "WARNING")]


async def test_catchup_bug_is_logged_but_reads(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A bug in the catch-up is logged with its traceback, and readings still load."""
    total = await sensor.daily_data(hass, Resource(catchup=KeyError("x")))
    assert total.value == 1.5
    assert "Unexpected error asking Glowmarkt to catch up" in caplog.text


@pytest.mark.parametrize(
    "error", [RuntimeError("Period PT5M not known"), KeyError("x"), TypeError("x")]
)
def test_not_glowmarkt_failures(error) -> None:
    """Only pyglowmarkt's request failure and network errors count as Glowmarkt's."""
    assert not sensor.is_glowmarkt_failure(error)


@pytest.mark.parametrize("error", [KeyError("x"), TypeError("x")])
async def test_bugs_reach_the_coordinator(hass: HomeAssistant, error) -> None:
    """Our own bugs are not dressed up as Glowmarkt outages."""
    for coordinator in (
        sensor.DataCoordinator(hass, Resource(readings=error), 15),
        sensor.TariffCoordinator(hass, Resource(tariff=error), 60),
        sensor.DataCoordinator(hass, Resource(readings=error), 15, track_days=True),
    ):
        with pytest.raises(type(error)):
            await coordinator._async_update_data()  # pylint: disable=protected-access


async def test_no_readings_yet(hass: HomeAssistant) -> None:
    """No readings at all (just after midnight) is not an error."""
    resource = Resource(readings=[])
    assert await sensor.daily_data(hass, resource, catchup=False) is None


@pytest.mark.parametrize("error", ERRORS)
async def test_tariff_errors(hass: HomeAssistant, error) -> None:
    """A failed tariff read is reported as a Glowmarkt failure."""
    coordinator = sensor.TariffCoordinator(hass, Resource(tariff=error), 60)
    with pytest.raises(UpdateFailed, match="Glowmarkt did not return the tariff"):
        await coordinator._async_update_data()  # pylint: disable=protected-access


async def test_meter_without_tariff_fails_update(hass: HomeAssistant) -> None:
    """A meter with no tariff at all leaves the tariff sensors unavailable."""
    resource = Resource(tariff=UnboundLocalError("tariff"))
    resource.id = "no-tariff-meter-2"
    coordinator = sensor.TariffCoordinator(hass, resource, 60)
    with pytest.raises(UpdateFailed, match="No tariff data"):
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
async def test_lifetime_coordinator_errors(hass: HomeAssistant, error) -> None:
    """A failed read for the lifetime sensors marks their data as failed."""
    coordinator = sensor.DataCoordinator(
        hass, Resource(readings=error), 15, track_days=True
    )
    with pytest.raises(UpdateFailed, match="Glowmarkt did not return"):
        await coordinator._async_update_data()  # pylint: disable=protected-access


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


@pytest.mark.parametrize(
    "rates",
    [
        SimpleNamespace(standing_charge=SimpleNamespace(value=None), rate=None),
        SimpleNamespace(),
        SimpleNamespace(
            standing_charge=SimpleNamespace(value=""),
            rate=SimpleNamespace(value=None),
        ),
    ],
)
async def test_missing_rate_makes_tariff_sensors_unavailable(
    hass: HomeAssistant, rates
) -> None:
    """Glowmarkt stopped sending a rate (upstream #60): unavailable, not a TypeError."""
    coordinator = sensor.TariffCoordinator(hass, Resource(), 60)
    coordinator.data = SimpleNamespace(current_rates=rates)
    virtual_entity = SimpleNamespace(id="ve-1", name=None)
    for cls in (sensor.Standing, sensor.Rate):
        entity = cls(coordinator, Resource(), virtual_entity)
        with patch.object(entity, "async_write_ha_state"):
            entity._handle_coordinator_update()  # pylint: disable=protected-access
        assert entity.native_value is None
        assert entity.available is False
