"""Home Assistant lifecycle and public actions."""

from datetime import datetime

import probatio as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, PLATFORMS, SOURCE_KEYS
from .coordinator import Coordinator
from .model import number as finite_number
from .planner import arrival_datetime
from .storage import PlannerStore

type PlannerEntry = ConfigEntry[Coordinator]


def _temperature(value):
    parsed = finite_number(value)
    if parsed is None or not 5 <= parsed <= 30:
        raise vol.Invalid("A finite temperature from 5 to 30 °C is required")
    return parsed


def _arrival(value):
    if not isinstance(value, (str, datetime)):
        raise vol.Invalid("An ISO 8601 date and time is required")
    return value


SCHEMAS = {
    "schedule_arrival": vol.Schema(
        {
            vol.Required("arrival"): _arrival,
            vol.Required("temperature"): _temperature,
            vol.Optional("absence_temperature"): _temperature,
        }
    ),
    "cancel_arrival": vol.Schema({}),
    "start_now": vol.Schema({}),
    "recalculate": vol.Schema({}),
    "resume": vol.Schema({}),
    "import_history": vol.Schema({}),
    "reset_learning": vol.Schema({vol.Required("confirm"): vol.Equal(True)}),
    "get_status": vol.Schema({}),
}


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Expose services even if the configuration is temporarily unloaded."""

    async def dispatch(call: ServiceCall):
        entries = [
            entry
            for entry in hass.config_entries.async_loaded_entries(DOMAIN)
            if hasattr(entry, "runtime_data")
        ]
        if not entries:
            raise HomeAssistantError("planner_not_loaded")
        coordinator = entries[0].runtime_data
        if call.context.user_id:
            user = await hass.auth.async_get_user(call.context.user_id)
            operation = "read" if call.service == "get_status" else "control"
            if user is None or not user.permissions.check_entity(
                coordinator.thermostat.entity_id, operation
            ):
                raise Unauthorized(context=call.context, entity_id=coordinator.thermostat.entity_id)
            if call.service == "reset_learning" and not user.is_admin:
                raise Unauthorized(context=call.context)
        async with coordinator.lock:
            if coordinator.closing:
                raise HomeAssistantError("planner_not_loaded")
            if call.service == "get_status":
                from .entities import snapshot

                return snapshot(coordinator)
            if call.service == "schedule_arrival":
                try:
                    at = arrival_datetime(call.data["arrival"], hass.config.time_zone)
                except (ValueError, OverflowError) as error:
                    raise HomeAssistantError(str(error)) from error
                await coordinator.schedule(
                    at,
                    call.data["temperature"],
                    call.data.get("absence_temperature", coordinator.draft_absence),
                )
            elif call.service == "cancel_arrival":
                await coordinator.cancel()
            elif call.service == "import_history":
                coordinator.start_import()
            elif call.service == "reset_learning":
                if call.data["confirm"] is not True:
                    raise HomeAssistantError("confirmation_required")
                await coordinator.reset()
            else:
                await coordinator.operate(call.service)
            coordinator.publish()
        return None

    for service, schema in SCHEMAS.items():
        hass.services.async_register(
            DOMAIN,
            service,
            dispatch,
            schema=schema,
            supports_response=SupportsResponse.ONLY if service == "get_status" else SupportsResponse.NONE,
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: PlannerEntry) -> bool:
    coordinator = entry.runtime_data = Coordinator(hass, entry)
    await coordinator.load()
    await hass.config_entries.async_forward_entry_setups(entry, [Platform(p) for p in PLATFORMS])
    entry.async_on_unload(entry.add_update_listener(_reload))

    @callback
    def registry_updated(event) -> None:
        old = event.data.get("old_entity_id")
        if not old or event.data.get("action") != "update":
            return
        effective = {**entry.data, **entry.options}
        data, options = dict(entry.data), dict(entry.options)
        changed = False
        for key in SOURCE_KEYS:
            if effective.get(key) != old:
                continue
            target = options if key in options else data
            target[key] = event.data["entity_id"]
            if key in ("thermostat", "pac", "indoor", "outdoor"):
                options.setdefault(f"historical_{key}", old)
                if options[f"historical_{key}"] is None:
                    options[f"historical_{key}"] = old
            changed = True
        if changed:
            # Stop the old coordinator before it can address the renamed entity.
            if coordinator.arrival and not coordinator.simulation:
                coordinator._manual_event("configuration_changed")
            hass.config_entries.async_update_entry(entry, data=data, options=options)

    entry.async_on_unload(hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, registry_updated))
    await coordinator.start()
    return True


async def _reload(hass: HomeAssistant, entry: PlannerEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: PlannerEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, [Platform(p) for p in PLATFORMS])
    if unloaded:
        await entry.runtime_data.stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: PlannerEntry) -> None:
    await PlannerStore(hass, entry.entry_id).async_remove()


async def async_migrate_entry(hass: HomeAssistant, entry: PlannerEntry) -> bool:
    return entry.version == 1
