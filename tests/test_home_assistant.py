"""Integration tests against a local Core instance with a writable temporary Recorder."""

import asyncio
from datetime import timedelta
from pathlib import Path

import probatio as vol
import pytest
from homeassistant import bootstrap, loader
from homeassistant.components.recorder import get_instance
from homeassistant.config_entries import SOURCE_USER, ConfigEntries
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import async_initialize_recorder
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.smart_thermal_planner.const import DOMAIN

INDOOR = "sensor.test_switchbot"
OUTDOOR = "sensor.test_mitsubishi"
PAC = "climate.test_pac"
THERMOSTAT = "climate.test_versatile"
SOURCES = {"thermostat": THERMOSTAT, "indoor": INDOOR, "outdoor": OUTDOOR, "pac": PAC}
ATTRIBUTES = {
    "temperature": 10,
    "min_temp": 7,
    "max_temp": 30,
    "target_temp_step": 0.5,
    "hvac_modes": ["heat", "off"],
    "preset_mode": "none",
}


def temperature(hass, entity, value, timestamp=None):
    hass.states.async_set(
        entity,
        str(value),
        {"unit_of_measurement": "°C", "device_class": "temperature"},
        force_update=True,
        timestamp=timestamp,
    )


@pytest.fixture
async def house(tmp_path):
    component = Path(__file__).resolve().parents[1] / "custom_components"
    (tmp_path / "custom_components").symlink_to(component, target_is_directory=True)
    hass = HomeAssistant(str(tmp_path))
    loader.async_setup(hass)
    hass.config.skip_pip = True
    config = {"recorder": {"commit_interval": 0}}
    hass.config_entries = ConfigEntries(hass, config)
    await hass.config.async_set_time_zone("Europe/Paris")
    assert await bootstrap.async_load_base_functionality(hass)
    async_initialize_recorder(hass)
    assert await async_setup_component(hass, "recorder", config)
    await hass.async_start()
    recorder = get_instance(hass)
    assert await asyncio.wait_for(asyncio.shield(recorder.async_db_ready), timeout=15)
    er.async_get(hass).async_get_or_create(
        "climate", "versatile_thermostat", "mock-virtual", suggested_object_id="test_versatile"
    )
    er.async_get(hass).async_get_or_create(
        "sensor", "test_platform", "mitsubishi", suggested_object_id="test_mitsubishi"
    )
    hass.states.async_set(THERMOSTAT, "off", ATTRIBUTES)
    hass.states.async_set(PAC, "off", {"temperature": 10})
    temperature(hass, INDOOR, 10)
    temperature(hass, OUTDOOR, 2)
    commands = []

    async def command(call):
        commands.append((call.service, dict(call.data)))
        assert call.data["entity_id"] == THERMOSTAT
        state = hass.states.get(THERMOSTAT)
        mode = call.data.get("hvac_mode", state.state)
        attrs = {**state.attributes}
        if "temperature" in call.data:
            attrs["temperature"] = call.data["temperature"]
        hass.states.async_set(THERMOSTAT, mode, attrs, context=call.context)

    hass.services.async_register("climate", "set_temperature", command)
    hass.services.async_register("climate", "set_hvac_mode", command)
    try:
        yield hass, recorder, commands
    finally:
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_stop(force=True)


async def setup(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], SOURCES)
    assert result["type"] == "create_entry", result
    entry = result["result"]
    await hass.async_block_till_done()
    assert entry.runtime_data is not None
    await entry.runtime_data.root_task
    return entry


async def service(hass, action, data=None, response=False):
    return await hass.services.async_call(DOMAIN, action, data, blocking=True, return_response=response)


async def real(hass):
    registry = er.async_get(hass)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    entity = registry.async_get_entity_id("switch", DOMAIN, f"{entry.entry_id}_simulation")
    await hass.services.async_call("switch", "turn_off", {"entity_id": entity}, blocking=True)


async def schedule(hass, hours=24, target=19):
    at = dt_util.utcnow() + timedelta(hours=hours)
    await service(hass, "schedule_arrival", {"arrival": at.isoformat(), "temperature": target})
    return at


async def test_setup_simulated_actions_and_unload(house):
    hass, _, commands = house
    entry = await setup(hass)
    assert entry.runtime_data.simulation
    registry = er.async_get(hass)
    for domain, key in (
        ("datetime", "arrival_draft"),
        ("number", "target"),
        ("binary_sensor", "arrival_scheduled"),
        ("sensor", "status"),
        ("button", "confirm"),
        ("switch", "simulation"),
    ):
        entity = registry.async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{key}")
        assert hass.states.get(entity) is not None
    with pytest.raises((vol.Invalid, HomeAssistantError)):
        await service(hass, "reset_learning", {"confirm": False})
    await schedule(hass, hours=1)
    status = await service(hass, "get_status", response=True)
    assert status["flags"]["late_risk"]
    assert status["simulation"] and status["phase"] == "preheating"
    await service(hass, "start_now")
    await service(hass, "recalculate")
    await service(hass, "resume")
    await service(hass, "cancel_arrival")
    assert commands == []
    assert (await service(hass, "get_status", response=True))["phase"] == "idle"
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(HomeAssistantError, match="planner_not_loaded"):
        await service(hass, "recalculate")


