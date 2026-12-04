"""Platform for sensor integration."""

from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
from typing import Any

import requests
from requests.exceptions import ConnectionError, HTTPError, Timeout

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfEnergy, UnitOfReactiveEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.restore_state import ExtraStoredData
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BACKFILL_DAYS,
    CONF_DAILY_INTERVAL,
    CONF_LOOKBACK_HOURS,
    CONF_STATISTICS_INTERVAL,
    CONF_TARIFF_INTERVAL,
    DEFAULT_BACKFILL_DAYS,
    DEFAULT_DAILY_INTERVAL,
    DEFAULT_LOOKBACK_HOURS,
    DEFAULT_STATISTICS_INTERVAL,
    DEFAULT_TARIFF_INTERVAL,
    DOMAIN,
    ELEC_CONSUMPTION_CLASSIFIER,
    ELEC_EXPORT_CLASSIFIER,
    ELEC_EXPORT_REACTIVE_CLASSIFIER,
    ELEC_IMPORT_REACTIVE_CLASSIFIER,
    GAS_CONSUMPTION_CLASSIFIER,
    LIFETIME_MAX_CATCHUP_DAYS,
)
from .data import GlowConfigEntry
from .hourly_statistics import STATISTICS_CLASSIFIERS, HourlyStatisticsImporter

_LOGGER = logging.getLogger(__name__)

# Delay before the first hourly statistics import, so it doesn't run at the same
# time as the first daily and tariff refreshes.
STATISTICS_FIRST_RUN_DELAY = 60

# Hildebrand's guidance is to ask the DCC to catch up at most once every 30
# minutes per resource, as 30 minutes is the finest granularity of DCC data.
# Readings can still be polled more often; only the catch-up is throttled.
CATCHUP_MIN_INTERVAL = timedelta(minutes=30)
# Coordinator timers can fire a moment early (HA rounds the next refresh time
# down to the second), so a 30 minute refresh must not miss every other
# catch-up by a fraction of a second.
CATCHUP_TOLERANCE = timedelta(seconds=30)

# Meters already warned about having no tariff, so the warning isn't repeated
# every hour now that Cost (today) reads the tariff for the standing charge.
_NO_TARIFF_WARNED: set[str] = set()


@dataclass
class DailyTotal:
    """Today's usage or cost so far, and the local midnight it is counted from."""

    value: float
    start: datetime


# --- COORDINATOR CLASSES ---


class DataCoordinator(DataUpdateCoordinator):
    """Data update coordinator for daily usage and cost sensors."""

    def __init__(self, hass: HomeAssistant, glowmarkt_resource, daily_interval):
        """Initialize daily data coordinator."""
        self.resource = glowmarkt_resource
        self._last_catchup: datetime | None = None
        super().__init__(
            hass,
            _LOGGER,
            name=f"Daily Data {glowmarkt_resource.classifier}",
            update_interval=timedelta(minutes=daily_interval),
        )

    def _catchup_due(self) -> bool:
        """Return whether a DCC catch-up may be requested now, and record it."""
        now = dt_util.utcnow()
        if (
            self._last_catchup is not None
            and now - self._last_catchup < CATCHUP_MIN_INTERVAL - CATCHUP_TOLERANCE
        ):
            return False
        self._last_catchup = now
        return True

    async def _async_update_data(self):
        """Fetch data from daily usage API endpoint."""
        _LOGGER.debug(
            "DataCoordinator updating for resource %s", self.resource.classifier
        )
        try:
            value = await daily_data(
                self.hass, self.resource, catchup=self._catchup_due()
            )
            # If value is None, do not raise an exception,
            # which allows the coordinator to keep its previous state.
            if value is None:
                return None
            return value
        except HTTPError as ex:
            raise UpdateFailed(
                f"HTTP Error fetching daily data: {ex}, Status Code: {ex.response.status_code}"
            ) from ex
        except Timeout as ex:
            raise UpdateFailed(f"Timeout fetching daily data: {ex}") from ex
        except ConnectionError as ex:
            raise UpdateFailed(f"Connection error fetching daily data: {ex}") from ex
        except Exception as ex:
            _LOGGER.exception("Unexpected exception fetching daily data: %s", ex)
            raise UpdateFailed(f"Unknown error fetching daily data: {ex}") from ex


