"""Versioned Home Assistant storage for the single lounge."""

from homeassistant.helpers.storage import Store

from .const import DOMAIN


class PlannerStore(Store[dict]):
    def __init__(self, hass, entry_id: str) -> None:
        super().__init__(hass, 1, f"{DOMAIN}.{entry_id}", atomic_writes=True, minor_version=1)

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict
    ) -> dict:
        if old_major_version == 1 and old_minor_version == 0:
            return {"sessions": [], "interventions": [], **old_data}
        return await super()._async_migrate_func(old_major_version, old_minor_version, old_data)
