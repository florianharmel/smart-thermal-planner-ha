"""Explainable thermal estimates from independent historical episodes."""

from dataclasses import dataclass
from datetime import datetime
from math import exp, isfinite


def number(value: object) -> float | None:
    try:
        result = float(value)  # type: ignore[arg-type]
    except ValueError, TypeError, OverflowError:
        return None
    return result if isfinite(result) and not isinstance(value, bool) else None


def celsius(value: object, unit: str | None, low: float = -60, high: float = 65) -> float | None:
    result = number(value)
    if result is None:
        return None
    if unit == "°F":
        result = (result - 32) / 1.8
    elif unit == "K":
        result -= 273.15
    elif unit not in (None, "°C"):
        return None
    return result if low <= result <= high else None


@dataclass(frozen=True)
class Episode:
    start: float
    end: float
    kind: str
    indoor: float
    outdoor: float
    final: float
    confidence: float
    setpoint: float | None = None
    initial_outdoor: float | None = None

    @property
    def hours(self) -> float:
        return (self.end - self.start) / 3600

    @property
    def rate(self) -> float:
        return (self.final - self.indoor) / self.hours

    @property
    def delta(self) -> float:
        return (self.indoor + self.final) / 2 - self.outdoor


def weighted_median(values: list[tuple[float, float]]) -> float:
    threshold = sum(weight for _, weight in values) / 2
    for value, weight in sorted(values):
        threshold -= weight
        if threshold <= 0:
            return value
    return values[-1][0]


class ThermalModel:
    """Robust local estimates with shrinkage for sparse conditions."""

    def __init__(self, episodes: list[Episode], now: datetime, initial_rate: float) -> None:
        self.initial_rate = initial_rate
        self.heating: list[tuple[Episode, float]] = []
        self.cooling: list[tuple[Episode, float]] = []
        for episode in episodes:
            if episode.end > now.timestamp():
                continue
            age_days = (now.timestamp() - episode.end) / 86400
            weight = episode.confidence * (0.25 + 0.75 * exp(-age_days / 60))
            if episode.kind == "heating" and 0.12 <= episode.rate <= 4:
                self.heating.append((episode, weight))
            if episode.kind == "cooling" and episode.delta >= 2 and -3 <= episode.rate < -0.02:
                self.cooling.append((episode, weight))

    def comparable(self, outside: float) -> int:
        return sum(abs(ep.outdoor - outside) <= 5 for ep, _ in self.heating)

    def heat_rate(self, inside: float, outside: float, target: float) -> float:
        if len(self.heating) < 3:
            return self.initial_rate
        values = []
        for ep, weight in self.heating:
            distance = abs(ep.outdoor - outside) / 5 + abs(ep.delta - (inside - outside)) / 9
            if ep.setpoint is not None:
                distance += abs((ep.setpoint - ep.indoor) - (target - inside)) / 10
            values.append((ep.rate, weight / (1 + distance) ** 2))
        share = min(1.0, sum(weight for _, weight in values) / 2.5)
        return share * weighted_median(values) + (1 - share) * self.initial_rate

    def loss(self, inside: float, outside: float) -> float:
        if len(self.cooling) < 3:
            return 0
        coefficients = [
            (-ep.rate / ep.delta, weight / (1 + abs(ep.outdoor - outside) / 5))
            for ep, weight in self.cooling
        ]
        return min(0.25, weighted_median(coefficients)) * (inside - outside)

    def quality(self, outside: float, source: str) -> str:
        if len(self.heating) < 3:
            return "assumption"
        stronger = sum(abs(ep.outdoor - outside) <= 5 and ep.confidence >= 0.6 for ep, _ in self.heating)
        if stronger >= 5 and len(self.cooling) >= 3 and source == "mitsubishi":
            return "supported"
        return "limited"
