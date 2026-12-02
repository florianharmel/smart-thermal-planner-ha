"""Forward simulation and latest feasible preheat start."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from .model import ThermalModel

UTC = UTC
STEP = timedelta(minutes=15)


def arrival_datetime(value: str | datetime, zone: str) -> datetime:
    if isinstance(value, str):
        if "T" not in value and " " not in value:
            raise ValueError("arrival_requires_time")
        value = datetime.fromisoformat(value)
    if value.tzinfo is not None:
        return value.astimezone(UTC)
    local_zone = ZoneInfo(zone)
    instants = {value.replace(tzinfo=local_zone, fold=fold).astimezone(UTC) for fold in (0, 1)}
    valid = [
        instant for instant in instants if instant.astimezone(local_zone).replace(tzinfo=None) == value
    ]
    if len(valid) != 1:
        raise ValueError("ambiguous_or_missing_local_time")
    return valid[0]


@dataclass(frozen=True)
class Prediction:
    start: datetime | None
    reached: datetime | None
    arrival_temp: float
    minutes: float | None
    margin: float
    late: bool
    lead_exceeded: bool
    curve: list[tuple[str, float]]


def predict(
    now: datetime,
    arrival: datetime,
    inside: float,
    outside: Callable[[datetime], float],
    target: float,
    floor: float | None,
    model: ThermalModel,
    max_hours: int,
    margin_minutes: float,
    tolerance: float,
    active: bool = False,
) -> Prediction:
    """Use bounded integration with a finer search for the start time."""
    arrival = max(now, arrival)
    deadline = max(now, arrival - timedelta(minutes=margin_minutes))
    earliest = max(now, arrival - timedelta(hours=max_hours))

    # Evaluate the unheated trajectory once. Long inter-arrival gaps use hourly steps.
    passive_times, passive_values = [now], [inside]
    while passive_times[-1] < arrival:
        at, temp = passive_times[-1], passive_values[-1]
        end = min(arrival, at + (timedelta(hours=1) if at < earliest else STEP))
        passive_values.append(_advance(at, end, temp, outside, model, target, floor, False))
        passive_times.append(end)

    def passive(at: datetime) -> float:
        from bisect import bisect_right

        index = bisect_right(passive_times, at) - 1
        return _advance(
            passive_times[index], at, passive_values[index], outside, model, target, floor, False
        )

    def heat(start: datetime, end: datetime, trace: bool = False):
        at, temp = start, passive(start)
        reached = at if temp >= target - 1e-8 else None
        points = [(at.isoformat(), round(temp, 2))]
        while at < end:
            next_at = min(end, at + STEP)
            actual = _advance(at, next_at, temp, outside, model, target, None, True)
            if reached is None and actual >= target - 1e-8:
                rate = model.heat_rate(temp, outside(at + (next_at - at) / 2), target)
                reached = min(next_at, at + timedelta(hours=(target - temp) / rate))
            at, temp = next_at, actual
            if trace:
                points.append((at.isoformat(), round(temp, 2)))
            if reached is not None and not trace:
                return reached, temp, points
        return reached, temp, points

    if not active and passive(arrival) >= target - 1e-8:
        return Prediction(
            None,
            None,
            passive(arrival),
            0,
            0,
            False,
            False,
            _compact(list(zip(passive_times, passive_values, strict=True))),
        )

    exceeds_limit = (
        not active and earliest > now and (earliest >= deadline or heat(earliest, deadline)[0] is None)
    )
    due = active or earliest >= deadline or heat(earliest, deadline)[0] is None
    start = now if active else earliest
    if not due:
        # Keep the feasible side, with a resolution of one second.
        low, high = earliest, deadline
        while high - low > timedelta(seconds=1):
            middle = low + (high - low) / 2
            if heat(middle, deadline)[0] is None:
                high = middle
            else:
                low = middle
        start = low

    reached, arrival_temp, points = heat(start, arrival, trace=True)
    if reached is None:
        reached = heat(
            start, min(arrival + timedelta(hours=max_hours), start + timedelta(hours=2 * max_hours))
        )[0]
    prefix = _compact(
        [(at, temp) for at, temp in zip(passive_times, passive_values, strict=True) if at < start]
    )
    minutes = (reached - start).total_seconds() / 60 if reached else None
    # Also flag a missed safety margin when the nominal estimate still meets the target.
    late = arrival_temp < target - tolerance or (due and not active and earliest == now)
    return Prediction(
        start,
        reached,
        arrival_temp,
        minutes,
        margin_minutes,
        late,
        exceeds_limit,
        prefix + points[:: max(1, len(points) // 144)] + ([points[-1]] if len(points) > 144 else []),
    )


def _compact(series: list[tuple[datetime, float]]) -> list[tuple[str, float]]:
    if not series:
        return []
    sampled = series[:: max(1, len(series) // 96)]
    if sampled[-1] != series[-1]:
        sampled.append(series[-1])
    return [(at.isoformat(), round(temp, 2)) for at, temp in sampled]


def _advance(
    at: datetime,
    end: datetime,
    temp: float,
    outside: Callable[[datetime], float],
    model: ThermalModel,
    target: float,
    floor: float | None,
    heating: bool,
) -> float:
    hours = (end - at).total_seconds() / 3600
    external = outside(at + (end - at) / 2)
    if heating:
        rate = model.heat_rate(temp, external, target)
        return temp if temp >= target else min(target, temp + hours * rate)
    loss = model.loss(temp, external)
    if loss > 0:
        temp -= min(hours * loss, temp - external)
    return max(temp, floor) if floor is not None else temp
