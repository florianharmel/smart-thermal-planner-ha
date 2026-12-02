"""Planner telemetry."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfTemperature, UnitOfTime

from .const import DECISION_REASONS, VALID_STATES
from .entities import SOURCE_CODES, PlannerEntity, metrics, overview

TEMPERATURES = {"indoor", "outdoor_mitsubishi", "outdoor_used", "outdoor_forecast", "predicted_arrival"}
TIMES = {"planned_start", "estimated_target"}
DURATIONS = {"outdoor_age", "estimated_duration", "time_to_start", "time_to_target"}
ENUMS = {
    "status": list(VALID_STATES),
    "decision": list(DECISION_REASONS),
    "outdoor_source": SOURCE_CODES,
    "model_quality": ["assumption", "limited", "supported"],
    "history_status": ["pending", "importing", "ready", "empty", "error"],
}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(PlannerSensor(entry.runtime_data, key) for key in metrics(entry.runtime_data))


class PlannerSensor(PlannerEntity, SensorEntity):
    def __init__(self, data, key):
        super().__init__(data, key)
        if key in TEMPERATURES:
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
            if key != "predicted_arrival" and key != "outdoor_forecast":
                self._attr_state_class = SensorStateClass.MEASUREMENT
        elif key in TIMES:
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        elif key in DURATIONS:
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
        elif key in ENUMS:
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = ENUMS[key]
        elif key in {"heating_rate", "cooling_rate"}:
            self._attr_native_unit_of_measurement = "°C/h"
        elif key in {"last_error", "mean_error", "weather_bias"}:
            self._attr_native_unit_of_measurement = "°C"
        elif key == "humidity":
            self._attr_device_class = SensorDeviceClass.HUMIDITY
            self._attr_native_unit_of_measurement = PERCENTAGE
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        return metrics(self.data)[self.key]

    @property
    def extra_state_attributes(self):
        return overview(self.data) if self.key == "status" else None
