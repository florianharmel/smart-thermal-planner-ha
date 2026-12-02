"""Editable arrival draft."""

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.exceptions import HomeAssistantError

from .entities import PlannerEntity
from .planner import arrival_datetime


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ArrivalDraft(entry.runtime_data, "arrival_draft")])


class ArrivalDraft(PlannerEntity, DateTimeEntity):
    @property
    def native_value(self):
        return self.data.draft_at

    async def async_set_value(self, value):
        try:
            at = arrival_datetime(value, self.hass.config.time_zone)
        except (ValueError, OverflowError) as error:
            raise HomeAssistantError(str(error)) from error

        async def change():
            self.data.draft_at = at

        await self.modify(change)