class TariffCoordinator(DataUpdateCoordinator):
    """Data update coordinator for the tariff sensors."""

    def __init__(self, hass: HomeAssistant, resource, tariff_interval) -> None:
        """Initialize tariff coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=f"Tariff Data {resource.classifier}",
            update_interval=timedelta(minutes=tariff_interval),
        )
        self.resource = resource

    async def _async_update_data(self):
        """Fetch data from tariff API endpoint."""
        _LOGGER.debug(
            "TariffCoordinator updating for resource %s", self.resource.classifier
        )
        try:
            tariff = await tariff_data(self.hass, self.resource)
            if tariff is None:
                # If tariff_data returns None, it means no data was successfully fetched.
                # Raise UpdateFailed to mark coordinator unavailable and propagate to sensors.
                raise UpdateFailed(
                    f"No tariff data received for {self.resource.classifier}"
                )
            return tariff
        except HTTPError as ex:
            _LOGGER.error(
                "HTTP Error fetching tariff data for %s: %s, Status Code: %s",
                self.resource.classifier,
                ex,
                ex.response.status_code,
            )
            raise UpdateFailed(f"Failed to fetch tariff data: {ex}") from ex
        except Exception as ex:
            _LOGGER.exception(
                "Error fetching tariff data for %s: %s", self.resource.classifier, ex
            )
            raise UpdateFailed(f"Failed to fetch tariff data: {ex}") from ex


class LifetimeCoordinator(DataUpdateCoordinator):
    """Data update coordinator for the lifetime (cumulative) sensors.

    Returns a dict of local date -> kWh total for every day from `since` up to
    today. Yesterday is always included so that readings which reach the DCC
    late are still counted once they arrive.
    """

    def __init__(self, hass: HomeAssistant, resource, daily_interval) -> None:
        """Initialize lifetime coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=f"Lifetime Data {resource.classifier}",
            update_interval=timedelta(minutes=daily_interval),
        )
        self.resource = resource
        # The first day still to be fetched. Set by the lifetime sensor once
        # it has restored its state; None means "from yesterday".
        self.since: date | None = None

    async def _async_update_data(self) -> dict[date, float]:
        """Fetch per-day totals from the readings API endpoint."""
        _LOGGER.debug(
            "LifetimeCoordinator updating for resource %s", self.resource.classifier
        )
        today = dt_util.now().date()
        start = today - timedelta(days=1)
        if self.since is not None:
            start = max(
                min(self.since, start),
                today - timedelta(days=LIFETIME_MAX_CATCHUP_DAYS),
            )
        try:
            return await lifetime_data(self.hass, self.resource, start)
        except HTTPError as ex:
            raise UpdateFailed(
                f"HTTP Error fetching lifetime data: {ex}, Status Code: {ex.response.status_code}"
            ) from ex
        except Timeout as ex:
            raise UpdateFailed(f"Timeout fetching lifetime data: {ex}") from ex
        except ConnectionError as ex:
            raise UpdateFailed(f"Connection error fetching lifetime data: {ex}") from ex
        except Exception as ex:
            _LOGGER.exception("Unexpected exception fetching lifetime data: %s", ex)
            raise UpdateFailed(f"Unknown error fetching lifetime data: {ex}") from ex


# --- HELPER FUNCTIONS ---


def supply_type(resource) -> str:
    """Return supply type."""
    if resource.classifier.startswith("electricity."):
        return "electricity"
    if "gas.consumption" in resource.classifier:
        return "gas"
    _LOGGER.error("Unknown classifier: %s. Please open an issue", resource.classifier)
    return "unknown"


def device_name(resource, virtual_entity) -> str:
    """Return device name. Includes name of virtual entity if it exists."""
    supply = supply_type(resource)
    if virtual_entity.name is not None:
        name = f"{virtual_entity.name} smart {supply} meter"
    else:
        name = f"Smart {supply} meter"
    return name


async def daily_data(
    hass: HomeAssistant, resource, catchup: bool = True
) -> DailyTotal | None:
    """Get the total for today (local time) so far from the API.

    ``catchup`` asks Glowmarkt to pull any missing readings from the DCC
    first. Callers throttle it to CATCHUP_MIN_INTERVAL.
    """
    _LOGGER.debug("Fetching today's data")
    now = dt_util.now()

    if catchup:
        try:
            await hass.async_add_executor_job(resource.catchup)
            _LOGGER.debug(
                "Successful GET to https://api.glowmarkt.com/api/v0-1/resource/%s/catchup",
                resource.id,
            )
        except HTTPError as ex:
            _LOGGER.error(
                "HTTP Error: %s, Status Code: %s", ex, ex.response.status_code
            )
        except Timeout as ex:
            _LOGGER.error("Timeout: %s", ex)
        except ConnectionError as ex:
            _LOGGER.error("Cannot connect: %s", ex)
        except Exception as ex:  # pylint: disable=broad-except
            _LOGGER.exception("Unexpected exception: %s. Please open an issue", ex)
    # pyglowmarkt converts aware datetimes to UTC and always queries with offset=0.
    # Local midnight is used directly: deriving it from the UTC date gave
    # yesterday's midnight between 00:00 and 01:00 during BST.
    t_from = dt_util.start_of_local_day(now)
    t_to = now.replace(second=0, microsecond=0)

    try:
        _LOGGER.debug(
            "Get readings from %s to %s for %s when now= %s",
            t_from,
            t_to,
            resource.classifier,
            now,
        )
        # Sum half-hourly readings rather than asking for a P1D total: P1D cost
        # buckets include the daily standing charge once for every UTC day the
        # range touches, so during BST "today" included two standing charges.
        # Approach from PR #85 by jameshoweee.
        readings = await hass.async_add_executor_job(
            resource.get_readings, t_from, t_to, "PT30M", "sum"
        )
        _LOGGER.debug("Successfully got daily usage for resource id %s", resource.id)
        _LOGGER.debug(
            "Readings for %s has %s entries", resource.classifier, len(readings)
        )
        if not readings:
            _LOGGER.debug("nothing returned")
            return None
        total = sum(
            reading[1].value
            for reading in readings
            if reading[1] is not None and reading[1].value is not None
        )
        _LOGGER.debug(
            "%s summed %d readings = %s", resource.classifier, len(readings), total
        )
        return DailyTotal(value=total, start=t_from)
    except HTTPError as ex:
        _LOGGER.error(
            "HTTP Error fetching daily data: %s, Status Code: %s",
            ex,
            ex.response.status_code,
        )
        return None
    except Timeout as ex:
        _LOGGER.error("Timeout: %s", ex)
        return None
    except ConnectionError as ex:
        _LOGGER.error("Cannot connect: %s", ex)
        return None
    except Exception as ex:
        _LOGGER.exception("Unexpected exception: %s. Please open an issue", ex)
        return None


