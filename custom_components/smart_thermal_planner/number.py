"""Editable temperature drafts in Celsius."""

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import UnitOfTemperature

from .entities import PlannerEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([DraftTemperature(entry.runtime_data, key) for key in ("target", "absence")])


class DraftTemperature(PlannerEntity, NumberEntity):
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = 5
    _attr_native_step = 0.1
    _attr_mode = NumberMode.BOX

    @property
    def native_max_value(self):
        return self.data.config["maximum"]

    @property
    def native_value(self):
        return getattr(self.data, f"draft_{self.key}")

    async def async_set_native_value(self, value):
        async def change():
            self.data.thermostat.setpoint(value, self.data.config["maximum"], require_state=False)
            setattr(self.data, f"draft_{self.key}", value)

        await self.modify(change)
