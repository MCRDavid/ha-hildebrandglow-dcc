"""Platform for sensor integration."""

from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import logging
from typing import Any

from requests.exceptions import RequestException

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfEnergy, UnitOfReactiveEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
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
from .hourly_statistics import (
    STATISTICS_CLASSIFIERS,
    HourlyStatisticsImporter,
    usage_reading,
)

_LOGGER = logging.getLogger(__name__)

# Sensors only read coordinator data, which the coordinators already fetch one
# request at a time, so entity updates need no limit.
PARALLEL_UPDATES = 0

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

# Where the README explains what to do when a meter has no tariff.
MISSING_TARIFF_URL = (
    "https://github.com/jonandel/ha-hildebrandglow-dcc#no-tariff-in-the-bright-app"
)

# Where Hildebrand announces Glowmarkt outages. They have no status page.
GLOWMARKT_FORUM = "https://forum.glowmarkt.com"


def is_glowmarkt_failure(ex: BaseException) -> bool:
    """Return whether an error came from Glowmarkt or the network, not from us.

    pyglowmarkt raises a bare RuntimeError("Request failed") for any reply
    other than 200, and lets requests' Timeout and ConnectionError through.
    """
    if isinstance(ex, RequestException):
        return True
    return isinstance(ex, RuntimeError) and str(ex) == "Request failed"


def glowmarkt_update_failed(ex: BaseException, what: str, resource) -> UpdateFailed:
    """Describe a Glowmarkt failure as a one-line UpdateFailed.

    The coordinator logs it once, without a traceback, marks the sensors
    unavailable and logs again when Glowmarkt recovers.
    """
    return UpdateFailed(
        f"Glowmarkt did not return {what} for {resource.classifier} ({ex}). "
        "This is usually a problem at Glowmarkt and clears by itself. If the "
        "Bright app has no data either, see the Glowmarkt forum for outages: "
        f"{GLOWMARKT_FORUM}"
    )


def tariff_value(tariff, name: str) -> float | None:
    """Return a tariff value (rate or standing_charge) in pounds, if Glowmarkt sent it.

    Glowmarkt sometimes sends a tariff without a rate or standing charge
    (upstream issue #60), so a missing or empty value is None, not an error.
    """
    try:
        pence = float(getattr(tariff.current_rates, name).value)
    except (AttributeError, TypeError, ValueError):
        return None
    return pence / 100


@dataclass
class DailyTotal:
    """Today's usage or cost so far, and the local midnight it is counted from.

    ``days`` holds per local day totals when the coordinator also feeds a
    lifetime sensor (see ``DataCoordinator.track_days``), and is empty otherwise.
    """

    value: float
    start: datetime
    days: dict[date, float] = field(default_factory=dict)


# Resources with a lifetime (cumulative rolling) sensor. Their daily
# coordinator also reads per-day totals for it.
LIFETIME_CLASSIFIERS = (
    ELEC_CONSUMPTION_CLASSIFIER,
    GAS_CONSUMPTION_CLASSIFIER,
    ELEC_EXPORT_CLASSIFIER,
)


# --- COORDINATOR CLASSES ---