async def lifetime_data(hass: HomeAssistant, resource, start: date) -> dict:
    """Get per-day totals (local days) from `start` to now from the API.

    Uses half-hourly readings so that each reading can be put in the right
    local day, whatever the time zone or daylight saving offset.
    """
    t_from = dt_util.start_of_local_day(start)
    t_to = dt_util.now().replace(second=0, microsecond=0)
    _LOGGER.debug(
        "Get lifetime readings from %s to %s for %s", t_from, t_to, resource.classifier
    )
    readings = await hass.async_add_executor_job(
        resource.get_readings, t_from, t_to, "PT30M", "sum", True
    )
    totals: dict[date, float] = {}
    day = start
    while day <= t_to.date():
        totals[day] = 0.0
        day += timedelta(days=1)
    for when, value in readings or []:
        if value.value is None:
            continue
        day = dt_util.as_local(when).date()
        if day in totals:
            totals[day] += float(value.value)
    _LOGGER.debug("Lifetime totals for %s: %s", resource.classifier, totals)
    return totals


async def tariff_data(hass: HomeAssistant, resource):
    """Get tariff data from the API."""
    try:
        tariff = await hass.async_add_executor_job(resource.get_tariff)
        _LOGGER.debug(
            "Successful GET to https://api.glowmarkt.com/api/v0-1/resource/%s/tariff",
            resource.id,
        )
        return tariff
    except UnboundLocalError:
        supply = supply_type(resource)
        if resource.id in _NO_TARIFF_WARNED:
            _LOGGER.debug("Still no tariff data for %s meter", supply)
            return None
        _NO_TARIFF_WARNED.add(resource.id)
        _LOGGER.warning(
            "No tariff data found for %s meter (id: %s), so Cost (today) will not include the standing charge. If you don't see tariff data for this meter in the Bright app, please disable the associated rate and standing charge sensors",
            supply,
            resource.id,
        )
        return None
    except HTTPError as ex:
        _LOGGER.error(
            "HTTP Error fetching tariff data for %s: %s, Status Code: %s",
            resource.classifier,
            ex,
            ex.response.status_code,
        )
        return None
    except Timeout as ex:
        _LOGGER.error(
            "Timeout fetching tariff data for %s: %s", resource.classifier, ex
        )
        return None
    except ConnectionError as ex:
        _LOGGER.error(
            "Connection error fetching tariff data for %s: %s", resource.classifier, ex
        )
        return None
    except Exception as ex:
        _LOGGER.exception(
            "Unexpected exception fetching tariff data for %s: %s. Please open an issue",
            resource.classifier,
            ex,
        )
        return None


async def _delayed_first_refresh(coordinator: DataUpdateCoordinator, delay: int = 5):
    """Perform first refresh after a delay."""
    _LOGGER.debug(
        "Scheduling delayed first refresh for %s in %d seconds", coordinator.name, delay
    )
    await asyncio.sleep(delay)
    await coordinator.async_request_refresh()
    _LOGGER.debug("Completed delayed first refresh for %s", coordinator.name)


# --- SENSOR BASE CLASS ---


