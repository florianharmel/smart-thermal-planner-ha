"""Align Recorder state changes and infer thermal episodes conservatively."""

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any

from .model import Episode, celsius
from .planner import UTC

WINDOW_SECONDS = 1800
MAX_WINDOWS = 6000


@dataclass(frozen=True)
class Change:
    at: float
    state: str
    attributes: Mapping[str, Any]


def recent(series: Sequence[Change], times: list[float], at: float, max_age: int) -> Change | None:
    index = bisect_right(times, at) - 1
    if index < 0:
        return None
    value = series[index]
    return value if at - value.at <= max_age and value.state not in ("unknown", "unavailable") else None


def activity(virtual: Change | None, pac: Change | None, trust_pac: bool) -> tuple[str, float]:
    """Estimate delivered heat from reported activity and later room response."""
    if pac and pac.state in ("off", "fan_only"):
        return ("fan", 0.9) if pac.state == "fan_only" else ("off", 0.95)
    pac_action = pac.attributes.get("hvac_action") if pac else None
    if pac and (pac.state in ("cool", "dry") or pac_action in ("defrosting", "cooling", "drying")):
        return "unknown", 0
    if pac_action == "fan":
        return "fan", 0.8
    if trust_pac and pac_action in ("off", "idle", "heating"):
        return ("heat", 0.85) if pac_action == "heating" else ("off", 0.8)
    if virtual:
        action = virtual.attributes.get("hvac_action")
        if virtual.state == "off" and not (pac and pac.state == "heat"):
            return "off", 0.85
        if virtual.state == "heat" and action == "heating":
            return "heat", 0.65
        if virtual.state == "heat" and action == "idle":
            return "idle", 0.6
    if pac and pac.state == "heat" and not pac_action:
        return "possible_heat", 0.35
    return "unknown", 0.0


def classify(
    start: float,
    end: float,
    indoor: list[float],
    outdoor: list[float | None],
    signals: list[tuple[str, float]],
    setpoint: float | None,
    occupied: bool,
) -> Episode | None:
    if not outdoor or any(value is None for value in outdoor):
        return None
    outside = sum(value for value in outdoor if value is not None) / len(outdoor)
    rate = (indoor[-1] - indoor[0]) * 3600 / (end - start)
    confidence = min(weight for _, weight in signals)
    modes = {mode for mode, _ in signals}
    kind = "unknown"
    if not occupied and rate <= 4 and rate >= -3:
        if modes == {"heat"} and rate >= 0.12:
            kind = "heating"
        elif (
            modes <= {"heat", "possible_heat"}
            and setpoint is not None
            and setpoint - indoor[0] >= 1
            and 0.35 <= rate <= 2.5
        ):
            kind = "inferred_heating"
        elif modes == {"fan"}:
            kind = "fan"
        elif modes <= {"off", "fan", "idle"} and rate < -0.02 and indoor[0] - outside >= 2:
            kind = "cooling"
        elif (
            setpoint is not None
            and modes <= {"heat", "off", "idle"}
            and max(abs(temp - setpoint) for temp in indoor) <= 0.5
        ):
            kind = "holding"
    if kind == "cooling" and "idle" in modes:
        confidence *= 0.75
    return Episode(
        start,
        end,
        kind,
        indoor[0],
        outside,
        indoor[-1],
        confidence if kind != "unknown" else 0,
        setpoint,
        outdoor[0],
    )