class DataCoordinator(DataUpdateCoordinator):
    """Data update coordinator for one resource's half-hourly readings.

    Feeds the "(today)" sensors and, for resources that have one, the lifetime
    sensor, so each refresh makes a single readings request per resource.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        glowmarkt_resource,
        daily_interval,
        track_days: bool = False,
    ):
        """Initialize daily data coordinator."""
        self.resource = glowmarkt_resource
        self._last_catchup: datetime | None = None
        # True when a lifetime sensor uses this coordinator: each refresh then
        # reads from `since` (at least yesterday) instead of local midnight and
        # also returns per-day totals.
        self.track_days = track_days
        # The first day the lifetime sensor still needs. Set by the sensor once
        # it has restored its state; None means "from yesterday".
        self.since: date | None = None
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

    def _first_day(self) -> date:
        """Return the first local day to read for the lifetime sensor.

        Yesterday is always read, so readings which reach the DCC late are
        still counted once they arrive. After downtime it reaches back to
        `since`, but never more than LIFETIME_MAX_CATCHUP_DAYS.
        """
        today = dt_util.now().date()
        start = today - timedelta(days=1)
        if self.since is not None:
            start = max(
                min(self.since, start),
                today - timedelta(days=LIFETIME_MAX_CATCHUP_DAYS),
            )
        return start

    async def _async_update_data(self):
        """Fetch data from daily usage API endpoint."""
        _LOGGER.debug(
            "DataCoordinator updating for resource %s", self.resource.classifier
        )
        try:
            # None (no readings yet today) keeps the previous state.
            return await daily_data(
                self.hass,
                self.resource,
                catchup=self._catchup_due(),
                since=self._first_day() if self.track_days else None,
            )
        except Exception as ex:
            if is_glowmarkt_failure(ex):
                raise glowmarkt_update_failed(ex, "readings", self.resource) from ex
            # Anything else is a bug here: the coordinator logs the traceback.
            raise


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
        # Whether Glowmarkt has a tariff for the meter: None until the first
        # successful read, and unchanged by failed reads, so an outage is
        # never taken for a missing tariff.
        self.has_tariff: bool | None = None

    async def _async_update_data(self):
        """Fetch the tariff, or None when Glowmarkt has no tariff for the meter.

        A meter without a tariff is a normal state, not a failed update: the
        Rate, Standing charge and Cost (today) sensors are unavailable and no
        cost statistics are imported, as Glowmarkt prices every half-hour at
        zero without a tariff. A repair issue tells the user how to add one.
        Only Glowmarkt or network failures fail the update.
        """
        _LOGGER.debug(
            "TariffCoordinator updating for resource %s", self.resource.classifier
        )
        try:
            tariff = await tariff_data(self.hass, self.resource)
        except Exception as ex:
            if is_glowmarkt_failure(ex):
                raise glowmarkt_update_failed(ex, "the tariff", self.resource) from ex
            raise
        self.has_tariff = tariff is not None
        return tariff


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
    hass: HomeAssistant, resource, catchup: bool = True, since: date | None = None
) -> DailyTotal | None:
    """Get the total for today (local time) so far from the API.

    ``catchup`` asks Glowmarkt to pull any missing readings from the DCC
    first. Callers throttle it to CATCHUP_MIN_INTERVAL.

    With ``since`` the same request reads from that local day instead of
    today, and the result also carries per-day totals for the lifetime sensor.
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
        except Exception as ex:  # pylint: disable=broad-except
            # The catch-up is optional: the readings below still show what
            # Glowmarkt has, and if Glowmarkt is down that request reports it.
            if is_glowmarkt_failure(ex):
                _LOGGER.debug("Catch-up for %s failed: %s", resource.classifier, ex)
            else:
                _LOGGER.exception(
                    "Unexpected error asking Glowmarkt to catch up %s",
                    resource.classifier,
                )
    # pyglowmarkt converts aware datetimes to UTC and always queries with offset=0.
    # Local midnight is used directly: deriving it from the UTC date gave
    # yesterday's midnight between 00:00 and 01:00 during BST.
    today_start = dt_util.start_of_local_day(now)
    t_from = today_start if since is None else dt_util.start_of_local_day(since)
    t_to = now.replace(second=0, microsecond=0)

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
    if since is None:
        readings = await hass.async_add_executor_job(
            resource.get_readings, t_from, t_to, "PT30M", "sum"
        )
    else:
        # nulls=True leaves out half hours with no data yet, rather than
        # reporting them as zero.
        readings = await hass.async_add_executor_job(
            resource.get_readings, t_from, t_to, "PT30M", "sum", True
        )
    _LOGGER.debug("Successfully got daily usage for resource id %s", resource.id)
    _LOGGER.debug("Readings for %s has %s entries", resource.classifier, len(readings))
    if not readings:
        _LOGGER.debug("nothing returned")
        return None
    if since is not None:
        days = _per_day_totals(readings, since, t_to.date())
        _LOGGER.debug("Per-day totals for %s: %s", resource.classifier, days)
        return DailyTotal(
            value=days.get(today_start.date(), 0.0), start=today_start, days=days
        )
    # Energy half-hours are floored at zero one by one (see usage_reading);
    # cost is summed as reported, since it can genuinely be negative.
    clamp = usage_reading if not resource.classifier.endswith(".cost") else float
    total = sum(
        clamp(reading[1].value)
        for reading in readings
        if reading[1] is not None and reading[1].value is not None
    )
    _LOGGER.debug(
        "%s summed %d readings = %s", resource.classifier, len(readings), total
    )
    return DailyTotal(value=total, start=t_from)


