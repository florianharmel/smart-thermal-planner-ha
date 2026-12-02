from datetime import UTC, datetime, timedelta

import pytest

from custom_components.smart_thermal_planner.backtest import validate
from custom_components.smart_thermal_planner.const import DEFAULTS
from custom_components.smart_thermal_planner.history import Change, activity, align, episodes
from custom_components.smart_thermal_planner.model import Episode, ThermalModel, celsius
from custom_components.smart_thermal_planner.planner import arrival_datetime, predict
from custom_components.smart_thermal_planner.sources import Reading, choose, trajectory, weather_bias
from simulator.thermal import Room

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def test_reference_schedule_without_weather():
    model = ThermalModel([], NOW, 0.8)
    arrival = NOW + timedelta(hours=19)
    result = predict(NOW, arrival, 10, lambda _: 2, 19, 10, model, 48, 60, 0.5)
    assert result.minutes == pytest.approx(675)
    assert abs(result.start - (NOW + timedelta(hours=6, minutes=45))).total_seconds() <= 1
    assert result.arrival_temp == 19
    assert not result.late


def test_imminent_max_lead_and_already_warm():
    model = ThermalModel([], NOW, 0.8)
    soon = predict(NOW, NOW + timedelta(minutes=45), 10, lambda _: -6, 19, None, model, 48, 60, 0.5)
    assert soon.start == NOW and soon.late and soon.arrival_temp < 19
    assert soon.reached > NOW + timedelta(minutes=45)
    distant = predict(NOW, NOW + timedelta(days=2), 5, lambda _: -6, 19, None, model, 2, 60, 0.5)
    assert distant.lead_exceeded and distant.start == NOW + timedelta(hours=46)
    warm = predict(NOW, NOW + timedelta(hours=1), 19.5, lambda _: -6, 19, None, model, 48, 60, 0.5)
    assert warm.start is None and warm.minutes == 0


@pytest.mark.parametrize("clock", ["2026-03-29T02:30:00", "2026-10-25T02:30:00", "2026-10-25"])
def test_dst_rejects_unqualified_times(clock):
    with pytest.raises(ValueError):
        arrival_datetime(clock, "Europe/Paris")


def test_dst_explicit_offset():
    first = arrival_datetime("2026-10-25T02:30:00+02:00", "Europe/Paris")
    second = arrival_datetime("2026-10-25T02:30:00+01:00", "Europe/Paris")
    assert second - first == timedelta(hours=1)
    assert arrival_datetime("2026-12-04 20:00:00", "Europe/Paris").hour == 19


def test_outdoor_priority_staleness_and_robust_bias():
    local = Reading(-8, NOW - timedelta(minutes=75), "mitsubishi")
    secondary = Reading(-5, NOW, "fallback")
    assert choose(NOW, 90, (local, secondary), None) is local
    assert choose(NOW, 90, (None, secondary), local) is secondary
    assert choose(NOW, 90, (), local).source == "cached_local"
    assert choose(NOW + timedelta(hours=3), 90, (), local) is None
    assert weather_bias([2, 2, 2, 2.5, 11]) == 2
    future = trajectory(NOW, secondary, [(NOW + timedelta(hours=2), -4)], 2)
    assert future(NOW) == -5
    assert future(NOW + timedelta(hours=1)) == -3.5
    assert celsius("NaN", "°C") is None
    assert celsius(999, "°C") is None
    assert celsius(23, "°F") == -5


def test_activity_requires_more_than_heat_mode():
    mere_mode = Change(0, "heat", {"fan_mode": "auto"})
    assert activity(None, mere_mode, False)[0] == "possible_heat"
    assert activity(None, Change(0, "fan_only", {}), False)[0] == "fan"
    reported = Change(0, "heat", {"hvac_action": "heating"})
    assert activity(None, reported, False)[0] == "unknown"
    assert activity(None, reported, True)[0] == "heat"
    assert activity(reported, Change(0, "off", {}), True)[0] == "off"


def historical_input():
    start = NOW.timestamp()
    data = {"indoor": [], "outdoor": [], "historical_pac": []}
    room = Room(10)
    for index in range(13):
        at = start + 900 * index
        if index == 0:
            data["historical_pac"].append(Change(at, "heat", {"hvac_action": "heating"}))
        if index == 8:
            data["historical_pac"].append(Change(at, "off", {}))
        data["indoor"].append(Change(at, str(room.temperature), {"unit_of_measurement": "°C"}))
        data["outdoor"].append(Change(at, "-6", {"unit_of_measurement": "°C"}))
        room.advance(-6, float(index < 8), 0.25)
    return data


def test_align_historical_pac_cooling_and_short_cycling():
    inputs = historical_input()
    start = NOW.timestamp()
    config = {**DEFAULTS, "trust_pac_action": True}
    grouped = episodes(align(inputs, config, start, start + 10800))
    assert [(ep.kind, ep.hours) for ep in grouped] == [("heating", 2), ("cooling", 1)]
    assert grouped[0].rate > 0 and grouped[1].rate < 0

    inputs["historical_pac"].insert(1, Change(start + 300, "off", {}))
    inputs["historical_pac"].insert(2, Change(start + 400, "heat", {"hvac_action": "heating"}))
    assert align(inputs, config, start, start + 10800)[0].kind == "unknown"


def test_alignment_rejects_gaps_and_abnormal_jumps():
    inputs = historical_input()
    start = NOW.timestamp()
    config = {**DEFAULTS, "trust_pac_action": True, "max_age_minutes": 15}
    inputs["indoor"][1] = Change(start + 900, "40", {"unit_of_measurement": "°C"})
    inputs["outdoor"] = inputs["outdoor"][:3]
    assert not align(inputs, config, start, start + 10800)


def test_model_learning_and_walk_forward():
    rows = []
    end = NOW.timestamp()
    for i in range(14):
        stamp = end - 86400 * (15 - i)
        temp = -6.0 if i % 2 else 8.0
        rows.append(
            Episode(stamp, stamp + 3600, "heating", 10, temp, 10.45 if temp < 0 else 11.6, 1, 19, temp)
        )
        rows.append(
            Episode(
                stamp + 3600,
                stamp + 7200,
                "cooling",
                12,
                temp,
                12 - (12 - temp) * 0.045,
                1,
                initial_outdoor=temp,
            )
        )
    model = ThermalModel(rows, NOW, 0.8)
    assert model.loss(12, -6) > model.loss(12, 8) > 0
    assert model.heat_rate(10, -6, 19) < model.heat_rate(10, 8, 19)
    assert model.comparable(-6) == 7
    first = validate(rows[:2], 0.8)
    assert first["count"] == 1 and first["last_error"] == pytest.approx(-0.8)
    assert validate(rows, 0.8)["count"] == 14
    assert (
        predict(NOW, NOW + timedelta(hours=18), 13, lambda _: -6, 19, None, model, 48, 60, 0.5).start
        != predict(NOW, NOW + timedelta(hours=18), 13, lambda _: -6, 19, 13, model, 48, 60, 0.5).start
    )