class GlowDCCSensor(CoordinatorEntity, SensorEntity, ABC):
    """Base class for Hildebrand Glow DCC sensors."""

    def __init__(
        self, coordinator: DataUpdateCoordinator, resource, virtual_entity
    ) -> None:
        super().__init__(coordinator)
        self.resource = resource
        self.virtual_entity = virtual_entity

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information."""
        identifier_resource = self.resource
        if hasattr(self, "meter") and self.meter is not None:
            identifier_resource = self.meter.resource

        return DeviceInfo(
            identifiers={(DOMAIN, identifier_resource.id)},
            manufacturer="Hildebrand",
            model="Glow (DCC)",
            name=device_name(identifier_resource, self.virtual_entity),
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        if self.coordinator.data is not None:
            self._update_native_value(self.coordinator.data)
        self.async_write_ha_state()

    @abstractmethod
    def _update_native_value(self, data):
        """Abstract method to set the native value based on coordinator data."""
        pass


# --- SENSOR CLASSES ---


class Usage(GlowDCCSensor):
    """Sensor object for daily usage."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_has_entity_name = True
    _attr_name = "Usage (today)"
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self, coordinator: DataUpdateCoordinator, resource, virtual_entity
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, resource, virtual_entity)
        self._attr_unique_id = f"{resource.id}_usage_today"
        _LOGGER.debug("Created Usage sensor with unique_id: %s", self._attr_unique_id)

    @property
    def icon(self) -> str | None:
        """Icon to use in the frontend."""
        if self.resource.classifier == "gas.consumption":
            return "mdi:fire"
        return None

    @callback
    def _update_native_value(self, data: DailyTotal) -> None:
        """Set the native value for usage sensor from coordinator data."""
        self._attr_native_value = round(data.value, 2)


class Cost(GlowDCCSensor):
    """Today's cost: usage cost so far plus one day's standing charge.

    Usage cost is summed from half-hourly readings, which are placed in the
    right local day whatever the clock change. The standing charge comes from
    the meter's tariff and is added exactly once per local day. Glowmarkt's
    own daily (P1D) cost cannot be used for this: its days run from UTC
    midnight, so during British Summer Time a local day spans two of them.
    """

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_has_entity_name = True
    _attr_name = "Cost (today)"
    _attr_native_unit_of_measurement = "GBP"
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(
        self, coordinator: DataUpdateCoordinator, resource, virtual_entity
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, resource, virtual_entity)
        self.meter = None
        self.tariff_coordinator: TariffCoordinator | None = None
        self._usage: DailyTotal | None = None
        self._attr_unique_id = f"{resource.id}_cost_today"
        _LOGGER.debug("Created Cost sensor with unique_id: %s", self._attr_unique_id)

    async def async_added_to_hass(self) -> None:
        """Also follow the tariff, for the standing charge."""
        await super().async_added_to_hass()
        if self.tariff_coordinator is not None:
            self.async_on_remove(
                self.tariff_coordinator.async_add_listener(self._handle_tariff_update)
            )

    @callback
    def _handle_tariff_update(self) -> None:
        """Recalculate when the tariff changes."""
        if self._usage is not None:
            self._recalculate()
            self.async_write_ha_state()

    def _standing_charge(self) -> float | None:
        """Return today's standing charge in GBP, if the tariff is known."""
        if self.tariff_coordinator is None or not self.tariff_coordinator.data:
            return None
        try:
            pence = float(
                self.tariff_coordinator.data.current_rates.standing_charge.value
            )
        except (AttributeError, TypeError, ValueError):
            return None
        return pence / 100

    @callback
    def _update_native_value(self, data: DailyTotal) -> None:
        """Set the native value for cost sensor from coordinator data."""
        self._usage = data
        self._recalculate()

    def _recalculate(self) -> None:
        """Combine usage cost and the standing charge.

        last_reset marks the local midnight the total is counted from, so the
        recorder starts a new cycle at midnight instead of booking the drop
        back to zero as a negative cost.
        """
        usage = self._usage.value / 100
        standing = self._standing_charge()
        self._attr_native_value = round(usage + (standing or 0.0), 2)
        self._attr_last_reset = self._usage.start
        self._attr_extra_state_attributes = {
            "cost_without_standing_charge": round(usage, 2),
            "standing_charge": round(standing, 4) if standing is not None else None,
        }


