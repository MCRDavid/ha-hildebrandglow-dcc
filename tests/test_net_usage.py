"""Negative half-hours on meters that report usage net of export."""

from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

from glowmarkt import KWH
import pytest

from custom_components.hildebrandglow_dcc.sensor import daily_data
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

HALF = timedelta(minutes=30)


def _resource(classifier: str, values: list[float]) -> MagicMock:
    """A resource whose readings start at local midnight, one per half-hour."""
    res = MagicMock()
    res.classifier = classifier
    res.id = "r"
    midnight = dt_util.start_of_local_day()
    res.get_readings.return_value = [
        [midnight + i * HALF, KWH(v)] for i, v in enumerate(values)
    ]
    return res


@pytest.fixture
async def london(hass: HomeAssistant):
    """Europe/London at 09:00 on a summer day."""
    await hass.config.async_set_time_zone("Europe/London")
    now = datetime(2026, 6, 11, 9, 0, tzinfo=dt_util.get_default_time_zone())
    with patch("homeassistant.util.dt.now", return_value=now):
        yield hass


async def test_usage_today_counts_negative_half_hours_as_zero(london) -> None:
    """Usage (today) only ever rises as negative half-hours arrive."""
    res = _resource("electricity.consumption", [0.4, -0.3, 0.2])
    total = await daily_data(london, res, catchup=False)
    assert total.value == pytest.approx(0.6)


async def test_cost_today_keeps_negative_half_hours(london) -> None:
    """Cost can genuinely be negative (for example Agile), so it is not floored."""
    res = _resource("electricity.consumption.cost", [10.0, -4.0])
    total = await daily_data(london, res, catchup=False)
    assert total.value == pytest.approx(6.0)


async def test_lifetime_counts_negative_half_hours_as_zero(london) -> None:
    """Per-day totals use the same floor as Usage (today)."""
    res = _resource("electricity.consumption", [0.5, -0.5, 0.25])
    total = await daily_data(london, res, catchup=False, since=date(2026, 6, 10))
    assert total.value == pytest.approx(0.75)
    assert total.days == {
        date(2026, 6, 10): 0.0,
        date(2026, 6, 11): pytest.approx(0.75),
    }