async def test_real_virtual_only_deduplicates_and_manual_change(house):
    hass, _, commands = house
    entry = await setup(hass)
    await schedule(hass)
    await real(hass)
    assert entry.runtime_data.arrival is None
    await schedule(hass, hours=0.5)
    assert [name for name, _ in commands] == ["set_temperature", "set_hvac_mode"]
    assert entry.runtime_data.phase == "preheating"
    assert not entry.runtime_data.manual
    await service(hass, "recalculate")
    state = hass.states.get(THERMOSTAT)
    hass.states.async_set(THERMOSTAT, "heat", {**state.attributes, "hvac_action": "heating"})
    await service(hass, "recalculate")
    assert not entry.runtime_data.manual
    assert len(commands) == 2
    hass.states.async_set(
        THERMOSTAT, "heat", {**state.attributes, "temperature": 17}, context=Context(user_id="mock-user")
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.manual
    await schedule(hass, hours=0.5, target=20)
    assert len(commands) == 2
    await service(hass, "resume")
    assert len(commands) == 3
    assert commands[-1][1]["temperature"] == 20
    await service(hass, "cancel_arrival")
    assert len(commands) == 3


async def test_real_unavailable_and_stale(house):
    hass, _, commands = house
    entry = await setup(hass)
    await real(hass)
    hass.states.async_set(THERMOSTAT, "unavailable")
    await schedule(hass, hours=1)
    assert entry.runtime_data.status == "degraded"
    hass.states.async_set(THERMOSTAT, "off", ATTRIBUTES)
    past = (dt_util.utcnow() - timedelta(hours=2)).timestamp()
    temperature(hass, INDOOR, 10, past)
    await service(hass, "recalculate")
    assert entry.runtime_data.reason == "indoor_missing"
    temperature(hass, INDOOR, 10)
    hass.states.async_set(PAC, "unavailable")
    await service(hass, "recalculate")
    assert commands == [] and entry.runtime_data.reason == "thermostat_unavailable"


async def test_arrival_edit_reload_and_draft_does_not_confirm(house):
    hass, _, commands = house
    entry = await setup(hass)
    original = await schedule(hass, hours=24)
    registry = er.async_get(hass)
    target = registry.async_get_entity_id("number", DOMAIN, f"{entry.entry_id}_target")
    await hass.services.async_call("number", "set_value", {"entity_id": target, "value": 20}, blocking=True)
    assert entry.runtime_data.arrival.time == original
    assert entry.runtime_data.arrival.target == 19
    changed = await schedule(hass, hours=36, target=20)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await entry.runtime_data.root_task
    assert entry.runtime_data.simulation and entry.runtime_data.arrival.time == changed
    assert entry.runtime_data.arrival.target == 20 and commands == []


async def test_recorder_reads_existing_data_and_updates_incrementally(house):
    hass, recorder, _ = house
    start = int((dt_util.utcnow() - timedelta(hours=4)).timestamp()) // 1800 * 1800
    for i in range(9):
        stamp = start + 900 * i
        temperature(hass, INDOOR, 10 + (i * 0.3 if i <= 4 else 1.2 - (i - 4) * 0.2), stamp)
        temperature(hass, OUTDOOR, 2, stamp)
        mode = "heat" if i < 4 else "off"
        hass.states.async_set(
            THERMOSTAT,
            mode,
            {**ATTRIBUTES, "temperature": 19, "hvac_action": "heating" if i < 4 else "off"},
            force_update=True,
            timestamp=stamp,
        )
        hass.states.async_set(PAC, mode, force_update=True, timestamp=stamp)
    await hass.async_block_till_done()
    await recorder.async_block_till_done()
    entry = await setup(hass)
    await entry.runtime_data.import_task
    assert entry.runtime_data.history_status == "ready"
    assert len(entry.runtime_data.model.heating) == 1
    assert len(entry.runtime_data.model.cooling) == 1
    before = len(entry.runtime_data.windows)
    entry.runtime_data.start_import(full=False)
    await entry.runtime_data.import_task
    assert len(entry.runtime_data.windows) == before
    await service(hass, "reset_learning", {"confirm": True})
    assert not entry.runtime_data.windows


async def test_failed_command_capped_and_explicit_resume(house):
    hass, _, commands = house
    entry = await setup(hass)
    await real(hass)
    original_service = hass.services.async_services()["climate"]["set_temperature"]

    async def fail(call):
        commands.append((call.service, dict(call.data)))
        raise HomeAssistantError("test failure")

    hass.services.async_register("climate", "set_temperature", fail)
    await schedule(hass, hours=1)
    for _ in range(4):
        entry.runtime_data.command["retry_at"] = 0
        await service(hass, "recalculate")
    assert len(commands) == 3
    assert entry.runtime_data.reason == "command_retry_exhausted"
    hass.services.async_register("climate", "set_temperature", original_service.job.target)
    await service(hass, "resume")
    assert entry.runtime_data.phase == "preheating"


@pytest.mark.parametrize("use_options", [False, True])
async def test_mitsubishi_source_selector_accepts_the_outdoor_sensor(house, use_options):
    hass, _, commands = house
    if use_options:
        entry = await setup(hass)
        manager = hass.config_entries.options
        form = await manager.async_init(entry.entry_id)
    else:
        manager = hass.config_entries.flow
        form = await manager.async_init(DOMAIN, context={"source": SOURCE_USER})

    fields = {
        field["name"]: field
        for field in vol.to_field_list(form["data_schema"], custom_serializer=cv.custom_serializer)
    }
    assert "filter" not in fields["outdoor"]["selector"]["entity"]
    assert fields["fallback"]["selector"]["entity"]["filter"] == [
        {"domain": ["sensor"], "device_class": ["temperature"]}
    ]

    completed = await manager.async_configure(form["flow_id"], SOURCES)
    assert completed["type"] == "create_entry", completed
    await hass.async_block_till_done()
    await service(hass, "recalculate")
    status = await service(hass, "get_status", response=True)
    assert status["outdoor_source"] == "mitsubishi"
    assert status["outdoor_mitsubishi"] == 2
    assert commands == []


async def test_options_rename_and_history_alias(house):
    hass, _, _ = house
    entry = await setup(hass)
    options = await hass.config_entries.options.async_init(entry.entry_id)
    assert options["type"] == "form"
    submitted = {**SOURCES, "fallback": "sensor.outside_backup", "history_days": 14}
    result = await hass.config_entries.options.async_configure(options["flow_id"], submitted)
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    assert entry.runtime_data.config["history_days"] == 14
    registry = er.async_get(hass)
    update = registry.async_update_entity(OUTDOOR, new_entity_id="sensor.renamed_outdoor")
    await hass.async_block_till_done()
    assert entry.runtime_data.config["outdoor"] == update.entity_id
    assert entry.runtime_data.config["historical_outdoor"] == OUTDOOR
    temperature(hass, update.entity_id, -2)
    await service(hass, "recalculate")
    assert entry.runtime_data.local.value == -2


async def test_unconfirmed_service_echo_does_not_enable_heat(house, monkeypatch):
    from custom_components.smart_thermal_planner import thermostat

    hass, _, commands = house
    entry = await setup(hass)
    await real(hass)
    monkeypatch.setattr(thermostat, "COMMAND_TIMEOUT", 0.02)

    async def no_state_update(call):
        commands.append((call.service, dict(call.data)))

    hass.services.async_register("climate", "set_temperature", no_state_update)
    await schedule(hass, hours=1)
    assert entry.runtime_data.status == "error"
    assert hass.states.get(THERMOSTAT).state == "off"
    assert [name for name, _ in commands] == ["set_temperature"]


async def test_stabilization_keeps_comfort_after_arrival(house, monkeypatch):
    hass, _, commands = house
    entry = await setup(hass)
    now = dt_util.utcnow()
    at = await schedule(hass, hours=0.5)
    assert entry.runtime_data.phase == "preheating"
    first = now + timedelta(minutes=5)
    monkeypatch.setattr(dt_util, "utcnow", lambda: first)
    temperature(hass, INDOOR, 18.8, first.timestamp())
    await service(hass, "recalculate")
    assert entry.runtime_data.phase == "preheating"
    later = at + timedelta(minutes=1)
    monkeypatch.setattr(dt_util, "utcnow", lambda: later)
    await service(hass, "recalculate")
    assert entry.runtime_data.phase == "preheating"
    temperature(hass, INDOOR, 19, later.timestamp())
    await service(hass, "recalculate")
    assert entry.runtime_data.phase == "comfort"
    assert entry.runtime_data.sessions[-1]["arrival_temperature"] == 19
    assert commands == []


async def test_confirmed_arrival_with_attribute_and_weather_fallback(house):
    hass, _, commands = house
    entry = await setup(hass)
    config = {
        **SOURCES,
        "outdoor": PAC,
        "outdoor_attribute": "outdoor_temp",
        "fallback": "sensor.local_backup",
        "weather": "weather.test_service",
    }
    hass.config_entries.async_update_entry(entry, options=config)
    await hass.async_block_till_done()
    hass.states.async_set(PAC, "off", {"temperature": 10, "outdoor_temp": -3})
    temperature(hass, "sensor.local_backup", 2)
    hass.states.async_set("weather.test_service", "cloudy", {"temperature": 5, "temperature_unit": "°C"})
    await schedule(hass)
    assert entry.runtime_data.outside.source == "mitsubishi"
    assert entry.runtime_data.outside.value == -3
    hass.states.async_set(PAC, "unavailable")
    await service(hass, "recalculate")
    assert entry.runtime_data.outside.source == "fallback"
    temperature(hass, "sensor.local_backup", "unavailable")
    await service(hass, "recalculate")
    assert entry.runtime_data.outside.source == "weather"
    assert entry.runtime_data.outside.value == 5
    assert commands == []