class ExportUsage(GlowDCCSensor):
    """Sensor object for electricity exported to the grid today."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_has_entity_name = True
    _attr_icon = "mdi:transmission-tower-export"
    _attr_name = "Export (today)"
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self, coordinator: DataUpdateCoordinator, resource, virtual_entity
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, resource, virtual_entity)
        self.meter = None
        self._attr_unique_id = f"{resource.id}_export_today"
        _LOGGER.debug(
            "Created ExportUsage sensor with unique_id: %s", self._attr_unique_id
        )

    @callback
    def _update_native_value(self, data: DailyTotal) -> None:
        """Set the native value for export sensor from coordinator data."""
        self._attr_native_value = round(max(0.0, data.value), 2)


class ReactiveEnergyToday(GlowDCCSensor):
    """Sensor object for reactive energy imported or exported today."""

    _attr_device_class = SensorDeviceClass.REACTIVE_ENERGY
    _attr_entity_registry_enabled_default = False
    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = (
        UnitOfReactiveEnergy.KILO_VOLT_AMPERE_REACTIVE_HOUR
    )
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(
        self, coordinator: DataUpdateCoordinator, resource, virtual_entity
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, resource, virtual_entity)
        self.meter = None
        if resource.classifier == ELEC_IMPORT_REACTIVE_CLASSIFIER:
            self._attr_name = "Reactive import (today)"
        else:
            self._attr_name = "Reactive export (today)"
        self._attr_unique_id = f"{resource.id}_reactive_{resource.classifier}_today"
        _LOGGER.debug(
            "Created ReactiveEnergyToday sensor with unique_id: %s",
            self._attr_unique_id,
        )

    @callback
    def _update_native_value(self, data: DailyTotal) -> None:
        """Set the native value for reactive sensor from coordinator data."""
        self._attr_native_value = round(max(0.0, data.value), 2)


@dataclass
class LifetimeExtraStoredData(ExtraStoredData):
    """State kept between restarts by a lifetime sensor."""

    baseline: float
    days: dict[str, float]
    folded_through: str | None

    def as_dict(self) -> dict[str, Any]:
        """Return a dict representation of the stored data."""
        return {
            "baseline": self.baseline,
            "days": self.days,
            "folded_through": self.folded_through,
        }

    @classmethod
    def from_dict(cls, restored: dict[str, Any]) -> LifetimeExtraStoredData | None:
        """Initialize stored data from a dict."""
        try:
            return cls(
                float(restored["baseline"]),
                {str(k): float(v) for k, v in restored["days"].items()},
                restored.get("folded_through"),
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            return None


class LifetimeEnergy(GlowDCCSensor, RestoreSensor):
    """Ever-increasing energy total, built up from daily totals.

    Unlike the "(today)" sensors this never resets at midnight, so it behaves
    like a meter reading and suits the Energy dashboard. It starts from zero
    when first added, so it is not the reading on the meter itself.

    Today and yesterday stay open, so data that reaches the DCC late is still
    added. Older days are folded into a fixed baseline. The total never goes
    down: if the DCC revises a day downwards the higher figure is kept.
    """

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 2

    def __init__(
        self, coordinator: LifetimeCoordinator, resource, virtual_entity
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, resource, virtual_entity)
        self.meter = None
        if resource.classifier == ELEC_EXPORT_CLASSIFIER:
            self._attr_name = "Export (cumulative rolling)"
            self._attr_unique_id = f"{resource.id}_export_rolling"
            self._attr_icon = "mdi:transmission-tower-export"
        else:
            self._attr_name = "Usage (cumulative rolling)"
            self._attr_unique_id = f"{resource.id}_usage_rolling"
            if resource.classifier == GAS_CONSUMPTION_CLASSIFIER:
                self._attr_icon = "mdi:fire"
        self._baseline = 0.0
        self._days: dict[date, float] = {}
        self._folded_through: date | None = None
        # Set when only a bare state was restored (from the 1.6.0 betas):
        # the first update then carries that state on instead of re-adding.
        self._adopt_total: float | None = None
        _LOGGER.debug(
            "Created LifetimeEnergy sensor with unique_id: %s", self._attr_unique_id
        )

    async def async_added_to_hass(self) -> None:
        """Restore the running total, then start listening for updates."""
        extra = await self.async_get_last_extra_data()
        stored = LifetimeExtraStoredData.from_dict(extra.as_dict()) if extra else None
        if stored is not None:
            self._baseline = stored.baseline
            self._days = {date.fromisoformat(k): v for k, v in stored.days.items()}
            if stored.folded_through:
                self._folded_through = date.fromisoformat(stored.folded_through)
            self._attr_native_value = round(self._total(), 3)
        elif (last := await self.async_get_last_state()) is not None:
            try:
                self._adopt_total = float(last.state)
                self._attr_native_value = round(self._adopt_total, 3)
            except (TypeError, ValueError):
                self._adopt_total = None
        _LOGGER.debug(
            "Restored %s: baseline=%s days=%s folded_through=%s adopt=%s",
            self._attr_unique_id,
            self._baseline,
            self._days,
            self._folded_through,
            self._adopt_total,
        )
        self._set_since()
        await super().async_added_to_hass()

    @property
    def extra_restore_state_data(self) -> LifetimeExtraStoredData:
        """Return the data needed to carry on after a restart."""
        return LifetimeExtraStoredData(
            self._baseline,
            {k.isoformat(): v for k, v in self._days.items()},
            self._folded_through.isoformat() if self._folded_through else None,
        )

    def _total(self) -> float:
        return self._baseline + sum(self._days.values())

    def _set_since(self) -> None:
        """Tell the coordinator which days it still needs to fetch."""
        candidates = [d for d in self._days]
        if self._folded_through is not None:
            candidates.append(self._folded_through + timedelta(days=1))
        self.coordinator.since = min(candidates) if candidates else None

    @callback
    def _update_native_value(self, data: dict[date, float]) -> None:
        """Fold the per-day totals from the coordinator into the running total."""
        if not data:
            return
        previous = self._total()
        newest = max(data)
        for day in sorted(data):
            if self._folded_through is not None and day <= self._folded_through:
                continue
            value = max(0.0, data[day])
            self._days[day] = max(self._days.get(day, 0.0), value)

        if self._adopt_total is not None:
            # Carry on from the beta's total rather than adding today again.
            self._baseline = self._adopt_total - sum(self._days.values())
            self._adopt_total = None
            previous = self._total()

        # Close every day older than yesterday.
        keep_from = newest - timedelta(days=1)
        for day in sorted(d for d in self._days if d < keep_from):
            self._baseline += self._days.pop(day)
            self._folded_through = day
        if (
            self._folded_through is None
            or self._folded_through < keep_from - timedelta(days=1)
        ):
            self._folded_through = keep_from - timedelta(days=1)

        self._set_since()
        total = self._total()
        if total < previous:
            # Should not happen, but never let a meter style total go down.
            self._baseline += previous - total
            total = previous
        self._attr_native_value = round(total, 3)


class Standing(CoordinatorEntity, SensorEntity):
    """An entity using CoordinatorEntity."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_has_entity_name = True
    _attr_name = "Standing charge"
    _attr_native_unit_of_measurement = "GBP"
    _attr_entity_registry_enabled_default = False

    def __init__(
        self, coordinator: DataUpdateCoordinator, resource, virtual_entity
    ) -> None:
        """Pass coordinator to CoordinatorEntity."""
        super().__init__(coordinator)

        self._attr_unique_id = f"{resource.id}_standing_charge"
        _LOGGER.debug(
            "Created Standing sensor with unique_id: %s", self._attr_unique_id
        )

        self.resource = resource
        self.virtual_entity = virtual_entity

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        if self.coordinator.data:
            value = (
                float(self.coordinator.data.current_rates.standing_charge.value) / 100
            )
            self._attr_native_value = round(value, 4)
            self.async_write_ha_state()

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.resource.id)},
            manufacturer="Hildebrand",
            model="Glow (DCC)",
            name=device_name(self.resource, self.virtual_entity),
        )


