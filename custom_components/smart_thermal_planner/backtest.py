"""Walk-forward validation using only completed earlier episodes."""

from datetime import datetime
from statistics import mean

from .model import Episode, ThermalModel
from .planner import UTC


def validate(episodes: list[Episode], initial_rate: float) -> dict:
    by_end = sorted(episodes, key=lambda episode: episode.end)
    results = []
    earlier: list[Episode] = []
    next_index = 0
    for episode in sorted(episodes, key=lambda ep: ep.start):
        if episode.kind != "heating" or episode.final <= episode.indoor or episode.initial_outdoor is None:
            continue
        while next_index < len(by_end) and by_end[next_index].end <= episode.start:
            earlier.append(by_end[next_index])
            next_index += 1
        model = ThermalModel(earlier, datetime.fromtimestamp(episode.start, UTC), initial_rate)
        target = episode.setpoint
        if target is None or target <= episode.indoor:
            target = episode.indoor + 2.0
        rate = model.heat_rate(episode.indoor, episode.initial_outdoor, target)
        predicted = min(target, episode.indoor + episode.hours * rate)
        # Duration is identifiable when the recorded episode terminates near its setpoint.
        duration_error = None
        if episode.setpoint is not None and abs(episode.final - target) <= 0.25:
            duration_error = (target - episode.indoor) / rate * 60 - episode.hours * 60
        results.append((round(predicted - episode.final, 3), duration_error))
    if not results:
        return {"count": 0}
    errors = [error for error, _ in results]
    durations = [duration for _, duration in results if duration is not None]
    return {
        "count": len(results),
        "last_error": errors[-1],
        "mae": round(mean(map(abs, errors)), 3),
        "bias": round(mean(errors), 3),
        "duration_count": len(durations),
        "duration_mae_minutes": round(mean(map(abs, durations)), 1) if durations else None,
        "duration_bias_minutes": round(mean(durations), 1) if durations else None,
        "early_count": sum(value < 0 for value in durations),
        "late_count": sum(value > 0 for value in durations),
    }
