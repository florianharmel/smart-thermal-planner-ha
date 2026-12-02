"""Configuration and options for the lounge planner."""

import probatio as vol
from homeassistant import config_entries
from homeassistant.core import valid_entity_id
from homeassistant.helpers import selector

from .const import ATTR_KEYS, DEFAULTS, DOMAIN, SOURCE_KEYS, SOURCE_REQUIRED, VT_PLATFORM
from .model import number
from .thermostat import is_versatile


def schema(current: dict, options: bool) -> vol.Schema:
    result = {}
    constraints = {
        "thermostat": selector.EntityFilterSelectorConfig(domain="climate", integration=VT_PLATFORM),
        "indoor": selector.EntityFilterSelectorConfig(domain="sensor", device_class="temperature"),
        "pac": selector.EntityFilterSelectorConfig(domain="climate"),
        "fallback": selector.EntityFilterSelectorConfig(domain="sensor", device_class="temperature"),
        "weather": selector.EntityFilterSelectorConfig(domain="weather"),
        "humidity": selector.EntityFilterSelectorConfig(domain="sensor", device_class="humidity"),
        "occupancy": selector.EntityFilterSelectorConfig(domain=["binary_sensor", "person"]),
    }

    def append(key, select, required=False, default=vol.UNDEFINED):
        marker = vol.Required if required else vol.Optional
        args = {"default": default} if default is not vol.UNDEFINED else {}
        if key in current:
            args["description"] = {"suggested_value": current[key]}
        result[marker(key, **args)] = select

    for key in SOURCE_KEYS:
        constraint = constraints.get(key)
        # An empty filter list matches no entities in the Home Assistant picker.
        config = selector.EntitySelectorConfig(filter=[constraint]) if constraint else None
        append(
            key,
            selector.EntitySelector(config),
            key in SOURCE_REQUIRED,
        )
    for key in ATTR_KEYS:
        if options or key == "outdoor_attribute":
            append(key, selector.TextSelector())
    if options:
        ranges = {
            "absence": (5, 28, 0.1),
            "comfort": (5, 28, 0.1),
            "maximum": (10, 30, 0.1),
            "initial_rate": (0.1, 4, 0.05),
            "margin": (0, 360, 5),
            "lead": (1, 72, 1),
            "recalculate_minutes": (1, 30, 1),
            "sample_minutes": (5, 15, 5),
            "history_days": (1, 120, 1),
            "tolerance": (0, 1, 0.1),
            "stabilize_minutes": (5, 60, 5),
            "max_age_minutes": (15, 360, 5),
        }
        for key, (low, high, step) in ranges.items():
            append(
                key,
                selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=low,
                        max=high,
                        step=step,
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                True,
                DEFAULTS[key],
            )
        for key in ("manage_absence", "restore_on_cancel", "trust_pac_action"):
            append(key, selector.BooleanSelector(), True, DEFAULTS[key])
    return vol.Schema(result)


def validate(hass, config: dict) -> dict:
    if not is_versatile(hass, config["thermostat"]):
        return {"thermostat": "invalid_thermostat"}
    if config.get("pac") == config["thermostat"]:
        return {"pac": "identical_thermostat"}
    expected_domains = {
        "pac": {"climate"},
        "indoor": {"sensor"},
        "fallback": {"sensor"},
        "weather": {"weather"},
        "humidity": {"sensor"},
        "occupancy": {"binary_sensor", "person"},
    }
    for key, domains in expected_domains.items():
        if (entity := config.get(key)) and entity.split(".")[0] not in domains:
            return {key: "invalid_entity_id"}
    if config["outdoor"] == config["indoor"] or config.get("fallback") == config["indoor"]:
        return {"outdoor": "identical_sensor"}
    state = hass.states.get(config["outdoor"])
    attr = config.get("outdoor_attribute")
    if (
        state
        and state.state not in ("unknown", "unavailable")
        and number(state.attributes.get(attr) if attr else state.state) is None
    ):
        return {"outdoor_attribute" if attr else "outdoor": "invalid_temperature"}
    if not attr and not config["outdoor"].startswith("sensor."):
        return {"outdoor_attribute": "invalid_temperature"}
    if not 5 <= config["absence"] <= config["comfort"] <= config["maximum"] <= 30:
        return {"base": "invalid_setpoints"}
    for key in ATTR_KEYS[1:]:
        entity = config.get(key)
        expected = "climate." if key.endswith(("pac", "thermostat")) else None
        if entity and (not valid_entity_id(entity) or (expected and not entity.startswith(expected))):
            return {key: "invalid_entity_id"}
    return {}


class PlannerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None:
            errors = validate(self.hass, {**DEFAULTS, **user_input})
            if not errors:
                return self.async_create_entry(title="Smart Thermal Planner", data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=schema(user_input or {}, False), errors=errors
        )

    @staticmethod
    def async_get_options_flow(config_entry):
        return PlannerOptionsFlow()


class PlannerOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        current = {**DEFAULTS, **self.config_entry.data, **self.config_entry.options}
        errors = {}
        if user_input is not None:
            # Empty optional selectors must override initial values in entry.data.
            values = {key: None for key in (*SOURCE_KEYS, *ATTR_KEYS) if key not in SOURCE_REQUIRED}
            values.update(user_input)
            errors = validate(self.hass, {**DEFAULTS, **values})
            if not errors:
                return self.async_create_entry(title="", data=values)
        return self.async_show_form(
            step_id="init", data_schema=schema(user_input or current, True), errors=errors
        )