class Rate(CoordinatorEntity, SensorEntity):
    """An entity using CoordinatorEntity."""

    # A unit price, not an amount of money: HA's MONETARY device class expects
    # an ISO 4217 currency unit and accumulates a sum. MEASUREMENT keeps
    # hourly mean/min/max long-term statistics instead.
    _attr_device_class = None
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_has_entity_name = True
    _attr_icon = "mdi:cash-multiple"
    _attr_name = "Rate"
    _attr_native_unit_of_measurement = "GBP/kWh"
    _attr_entity_registry_enabled_default = False

    def __init__(
        self, coordinator: DataUpdateCoordinator, resource, virtual_entity
    ) -> None:
        """Pass coordinator to CoordinatorEntity."""
        super().__init__(coordinator)

        self._attr_unique_id = f"{resource.id}_rate"
        _LOGGER.debug("Created Rate sensor with unique_id: %s", self._attr_unique_id)

        self.resource = resource
        self.virtual_entity = virtual_entity

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        if self.coordinator.data:
            value = float(self.coordinator.data.current_rates.rate.value) / 100
            self._attr_native_value = round(value, 4)
            self.async_write_ha_state()

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.resource.id)},
            manufacturer="Hildebrand",
            model="Glow (DCC)",
            name=device_name(self.resource, self.virtual_entity),
        )


def _schedule_statistics_import(
    hass: HomeAssistant, entry: GlowConfigEntry, importer: HourlyStatisticsImporter
) -> None:
    """Run the hourly statistics import shortly after setup, then periodically."""
    interval = entry.runtime_data.options.get(
        CONF_STATISTICS_INTERVAL, DEFAULT_STATISTICS_INTERVAL
    )

    @callback
    def _start_import(_now: datetime) -> None:
        # Background tasks owned by the entry are cancelled when it unloads.
        entry.async_create_background_task(
            hass, importer.async_run(), f"{DOMAIN} hourly statistics import"
        )

    entry.async_on_unload(
        async_call_later(hass, STATISTICS_FIRST_RUN_DELAY, _start_import)
    )
    entry.async_on_unload(
        async_track_time_interval(hass, _start_import, timedelta(minutes=interval))
    )
    _LOGGER.debug(
        "Hourly statistics import scheduled every %s minutes for %s statistics",
        interval,
        len(importer.sources),
    )


