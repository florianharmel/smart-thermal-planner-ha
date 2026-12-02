"""Native action buttons."""

from homeassistant.components.button import ButtonEntity
from homeassistant.exceptions import HomeAssistantError

from .entities import PlannerEntity

ACTIONS = ("confirm", "cancel", "recalculate", "start_now", "resume", "import_history")


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(PlannerButton(entry.runtime_data, key) for key in ACTIONS)


class PlannerButton(PlannerEntity, ButtonEntity):
    async def async_press(self):
        async def action():
            if self.key == "confirm":
                if self.data.draft_at is None:
                    raise HomeAssistantError("arrival_required")
                await self.data.schedule(
                    self.data.draft_at, self.data.draft_target, self.data.draft_absence
                )
            elif self.key == "cancel":
                await self.data.cancel()
            elif self.key == "import_history":
                self.data.start_import()
            else:
                await self.data.operate(self.key)

        await self.modify(action)
