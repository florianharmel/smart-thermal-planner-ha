"""Verified climate requests to the configured Versatile Thermostat."""

import asyncio
from collections.abc import Callable
from typing import NamedTuple

from homeassistant.core import Context, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event

from .const import VT_PLATFORM
from .model import celsius, number

COMMAND_TIMEOUT = 12


class Settings(NamedTuple):
    mode: str
    target: float | None
    preset: str | None


def is_versatile(hass: HomeAssistant, entity_id: str) -> bool:
    row = er.async_get(hass).async_get(entity_id)
    return entity_id.startswith("climate.") and row is not None and row.platform == VT_PLATFORM


def settings(state: State | None) -> Settings | None:
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    return Settings(
        state.state, number(state.attributes.get("temperature")), state.attributes.get("preset_mode")
    )


class Thermostat:
    def __init__(self, hass: HomeAssistant, entity_id: str) -> None:
        self.hass = hass
        self.entity_id = entity_id
        self.context: Context | None = None
        self.expected: tuple[str, str | float] | None = None

    @property
    def state(self) -> State | None:
        return self.hass.states.get(self.entity_id)

    def setpoint(self, value: float, maximum: float, require_state: bool = True) -> float:
        if not is_versatile(self.hass, self.entity_id):
            raise HomeAssistantError("invalid_versatile_thermostat")
        if not 5 <= value <= maximum:
            raise HomeAssistantError("temperature_outside_planner_range")
        state = self.state
        if settings(state) is None:
            if require_state:
                raise HomeAssistantError("thermostat_unavailable")
            return value
        assert state is not None
        attributes = state.attributes
        unit = self.hass.config.units.temperature_unit
        native = value * 1.8 + 32 if unit == "°F" else value
        low = number(attributes.get("min_temp"))
        high = number(attributes.get("max_temp"))
        step = number(attributes.get("target_temp_step"))
        if low is None or high is None or not low - 1e-6 <= native <= high + 1e-6:
            raise HomeAssistantError("temperature_outside_thermostat_range")
        if step and abs((native - low) / step - round((native - low) / step)) > 1e-6:
            raise HomeAssistantError("temperature_not_on_thermostat_step")
        if "heat" not in attributes.get("hvac_modes", []):
            raise HomeAssistantError("thermostat_does_not_support_heat")
        return round(native, 5)

    def target_celsius(self) -> float | None:
        current = settings(self.state)
        if current and current.mode == "heat":
            return celsius(current.target, self.hass.config.units.temperature_unit)
        return None

    def owns_change(self, old: Settings | None, new: Settings, context: Context) -> bool:
        if self.context is None:
            return False
        if self.context.id in (context.id, context.parent_id):
            return True
        if context.user_id is not None or old is None:
            return False
        # Some integrations report the effect of a service with a fresh context.
        if self.expected == ("mode", new.mode):
            return old.target == new.target and old.preset == new.preset
        if self.expected == ("target", new.target):
            return old.mode == new.mode and old.preset == new.preset
        return False

    async def apply(
        self, target: float, maximum: float, *, simulation: bool, allowed: Callable[[], bool]
    ) -> tuple[str, ...]:
        if simulation:
            return ()
        native = self.setpoint(target, maximum)
        context = self.context = Context()
        commands = []
        try:
            # Write a supported target before enabling heat to avoid starting at a stale target.
            for field, value, service, key in (
                ("target", native, "set_temperature", "temperature"),
                ("mode", "heat", "set_hvac_mode", "hvac_mode"),
            ):
                if not allowed() or not is_versatile(self.hass, self.entity_id):
                    raise HomeAssistantError("control_suspended")
                current = settings(self.state)
                if current is None:
                    raise HomeAssistantError("thermostat_unavailable")
                if getattr(current, field) == value:
                    continue
                await self._send(field, value, service, key, context)
                commands.append(service)
            actual = settings(self.state)
            if actual is None or actual.mode != "heat" or actual.target != native:
                raise HomeAssistantError("thermostat_did_not_confirm_target")
        finally:
            self.expected = None
            self.context = None
        return tuple(commands)

    async def _send(self, field: str, value: str | float, service: str, key: str, context: Context) -> None:
        self.expected = (field, value)
        received = asyncio.Event()

        @callback
        def confirm(event) -> None:
            new = settings(event.data["new_state"])
            if new is not None and getattr(new, field) == value:
                received.set()

        unsubscribe = async_track_state_change_event(self.hass, [self.entity_id], confirm)
        try:
            async with asyncio.timeout(COMMAND_TIMEOUT):
                await self.hass.services.async_call(
                    "climate",
                    service,
                    {"entity_id": self.entity_id, key: value},
                    blocking=True,
                    context=context,
                )
                actual = settings(self.state)
                if actual is None or getattr(actual, field) != value:
                    await received.wait()
        except TimeoutError as error:
            raise HomeAssistantError("thermostat_command_not_confirmed") from error
        finally:
            unsubscribe()