def _per_day_totals(readings, first: date, last: date) -> dict[date, float]:
    """Sum half-hourly readings into local days, from `first` to `last`.

    Each reading is put in its own local day, whatever the time zone or
    daylight saving offset. Days with no readings yet count as zero.
    """
    totals: dict[date, float] = {}
    day = first
    while day <= last:
        totals[day] = 0.0
        day += timedelta(days=1)
    for when, value in readings:
        if value is None or value.value is None:
            continue
        day = dt_util.as_local(when).date()
        if day in totals:
            # Only energy resources have lifetime sensors, so always floored.
            totals[day] += usage_reading(value.value)
    return totals


def missing_tariff_issue_id(resource) -> str:
    """Return the repair issue id for a meter without a tariff."""
    return f"missing_tariff_{resource.id}"


async def tariff_data(hass: HomeAssistant, resource):
    """Get the meter's tariff, or None if Glowmarkt has none for it.

    With no tariff Glowmarkt answers with an empty data list, and pyglowmarkt
    0.5.6 then raises UnboundLocalError at its final ``return t``. That means
    no tariff is set in the Bright app, so a repair issue says so until a
    tariff appears. Any other error from parsing is left to the coordinator,
    so a changed API response shows up as a bug rather than as no tariff.
    """
    issue_id = missing_tariff_issue_id(resource)
    try:
        tariff = await hass.async_add_executor_job(resource.get_tariff)
    except UnboundLocalError:
        supply = supply_type(resource)
        if ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None:
            _LOGGER.info(
                "Glowmarkt has no tariff for the %s meter (id: %s). Rate "
                "and Standing charge are unavailable and Cost (today) has no "
                "standing charge until a tariff is set in the Bright app",
                supply,
                resource.id,
            )
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            is_persistent=False,
            learn_more_url=MISSING_TARIFF_URL,
            severity=ir.IssueSeverity.WARNING,
            translation_key="missing_tariff",
            translation_placeholders={"supply": supply},
        )
        return None
    _LOGGER.debug(
        "Successful GET to https://api.glowmarkt.com/api/v0-1/resource/%s/tariff",
        resource.id,
    )
    ir.async_delete_issue(hass, DOMAIN, issue_id)
    return tariff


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

    @property
    def available(self) -> bool:
        """Unavailable while Glowmarkt has no tariff for the meter.

        Without a tariff Glowmarkt prices every half-hour at zero, so a cost
        of 0.00 would look real but mean nothing.
        """
        if self.tariff_coordinator is not None and (
            self.tariff_coordinator.has_tariff is False
        ):
            return False
        return super().available

    def _standing_charge(self) -> float | None:
        """Return today's standing charge in GBP, if the tariff is known."""
        if self.tariff_coordinator is None or not self.tariff_coordinator.data:
            return None
        return tariff_value(self.tariff_coordinator.data, "standing_charge")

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

    def __init__(self, coordinator: DataCoordinator, resource, virtual_entity) -> None:
        """Initialize the sensor."""
        # Shares the resource's daily coordinator, created with track_days so
        # it reads per-day totals too: one readings request per refresh.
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
    def _handle_coordinator_update(self) -> None:
        """Take the per-day totals from the shared daily coordinator."""
        data = self.coordinator.data
        if data is not None and data.days:
            self._update_native_value(data.days)
        self.async_write_ha_state()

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
        value = tariff_value(self.coordinator.data, "standing_charge")
        self._attr_native_value = None if value is None else round(value, 4)
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Unavailable when the meter has no tariff or it has no standing charge."""
        return super().available and self._attr_native_value is not None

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
        value = tariff_value(self.coordinator.data, "rate")
        self._attr_native_value = None if value is None else round(value, 4)
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Unavailable when the meter has no tariff or it has no unit rate."""
        return super().available and self._attr_native_value is not None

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


