"""Tests for the export, reactive and lifetime sensors."""

from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from freezegun.api import FrozenDateTimeFactory
from glowmarkt import KWH, Unknown
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    mock_restore_cache_with_extra_data,
)

from custom_components.hildebrandglow_dcc.const import DEFAULT_DAILY_INTERVAL, DOMAIN
from custom_components.hildebrandglow_dcc.hourly_statistics import (
    HourlyStatisticsImporter,
)
from custom_components.hildebrandglow_dcc.sensor import (
    DailyTotal,
    DataCoordinator,
    LifetimeEnergy,
    daily_data,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

D0 = date(2026, 6, 10)
D1 = D0 + timedelta(days=1)
D2 = D0 + timedelta(days=2)
D3 = D0 + timedelta(days=3)


def _resource(classifier: str, rid: str) -> MagicMock:
    res = MagicMock()
    res.classifier = classifier
    res.id = rid
    return res


def _lifetime_sensor(classifier: str = "electricity.consumption") -> LifetimeEnergy:
    coordinator = SimpleNamespace(since=None)
    ve = SimpleNamespace(name="Home", id="ve1")
    return LifetimeEnergy(coordinator, _resource(classifier, "res1"), ve)


# --- Lifetime accumulator logic ---


def test_lifetime_first_run_counts_yesterday_and_today() -> None:
    """A brand new sensor starts with yesterday plus today."""
    sensor = _lifetime_sensor()
    sensor._update_native_value({D0: 10.0, D1: 2.0})
    assert sensor.native_value == 12.0
    assert sensor.coordinator.since == D0


def test_lifetime_grows_within_a_day_and_ignores_drops() -> None:
    """Today's total can grow; a lower figure is ignored."""
    sensor = _lifetime_sensor()
    sensor._update_native_value({D0: 10.0, D1: 2.0})
    sensor._update_native_value({D0: 10.0, D1: 3.5})
    assert sensor.native_value == 13.5
    sensor._update_native_value({D0: 10.0, D1: 3.0})
    assert sensor.native_value == 13.5


def test_lifetime_midnight_rollover_does_not_reset() -> None:
    """At midnight the total carries on instead of resetting."""
    sensor = _lifetime_sensor()
    sensor._update_native_value({D0: 10.0, D1: 5.0})
    sensor._update_native_value({D1: 5.0, D2: 0.0})
    assert sensor.native_value == 15.0
    sensor._update_native_value({D1: 5.0, D2: 1.0})
    assert sensor.native_value == 16.0
    # D0 is closed into the baseline, so a late change to it is ignored.
    sensor._update_native_value({D0: 99.0, D1: 5.0, D2: 1.0})
    assert sensor.native_value == 16.0


def test_lifetime_late_data_for_yesterday_is_added() -> None:
    """Readings for yesterday that arrive after midnight still count."""
    sensor = _lifetime_sensor()
    sensor._update_native_value({D0: 10.0, D1: 5.0})
    sensor._update_native_value({D1: 6.5, D2: 0.2})
    assert sensor.native_value == pytest.approx(16.7)


def test_lifetime_catches_up_after_downtime() -> None:
    """Days missed while offline are added once data for them is fetched."""
    sensor = _lifetime_sensor()
    sensor._update_native_value({D0: 10.0, D1: 5.0})
    assert sensor.coordinator.since == D0
    # Offline for two days; the coordinator fetches from `since`.
    sensor._update_native_value({D0: 10.0, D1: 6.0, D2: 7.0, D3: 1.0})
    assert sensor.native_value == 24.0
    assert sensor.coordinator.since == D2


def test_lifetime_negative_values_are_ignored() -> None:
    """A negative daily figure never lowers the total."""
    sensor = _lifetime_sensor()
    sensor._update_native_value({D0: 1.0, D1: -4.0})
    assert sensor.native_value == 1.0


def test_lifetime_names_and_ids() -> None:
    """Export and gas get their own names; IDs match the 1.6.0 betas."""
    usage = _lifetime_sensor()
    export = _lifetime_sensor("electricity.export")
    assert usage.unique_id == "res1_usage_rolling"
    assert usage.name == "Usage (cumulative rolling)"
    assert export.unique_id == "res1_export_rolling"
    assert export.name == "Export (cumulative rolling)"
    assert _lifetime_sensor("gas.consumption").icon == "mdi:fire"


# --- Fetching per-day totals ---


async def test_per_day_totals_group_by_local_day(hass: HomeAssistant) -> None:
    """Half-hourly readings are summed into local (UK) days, across BST."""
    await hass.config.async_set_time_zone("Europe/London")
    with patch(
        "homeassistant.util.dt.now",
        return_value=datetime(
            2026, 6, 11, 9, 0, tzinfo=dt_util.get_default_time_zone()
        ),
    ):
        utc = dt_util.UTC
        readings = [
            # 23:30 BST on the 9th: before the window, ignored
            [datetime(2026, 6, 9, 22, 30, tzinfo=utc), KWH(9.0)],
            # 00:00 BST on the 10th is 23:00 UTC on the 9th
            [datetime(2026, 6, 9, 23, 0, tzinfo=utc), KWH(1.0)],
            [datetime(2026, 6, 10, 22, 30, tzinfo=utc), KWH(0.5)],
            [datetime(2026, 6, 10, 23, 0, tzinfo=utc), KWH(0.25)],
            [datetime(2026, 6, 11, 7, 0, tzinfo=utc), Unknown(None)],
        ]
        res = _resource("electricity.consumption", "r")
        res.get_readings.return_value = readings
        result = await daily_data(hass, res, catchup=False, since=D0)

    assert result.days == {D0: 1.5, D1: 0.25}
    # Today's total comes from the same request.
    assert result.value == 0.25
    assert result.start == datetime(2026, 6, 11, tzinfo=dt_util.get_default_time_zone())
    res.get_readings.assert_called_once()
    t_from, t_to, period, func, nulls = res.get_readings.call_args.args
    assert period == "PT30M"
    assert func == "sum"
    assert nulls is True
    assert t_from == datetime(2026, 6, 10, tzinfo=dt_util.get_default_time_zone())


async def test_coordinator_caps_catch_up(hass: HomeAssistant) -> None:
    """The coordinator never asks for more than a week of history."""
    res = _resource("electricity.consumption", "r")
    coordinator = DataCoordinator(hass, res, 15)
    today = dt_util.now().date()
    with patch(
        "custom_components.hildebrandglow_dcc.sensor.daily_data",
        return_value=None,
    ) as fetch:
        # Without a lifetime sensor only today is read.
        await coordinator._async_update_data()
        assert fetch.call_args.kwargs["since"] is None
        coordinator.track_days = True
        await coordinator._async_update_data()
        assert fetch.call_args.kwargs["since"] == today - timedelta(days=1)
        coordinator.since = today - timedelta(days=30)
        await coordinator._async_update_data()
        assert fetch.call_args.kwargs["since"] == today - timedelta(days=7)


async def test_lifetime_sensor_uses_days_from_coordinator(
    hass: HomeAssistant,
) -> None:
    """The lifetime sensor takes the per-day totals from the shared data."""
    sensor = _lifetime_sensor()
    sensor.async_write_ha_state = MagicMock()
    sensor.coordinator.data = DailyTotal(
        value=2.0, start=dt_util.start_of_local_day(), days={D0: 10.0, D1: 2.0}
    )
    sensor._handle_coordinator_update()
    assert sensor.native_value == 12.0


# --- Full integration setup ---


def _mock_client(export_value: float = 4.2):
    """Return a fake BrightClient with one electricity (import+export) and gas meter."""
    elec = _resource("electricity.consumption", "elec")
    elec_cost = _resource("electricity.consumption.cost", "elec_cost")
    export = _resource("electricity.export", "export")
    reactive_in = _resource("electricity.import.reactive", "rin")
    reactive_out = _resource("electricity.export.reactive", "rout")
    gas = _resource("gas.consumption", "gas")

    def readings(value):
        def _get(t_from, t_to, period, func, nulls=False):
            if not nulls:
                # Daily total for today: one reading
                return [[t_from, KWH(value)]]
            # Lifetime fetch: one reading at the start of each requested day
            return [
                [t_from, KWH(value)],
                [t_from + timedelta(days=1), KWH(value)],
            ]

        return _get

    elec.get_readings.side_effect = readings(7.5)
    elec_cost.get_readings.side_effect = readings(250.0)
    export.get_readings.side_effect = readings(export_value)
    reactive_in.get_readings.side_effect = readings(0.4)
    reactive_out.get_readings.side_effect = readings(0.6)
    gas.get_readings.side_effect = readings(20.0)
    for res in (elec, gas):
        res.get_tariff.return_value = SimpleNamespace(
            current_rates=SimpleNamespace(
                standing_charge=SimpleNamespace(value=50.0),
                rate=SimpleNamespace(value=25.0),
            )
        )

    ve = MagicMock()
    ve.name = "Home"
    ve.id = "ve1"
    ve.get_resources.return_value = [
        elec,
        elec_cost,
        export,
        reactive_in,
        reactive_out,
        gas,
    ]
    client = MagicMock()
    client.url = "https://example.invalid/"
    client.get_virtual_entities.return_value = [ve]
    return client


async def _setup(hass: HomeAssistant, freezer: FrozenDateTimeFactory, client):
    await hass.config.async_set_time_zone("Europe/London")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"username": "u", "password": "p"},
        entry_id="e1",
        version=6,
    )
    entry.add_to_hass(hass)
    with (
        patch("custom_components.hildebrandglow_dcc.GlowClient", return_value=client),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        # The first refresh is delayed by a few seconds after setup.
        freezer.tick(timedelta(seconds=15))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    return entry


async def test_setup_creates_export_and_lifetime_sensors(
    recorder_mock,
    hass: HomeAssistant,
    enable_custom_integrations,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Export, reactive and lifetime sensors are created on the right devices."""
    freezer.move_to("2026-06-11 09:00:00+01:00")
    await _setup(hass, freezer, _mock_client())

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    def entity(unique_id):
        entity_id = ent_reg.async_get_entity_id("sensor", DOMAIN, unique_id)
        assert entity_id, unique_id
        return ent_reg.async_get(entity_id)

    export = entity("export_export_today")
    assert hass.states.get(export.entity_id).state == "4.2"
    assert hass.states.get(export.entity_id).attributes["state_class"] == (
        "total_increasing"
    )

    reactive = entity("rin_reactive_electricity.import.reactive_today")
    assert reactive.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    entity("rout_reactive_electricity.export.reactive_today")

    # Yesterday + today, each with one reading in this fake
    usage_life = hass.states.get(entity("elec_usage_rolling").entity_id)
    assert float(usage_life.state) == 15.0
    assert usage_life.attributes["state_class"] == "total_increasing"
    assert usage_life.attributes["device_class"] == "energy"
    assert (
        float(hass.states.get(entity("export_export_rolling").entity_id).state) == 8.4
    )
    assert float(hass.states.get(entity("gas_usage_rolling").entity_id).state) == 40.0

    # Export and lifetime sensors live on the electricity meter device
    elec_device = dev_reg.async_get_device(identifiers={(DOMAIN, "elec")})
    gas_device = dev_reg.async_get_device(identifiers={(DOMAIN, "gas")})
    assert export.device_id == elec_device.id
    assert reactive.device_id == elec_device.id
    assert entity("export_export_rolling").device_id == elec_device.id
    assert entity("gas_usage_rolling").device_id == gas_device.id
    assert dev_reg.async_get_device(identifiers={(DOMAIN, "export")}) is None


async def test_setup_without_export_resources(
    recorder_mock,
    hass: HomeAssistant,
    enable_custom_integrations,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Accounts without export get no export sensors."""
    freezer.move_to("2026-06-11 09:00:00+01:00")
    client = _mock_client()
    ve = client.get_virtual_entities.return_value[0]
    ve.get_resources.return_value = [
        r
        for r in ve.get_resources.return_value
        if "export" not in r.classifier and "reactive" not in r.classifier
    ]
    await _setup(hass, freezer, client)
    ent_reg = er.async_get(hass)
    ids = {e.unique_id for e in ent_reg.entities.values()}
    assert "elec_usage_rolling" in ids
    assert not any("export" in i or "reactive" in i for i in ids)


async def test_lifetime_restores_after_restart(
    recorder_mock,
    hass: HomeAssistant,
    enable_custom_integrations,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Stored state is carried on, not counted twice."""
    freezer.move_to("2026-06-11 09:00:00+01:00")
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(
                    "sensor.home_smart_electricity_meter_usage_cumulative_rolling",
                    "112.0",
                ),
                {
                    "baseline": 100.0,
                    "days": {"2026-06-10": 7.5, "2026-06-11": 4.5},
                    "folded_through": "2026-06-09",
                },
            )
        ],
    )
    await _setup(hass, freezer, _mock_client())
    state = hass.states.get(
        "sensor.home_smart_electricity_meter_usage_cumulative_rolling"
    )
    # Today grew from 4.5 to 7.5, yesterday unchanged at 7.5
    assert float(state.state) == 115.0


async def test_lifetime_adopts_beta_state(
    recorder_mock,
    hass: HomeAssistant,
    enable_custom_integrations,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A state saved by the 1.6.0 betas (no extra data) is carried on."""
    freezer.move_to("2026-06-11 09:00:00+01:00")
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(
                    "sensor.home_smart_electricity_meter_usage_cumulative_rolling",
                    "500.0",
                ),
                {},
            )
        ],
    )
    await _setup(hass, freezer, _mock_client())
    state = hass.states.get(
        "sensor.home_smart_electricity_meter_usage_cumulative_rolling"
    )
    assert float(state.state) == 500.0


