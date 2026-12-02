"""Live measurement freshness, source priority and optional forecast."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median

from .model import celsius


@dataclass(frozen=True)
class Reading:
    value: float
    at: datetime
    source: str


def temperature(
    state,
    now: datetime,
    age: int,
    source: str,
    units: str,
    attribute: str | None = None,
    indoor: bool = False,
) -> Reading | None:
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    stamp = state.last_reported if not attribute or state.domain == "weather" else state.last_updated
    if not 0 <= (now - stamp).total_seconds() <= age * 60:
        return None
    unit = state.attributes.get("unit_of_measurement")
    if attribute:
        unit = state.attributes.get("temperature_unit", units)
    value = celsius(
        state.attributes.get(attribute) if attribute else state.state,
        unit,
        -5 if indoor else -60,
        45 if indoor else 65,
    )
    return Reading(value, stamp, source) if value is not None else None


def choose(
    now: datetime, age: int, candidates: tuple[Reading | None, ...], last_local: Reading | None
) -> Reading | None:
    for candidate in candidates:
        if candidate is not None:
            return candidate
    if last_local and 0 <= (now - last_local.at).total_seconds() <= 2 * age * 60:
        return Reading(last_local.value, last_local.at, "cached_local")
    return None


def weather_bias(differences: list[float]) -> float | None:
    if len(differences) < 5:
        return None
    middle = median(differences)
    mad = median(abs(delta - middle) for delta in differences)
    return median(delta for delta in differences if abs(delta - middle) <= max(2, 3 * mad))


def trajectory(now: datetime, reading: Reading, forecast: list[tuple[datetime, float]], bias: float | None):
    """Anchor the trajectory to the live reading and blend towards the forecast."""
    usable = [(at, value + (bias or 0)) for at, value in forecast if at > now]
    points = [(now, reading.value), *usable]

    def outside(at: datetime) -> float:
        from bisect import bisect_right

        index = bisect_right(times, at) - 1
        if index < 0:
            return reading.value
        start, first = points[index]
        if index + 1 < len(points):
            end, second = points[index + 1]
            return first + (second - first) * (at - start) / (end - start)
        # A small offset is applied gradually after the last observation or forecast.
        return first - min(1.0, max(0.0, (at - start) / timedelta(hours=12)))

    times = [point[0] for point in points]
    return outside
