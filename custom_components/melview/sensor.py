"""Sensor entities for MelView units."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import MelViewCoordinator
from .entity import MelViewBaseEntity
from .melview import MelViewZone

PARALLEL_UPDATES = 0

# Readings some zone controllers report for each zone; key is the MelViewZone
# attribute holding it
ZONE_SENSORS = (
    SensorEntityDescription(
        key="temperature",
        name="Temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="humidity",
        name="Humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up MelView temperature sensors from a config entry."""
    coordinators = entry.runtime_data.coordinators

    entities = [MelViewCurrentTempSensor(coordinator) for coordinator in coordinators]
    for coordinator in coordinators:
        if coordinator.device.get_unit_type() == "ERV":
            entities.extend(
                [
                    MelViewOutdoorTempSensor(coordinator),
                    MelViewSupplyTempSensor(coordinator),
                    MelViewExhaustTempSensor(coordinator),
                    MelViewCoreEfficiencySensor(coordinator),
                ]
            )
        entities.extend(
            MelViewZoneSensor(coordinator, zone, description)
            for zone in coordinator.get_zones()
            for description in ZONE_SENSORS
            if getattr(zone, description.key) is not None
        )
    async_add_entities(entities)


class MelViewZoneSensor(MelViewBaseEntity, SensorEntity):
    """Sensor for a reading the zone controller reports for one zone."""

    def __init__(
        self,
        coordinator: MelViewCoordinator,
        zone: MelViewZone,
        description: SensorEntityDescription,
    ):
        """Initialize the sensor for one zone."""
        super().__init__(coordinator, coordinator.device)
        self.entity_description = description
        self._id = zone.id
        self._attr_unique_id = f"{coordinator.get_id()}-{zone.id}_{description.key}"
        self._attr_name = f"Zone {zone.name} {description.name}"

    @property
    def available(self) -> bool:
        """Return False once the unit stops reporting this zone."""
        return super().available and self.coordinator.get_zone(self._id) is not None

    @property
    def native_value(self) -> float | None:
        """Return the zone's reading."""
        key = self.entity_description.key
        zone = self.coordinator.get_zone(self._id)
        return self._float(f"zone {self._id} {key}", getattr(zone, key))


class MelViewCurrentTempSensor(MelViewBaseEntity, SensorEntity):
    """Sensor representing the current room temperature for a MelView device."""

    _attr_name = "Current Temperature"

    def __init__(self, coordinator):
        """Initialize sensor, tied to a DataUpdateCoordinator."""
        super().__init__(coordinator, coordinator.device)
        api = coordinator.device
        self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_class = SensorDeviceClass.TEMPERATURE
        self._attr_unique_id = f"{api.get_id()}_current_temp"

    @property
    def native_value(self):
        """Return the current room temperature from cached data."""
        return self._data_float("roomtemp")


class MelViewOutdoorTempSensor(MelViewBaseEntity, SensorEntity):
    """Sensor representing the outdoor (fresh air) temperature."""

    _attr_name = "Fresh Air"

    def __init__(self, coordinator):
        """Initialize the sensor."""
        super().__init__(coordinator, coordinator.device)
        api = coordinator.device
        self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_class = SensorDeviceClass.TEMPERATURE
        self._attr_unique_id = f"{api.get_id()}_outdoor_temp"

    @property
    def native_value(self):
        """Return the fresh air temperature."""
        return self._data_float("outdoortemp")


class MelViewSupplyTempSensor(MelViewBaseEntity, SensorEntity):
    """Sensor for the pre-warmed supply air temperature."""

    _attr_name = "Pre-warmed"

    def __init__(self, coordinator):
        """Initialize the sensor."""
        super().__init__(coordinator, coordinator.device)
        api = coordinator.device
        self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_class = SensorDeviceClass.TEMPERATURE
        self._attr_unique_id = f"{api.get_id()}_supply_temp"

    @property
    def native_value(self):
        """Return the supply air temperature, estimated from the core efficiency."""
        room = self._data_float("roomtemp")
        outdoor = self._data_float("outdoortemp")
        efficiency = self._data_float("coreefficiency")
        if room is None or outdoor is None or efficiency is None:
            return None
        return round(outdoor + efficiency * (room - outdoor), 1)


class MelViewExhaustTempSensor(MelViewBaseEntity, SensorEntity):
    """Sensor for the stale air temperature leaving the unit."""

    _attr_name = "Stale Air"

    def __init__(self, coordinator):
        """Initialize the sensor."""
        super().__init__(coordinator, coordinator.device)
        api = coordinator.device
        self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_class = SensorDeviceClass.TEMPERATURE
        self._attr_unique_id = f"{api.get_id()}_exhaust_temp"

    @property
    def native_value(self):
        """Return the stale air temperature."""
        return self._data_float("exhausttemp")


class MelViewCoreEfficiencySensor(MelViewBaseEntity, SensorEntity):
    """Sensor for the core heat recovery efficiency percentage."""

    _attr_name = "Core Efficiency"

    def __init__(self, coordinator):
        """Initialize the sensor."""
        super().__init__(coordinator, coordinator.device)
        api = coordinator.device
        self._attr_native_unit_of_measurement = PERCENTAGE
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_unique_id = f"{api.get_id()}_core_efficiency"

    @property
    def native_value(self):
        """Return the core efficiency as a percentage."""
        efficiency = self._data_float("coreefficiency")
        if efficiency is None:
            return None
        return round(efficiency * 100, 1)