# --- ASYNC SETUP ENTRY FUNCTION ---


async def async_setup_entry(
    hass: HomeAssistant, entry: GlowConfigEntry, async_add_entities: Callable
) -> bool:
    """Set up the sensor platform."""
    _LOGGER.debug("Starting async_setup_entry in sensor platform.")
    entities: list = []
    meters: dict = {}
    daily_coordinators: dict[str, DataCoordinator] = {}
    tariff_coordinators: dict[str, TariffCoordinator] = {}
    lifetime_coordinators: dict[str, LifetimeCoordinator] = {}

    glowmarkt = entry.runtime_data.client
    options = entry.runtime_data.options
    # Get the daily and tariff intervals from the stored data, with a fallback default.
    daily_interval = options.get(CONF_DAILY_INTERVAL, DEFAULT_DAILY_INTERVAL)
    tariff_interval = options.get(CONF_TARIFF_INTERVAL, DEFAULT_TARIFF_INTERVAL)
    importer = HourlyStatisticsImporter(
        hass,
        glowmarkt,
        lookback_hours=options.get(CONF_LOOKBACK_HOURS, DEFAULT_LOOKBACK_HOURS),
        backfill_days=options.get(CONF_BACKFILL_DAYS, DEFAULT_BACKFILL_DAYS),
    )

    virtual_entities: dict = {}
    try:
        _LOGGER.debug("Fetching virtual entities from API...")
        virtual_entities = await hass.async_add_executor_job(
            glowmarkt.get_virtual_entities
        )
        _LOGGER.debug("Successful GET to %svirtualentity", glowmarkt.url)
    except HTTPError as ex:
        _LOGGER.error(
            "HTTP Error fetching virtual entities: Status Code %s - %s",
            ex.response.status_code,
            ex,
        )
        return False
    except (Timeout, ConnectionError) as ex:
        _LOGGER.error("Failed to get virtual entities: %s", ex)
        return False
    except Exception as ex:
        _LOGGER.exception("Unexpected exception: %s. Please open an issue", ex)
        return False

    for virtual_entity in virtual_entities:
        _LOGGER.debug("Found virtual entity: %s", virtual_entity.name)
        resources: dict = {}
        try:
            _LOGGER.debug(
                "Fetching resources for virtual entity %s...", virtual_entity.name
            )
            resources = await hass.async_add_executor_job(virtual_entity.get_resources)
            _LOGGER.debug(
                "Successful GET to %svirtualentity/%s/resources",
                glowmarkt.url,
                virtual_entity.id,
            )
        except HTTPError as ex:
            _LOGGER.error(
                "HTTP Error fetching resources for %s: Status Code %s - %s",
                virtual_entity.name,
                ex.response.status_code,
                ex,
            )
            continue
        except (Timeout, ConnectionError) as ex:
            _LOGGER.error("Failed to get resources: %s", ex)
            continue
        except Exception as ex:
            _LOGGER.exception("Unexpected exception: %s. Please open an issue", ex)
            continue

        for resource in resources:
            _LOGGER.debug(
                "Processing resource with classifier: %s", resource.classifier
            )
            if resource.classifier in STATISTICS_CLASSIFIERS:
                kind = "usage"
                if resource.classifier.endswith(".cost"):
                    kind = "cost"
                elif resource.classifier == ELEC_EXPORT_CLASSIFIER:
                    kind = "export"
                importer.add_resource(
                    resource, f"{device_name(resource, virtual_entity)} {kind}"
                )
            if resource.classifier in ["electricity.consumption", "gas.consumption"]:
                coordinator_key = f"{virtual_entity.id}_{resource.classifier}"
                if coordinator_key not in daily_coordinators:
                    daily_coordinators[coordinator_key] = DataCoordinator(
                        hass, resource, daily_interval
                    )
                    # Schedule delayed first refresh instead of immediate call
                    hass.async_create_task(
                        _delayed_first_refresh(daily_coordinators[coordinator_key], 5)
                    )

                usage_sensor = Usage(
                    daily_coordinators[coordinator_key], resource, virtual_entity
                )
                entities.append(usage_sensor)
                meters[resource.classifier] = usage_sensor
                _LOGGER.debug(
                    "Added Usage sensor to list for entity %s", resource.classifier
                )

                if coordinator_key not in tariff_coordinators:
                    tariff_coordinators[coordinator_key] = TariffCoordinator(
                        hass, resource, tariff_interval
                    )
                    # Schedule delayed first refresh instead of immediate call
                    hass.async_create_task(
                        _delayed_first_refresh(tariff_coordinators[coordinator_key], 5)
                    )

                standing_sensor = Standing(
                    tariff_coordinators[coordinator_key], resource, virtual_entity
                )
                entities.append(standing_sensor)
                _LOGGER.debug(
                    "Added Standing sensor to list for entity %s", resource.classifier
                )

                rate_sensor = Rate(
                    tariff_coordinators[coordinator_key], resource, virtual_entity
                )
                entities.append(rate_sensor)
                _LOGGER.debug(
                    "Added Rate sensor to list for entity %s", resource.classifier
                )

        for resource in resources:
            if resource.classifier in [
                ELEC_CONSUMPTION_CLASSIFIER,
                GAS_CONSUMPTION_CLASSIFIER,
                ELEC_EXPORT_CLASSIFIER,
            ]:
                coordinator_key = f"{virtual_entity.id}_{resource.classifier}"
                if coordinator_key not in lifetime_coordinators:
                    lifetime_coordinators[coordinator_key] = LifetimeCoordinator(
                        hass, resource, daily_interval
                    )
                    hass.async_create_task(
                        _delayed_first_refresh(
                            lifetime_coordinators[coordinator_key], 10
                        )
                    )

                lifetime_sensor = LifetimeEnergy(
                    lifetime_coordinators[coordinator_key], resource, virtual_entity
                )
                lifetime_sensor.meter = meters.get(ELEC_CONSUMPTION_CLASSIFIER)
                if resource.classifier == GAS_CONSUMPTION_CLASSIFIER:
                    lifetime_sensor.meter = meters.get(GAS_CONSUMPTION_CLASSIFIER)
                entities.append(lifetime_sensor)
                _LOGGER.debug(
                    "Added Lifetime sensor to list for entity %s", resource.classifier
                )

            if (
                resource.classifier == ELEC_EXPORT_CLASSIFIER
                or resource.classifier
                in [
                    ELEC_IMPORT_REACTIVE_CLASSIFIER,
                    ELEC_EXPORT_REACTIVE_CLASSIFIER,
                ]
            ):
                coordinator_key = f"{virtual_entity.id}_{resource.classifier}"
                if coordinator_key not in daily_coordinators:
                    daily_coordinators[coordinator_key] = DataCoordinator(
                        hass, resource, daily_interval
                    )
                    hass.async_create_task(
                        _delayed_first_refresh(daily_coordinators[coordinator_key], 8)
                    )

                if resource.classifier == ELEC_EXPORT_CLASSIFIER:
                    sensor = ExportUsage(
                        daily_coordinators[coordinator_key], resource, virtual_entity
                    )
                else:
                    sensor = ReactiveEnergyToday(
                        daily_coordinators[coordinator_key], resource, virtual_entity
                    )
                sensor.meter = meters.get(ELEC_CONSUMPTION_CLASSIFIER)
                entities.append(sensor)
                _LOGGER.debug(
                    "Added %s sensor to list for entity %s",
                    type(sensor).__name__,
                    resource.classifier,
                )

        for resource in resources:
            if resource.classifier == "gas.consumption.cost":
                coordinator_key = f"{virtual_entity.id}_{resource.classifier}"
                if coordinator_key not in daily_coordinators:
                    daily_coordinators[coordinator_key] = DataCoordinator(
                        hass, resource, daily_interval
                    )
                    # Schedule delayed first refresh instead of immediate call
                    hass.async_create_task(
                        _delayed_first_refresh(daily_coordinators[coordinator_key], 5)
                    )

                cost_sensor = Cost(
                    daily_coordinators[coordinator_key], resource, virtual_entity
                )
                cost_sensor.meter = meters["gas.consumption"]
                cost_sensor.tariff_coordinator = tariff_coordinators.get(
                    f"{virtual_entity.id}_{GAS_CONSUMPTION_CLASSIFIER}"
                )
                entities.append(cost_sensor)
                _LOGGER.debug("Added Gas Cost sensor to list.")
            elif resource.classifier == "electricity.consumption.cost":
                coordinator_key = f"{virtual_entity.id}_{resource.classifier}"
                if coordinator_key not in daily_coordinators:
                    daily_coordinators[coordinator_key] = DataCoordinator(
                        hass, resource, daily_interval
                    )
                    # Schedule delayed first refresh instead of immediate call
                    hass.async_create_task(
                        _delayed_first_refresh(daily_coordinators[coordinator_key], 5)
                    )

                cost_sensor = Cost(
                    daily_coordinators[coordinator_key], resource, virtual_entity
                )
                cost_sensor.meter = meters["electricity.consumption"]
                cost_sensor.tariff_coordinator = tariff_coordinators.get(
                    f"{virtual_entity.id}_{ELEC_CONSUMPTION_CLASSIFIER}"
                )
                entities.append(cost_sensor)
                _LOGGER.debug("Added Electricity Cost sensor to list.")

    _LOGGER.debug("Calling async_add_entities with %s entities", len(entities))
    async_add_entities(entities)
    _LOGGER.debug("async_add_entities call completed.")

    if importer.sources:
        _schedule_statistics_import(hass, entry, importer)

    return True
