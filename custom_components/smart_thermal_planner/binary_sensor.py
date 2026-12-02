"""Arrival and data quality flags."""

from homeassistant.components.binary_sensor import BinarySensorEntity

from .entities import PlannerEntity, flags


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(PlannerFlag(entry.runtime_data, key) for key in flags(entry.runtime_data))


class PlannerFlag(PlannerEntity, BinarySensorEntity):
    @property
    def is_on(self):
        return flags(self.data)[self.key]