def align(changes: dict[str, list[Change]], config: dict, start: float, end: float) -> list[Episode]:
    """Align in UTC, sampling the last real report within a bounded age."""
    starts = {key: [change.at for change in series] for key, series in changes.items()}
    max_age = int(config["max_age_minutes"] * 60)
    # A climate can keep its mode unchanged for days. Keep that state until its next transition.
    climate_age = max(max_age, 7 * 86400)
    interval = min(int(config["sample_minutes"] * 60), WINDOW_SECONDS // 2)

    def state(key: str, at: float, age: int = max_age) -> Change | None:
        for name in (key, f"historical_{key}"):
            match = recent(changes.get(name, []), starts.get(name, []), at, age)
            if match:
                return match
            index = bisect_right(starts.get(name, []), at) - 1
            if index >= 0:
                # A recorded gap on the current identity must not be masked by an old identity.
                return None
        return None

    def temperature(key: str, at: float, attribute: str | None = None) -> float | None:
        reading = state(key, at)
        if reading is None:
            return None
        value = reading.attributes.get(attribute) if attribute else reading.state
        unit = reading.attributes.get("unit_of_measurement")
        if attribute and unit not in ("°C", "°F", "K"):
            unit = config.get("temperature_unit", "°C")
        return celsius(value, unit, -5 if key == "indoor" else -60, 45 if key == "indoor" else 65)

    rows = []
    first = (int(start) + WINDOW_SECONDS - 1) // WINDOW_SECONDS * WINDOW_SECONDS
    for at in range(first, int(end) - WINDOW_SECONDS + 1, WINDOW_SECONDS):
        stop = at + WINDOW_SECONDS
        grid = [*list(range(at, stop, interval)), stop]
        inside = [temperature("indoor", when) for when in grid]
        if any(value is None for value in inside):
            continue
        temperatures = [value for value in inside if value is not None]
        if any(abs(a - b) >= 2.5 for a, b in pairwise(temperatures)):
            continue
        # Include every HVAC transition, even one falling between samples.
        times = set(grid[:-1])
        for key in ("thermostat", "pac", "historical_thermostat", "historical_pac", "occupancy"):
            stamps = starts.get(key, [])
            times.update(stamps[bisect_right(stamps, at) : bisect_right(stamps, stop - 0.001)])
        signals = []
        occupied = False
        for when in sorted(times):
            signals.append(
                activity(
                    state("thermostat", when, climate_age),
                    state("pac", when, climate_age),
                    config["trust_pac_action"],
                )
            )
            occupancy = state("occupancy", when, climate_age)
            occupied |= occupancy is not None and occupancy.state in ("on", "home")
        thermostat = state("thermostat", at, climate_age) or state("pac", at, climate_age)
        setpoint = (
            celsius(thermostat.attributes.get("temperature"), config.get("temperature_unit", "°C"))
            if thermostat
            else None
        )
        row = classify(
            at,
            stop,
            temperatures,
            [temperature("outdoor", when, config.get("outdoor_attribute")) for when in grid],
            signals,
            setpoint,
            occupied,
        )
        if row:
            rows.append(row)
    return rows


def episodes(windows: list[Episode]) -> list[Episode]:
    """Aggregate adjacent windows to avoid counting one heat-up as many sessions."""
    grouped: list[Episode] = []
    for current in windows:
        previous = grouped[-1] if grouped else None
        if (
            previous
            and previous.end == current.start
            and previous.kind == current.kind
            and previous.setpoint == current.setpoint
            and abs(previous.outdoor - current.outdoor) <= 5
        ):
            hours = previous.hours + current.hours
            grouped[-1] = replace(
                previous,
                end=current.end,
                final=current.final,
                outdoor=(previous.outdoor * previous.hours + current.outdoor * current.hours) / hours,
                confidence=min(previous.confidence, current.confidence),
            )
        else:
            grouped.append(current)
    return [
        replace(row, kind="heating")
        if row.hours >= 1 and row.kind == "inferred_heating"
        else replace(row, kind="unknown", confidence=0)
        if row.kind == "inferred_heating"
        else row
        for row in grouped
    ]


def read_recorder(hass, config: dict, start: datetime, end: datetime) -> list[Episode]:
    """Run on Recorder's worker via the supported history query API."""
    from homeassistant.components.recorder.history import get_significant_states

    keys = (
        "thermostat",
        "pac",
        "indoor",
        "outdoor",
        "occupancy",
        "historical_thermostat",
        "historical_pac",
        "historical_indoor",
        "historical_outdoor",
    )
    mapping = {key: config[key] for key in keys if config.get(key)}
    # Avoid Recorder's synthetic initial row, which can carry the query boundary timestamp.
    # Load earlier real transitions instead. Request only recent temperatures and allow a
    # longer lookback for HVAC modes, which may stay unchanged during prolonged absence.
    states = {}
    groups = [
        ({"thermostat", "pac", "occupancy", "historical_thermostat", "historical_pac"}, 7 * 1440),
        ({"indoor", "outdoor", "historical_indoor", "historical_outdoor"}, config["max_age_minutes"]),
    ]
    for labels, minutes in groups:
        ids = sorted({entity for key, entity in mapping.items() if key in labels})
        if ids:
            states.update(
                get_significant_states(
                    hass,
                    start - timedelta(minutes=minutes),
                    end,
                    ids,
                    include_start_time_state=False,
                    significant_changes_only=False,
                )
            )

    def change(state) -> Change:
        return Change(state.last_updated.astimezone(UTC).timestamp(), state.state, state.attributes)

    return align(
        {key: [change(state) for state in states.get(entity, [])] for key, entity in mapping.items()},
        config,
        start.timestamp(),
        end.timestamp(),
    )