def _tariff_lookup(
    tariff_coordinators: dict[str, TariffCoordinator], key: str
) -> Callable[[], bool | None]:
    """Return whether the meter behind a cost resource has a tariff.

    The tariff coordinator is looked up when called, as it may be created
    after the cost resource is registered. A cost resource without a usage
    resource has no tariff to check, so its costs are imported as sent.
    """

    def has_tariff() -> bool | None:
        coordinator = tariff_coordinators.get(key)
        return True if coordinator is None else coordinator.has_tariff

    return has_tariff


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

    for virtual_entity, resources in entry.runtime_data.meters:
        _LOGGER.debug("Found virtual entity: %s", virtual_entity.name)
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
                has_tariff = None
                if kind == "cost":
                    has_tariff = _tariff_lookup(
                        tariff_coordinators,
                        f"{virtual_entity.id}_{resource.classifier.removesuffix('.cost')}",
                    )
                importer.add_resource(
                    resource,
                    f"{device_name(resource, virtual_entity)} {kind}",
                    has_tariff,
                )
            if resource.classifier in ["electricity.consumption", "gas.consumption"]:
                coordinator_key = f"{virtual_entity.id}_{resource.classifier}"
                if coordinator_key not in daily_coordinators:
                    daily_coordinators[coordinator_key] = DataCoordinator(
                        hass,
                        resource,
                        daily_interval,
                        track_days=resource.classifier in LIFETIME_CLASSIFIERS,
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
            if resource.classifier in LIFETIME_CLASSIFIERS:
                coordinator_key = f"{virtual_entity.id}_{resource.classifier}"
                if coordinator_key not in daily_coordinators:
                    # Only export reaches here without one; it is the same
                    # coordinator the Export (today) sensor uses below.
                    daily_coordinators[coordinator_key] = DataCoordinator(
                        hass, resource, daily_interval, track_days=True
                    )
                    hass.async_create_task(
                        _delayed_first_refresh(daily_coordinators[coordinator_key], 8)
                    )

                lifetime_sensor = LifetimeEnergy(
                    daily_coordinators[coordinator_key], resource, virtual_entity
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
                        hass,
                        resource,
                        daily_interval,
                        track_days=resource.classifier in LIFETIME_CLASSIFIERS,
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
                        hass,
                        resource,
                        daily_interval,
                        track_days=resource.classifier in LIFETIME_CLASSIFIERS,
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
                        hass,
                        resource,
                        daily_interval,
                        track_days=resource.classifier in LIFETIME_CLASSIFIERS,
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

    @callback
    def _delete_missing_tariff_issues() -> None:
        """Remove this entry's missing tariff issues when it unloads."""
        for coordinator in tariff_coordinators.values():
            ir.async_delete_issue(
                hass, DOMAIN, missing_tariff_issue_id(coordinator.resource)
            )

    entry.async_on_unload(_delete_missing_tariff_issues)

    _LOGGER.debug("Calling async_add_entities with %s entities", len(entities))
    async_add_entities(entities)
    _LOGGER.debug("async_add_entities call completed.")

    if importer.sources:
        _schedule_statistics_import(hass, entry, importer)

    return True
