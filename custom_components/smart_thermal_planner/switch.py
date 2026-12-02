"""Planner activation and simulation switches."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.exceptions import HomeAssistantError

from .entities import PlannerEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([PlannerSwitch(entry.runtime_data, key) for key in ("enabled", "simulation")])


class PlannerSwitch(PlannerEntity, SwitchEntity):
    @property
    def is_on(self):
        return getattr(self.data, self.key)

    async def _change(self, enabled):
        async def change():
            if self.key == "simulation":
                if not enabled and self._context and self._context.user_id:
                    user = await self.hass.auth.async_get_user(self._context.user_id)
                    if user is None or not user.is_admin:
                        raise HomeAssistantError("administrator_required_for_real_mode")
                await self.data.set_mode(enabled)
            else:
                if enabled and self.data.arrival and not self.data.simulation and not self.data.manual:
                    self.data._manual_event("explicit_resume_required")
                self.data.enabled = enabled
                await self.data._tick()
                await self.data.store.async_save(self.data._data())

        await self.modify(change)

    async def async_turn_on(self, **kwargs):
        await self._change(True)

    async def async_turn_off(self, **kwargs):
        await self._change(False)