async def test_export_gets_hourly_statistic(
    recorder_mock,
    hass: HomeAssistant,
    enable_custom_integrations,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Export is imported as an hourly kWh statistic named after the meter."""
    freezer.move_to("2026-06-11 09:00:00+01:00")
    added = []
    original = HourlyStatisticsImporter.add_resource

    def spy(self, resource, name, *args):
        added.append((resource.classifier, name))
        return original(self, resource, name, *args)

    with patch.object(HourlyStatisticsImporter, "add_resource", spy):
        await _setup(hass, freezer, _mock_client())
    assert ("electricity.export", "Home smart electricity meter export") in added
    assert (
        "electricity.consumption",
        "Home smart electricity meter usage",
    ) in added
    assert not any("reactive" in classifier for classifier, _ in added)


async def test_one_readings_request_per_resource_per_refresh(
    recorder_mock,
    hass: HomeAssistant,
    enable_custom_integrations,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Today and lifetime sensors share one PT30M request per refresh."""
    freezer.move_to("2026-06-11 09:00:00+01:00")
    client = _mock_client()
    await _setup(hass, freezer, client)
    resources = {
        r.classifier: r
        for r in client.get_virtual_entities.return_value[0].get_resources()
    }
    for classifier in (
        "electricity.consumption",
        "gas.consumption",
        "electricity.export",
        "electricity.consumption.cost",
    ):
        assert resources[classifier].get_readings.call_count == 1, classifier

    # The next scheduled refresh again makes one request each.
    freezer.tick(timedelta(minutes=DEFAULT_DAILY_INTERVAL))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    for classifier in ("electricity.consumption", "gas.consumption"):
        assert resources[classifier].get_readings.call_count == 2, classifier
