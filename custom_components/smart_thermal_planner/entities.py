"""Read-only status and common push entity plumbing."""

from collections.abc import Callable
from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.util import dt as dt_util

from .const import DOMAIN, NAME
from .coordinator import RUNNING, Coordinator
from .model import number

SOURCE_CODES = ["mitsubishi", "fallback", "weather", "cached_local"]


def _remaining(at, now):
    return round(max(0, (at - now).total_seconds() / 60), 1) if at else None


def _round(value):
    return round(value, 2) if value is not None else None


def metrics(data: Coordinator) -> dict[str, Any]:
    now = dt_util.utcnow()
    prediction, model = data.prediction, data.model
    future = next(((at, value) for at, value in data.forecast if at > now), None)
    humidity_state = data._source("humidity")
    humidity = number(humidity_state.state) if humidity_state else None
    return {
        "status": data.status,
        "decision": data.reason,
        "indoor": data.inside.value if data.inside else None,
        "outdoor_mitsubishi": data.local.value if data.local else None,
        "outdoor_used": data.outside.value if data.outside else None,
        "outdoor_source": data.outside.source if data.outside else None,
        "outdoor_age": round((now - data.outside.at).total_seconds() / 60, 1) if data.outside else None,
        "outdoor_forecast": _round(future[1] + (data.bias or 0)) if future else None,
        "weather_bias": _round(data.bias),
        "planned_start": prediction.start if prediction else None,
        "estimated_target": prediction.reached if prediction else None,
        "estimated_duration": _round(prediction.minutes) if prediction else None,
        "time_to_start": _remaining(prediction.start, now) if prediction else None,
        "time_to_target": _remaining(prediction.reached, now) if prediction else None,
        "predicted_arrival": _round(prediction.arrival_temp) if prediction else None,
        "heating_rate": _round(data.heat_rate),
        "cooling_rate": _round(data.cool_rate) if model and len(model.cooling) >= 3 else None,
        "model_quality": data.quality,
        "heating_sessions": len(model.heating) if model else 0,
        "cooling_sessions": len(model.cooling) if model else 0,
        "last_error": data.backtest.get("last_error"),
        "mean_error": data.backtest.get("mae"),
        "history_status": data.history_status,
        "humidity": humidity if humidity is not None and 0 <= humidity <= 100 else None,
    }


def flags(data: Coordinator) -> dict[str, bool]:
    return {
        "arrival_scheduled": data.arrival is not None,
        "preheat_required": bool(data.prediction and data.prediction.start and data.phase != "comfort"),
        "preheat_active": data.phase in (RUNNING - {"comfort"}) and data.enabled and not data.manual,
        "target_reached": data.phase in {"target_reached", "comfort"} and data.stable_since is not None,
        "data_valid": data.inside is not None and data.outside is not None,
        "late_risk": bool(
            data.expired or (data.prediction and (data.prediction.late or data.prediction.lead_exceeded))
        ),
        "trained": bool(data.model and len(data.model.heating) >= 3 and len(data.model.cooling) >= 3),
    }


def overview(data: Coordinator) -> dict:
    return {
        "phase": data.phase,
        "simulation": data.simulation,
        "enabled": data.enabled,
        "arrival": data.arrival.at if data.arrival else None,
        "target": data.arrival.target if data.arrival else None,
        "absence": data.arrival.absence if data.arrival else None,
        "outside_measured_at": data.outside.at.isoformat() if data.outside else None,
        "lead_exceeded": bool(data.prediction and data.prediction.lead_exceeded),
        "margin_minutes": data.applied_margin,
        "comparable_heating_episodes": data.comparable_count,
        "history_status": data.history_status,
    }


def snapshot(data: Coordinator) -> dict:
    return {
        **overview(data),
        **{
            key: value.isoformat() if hasattr(value, "isoformat") else value
            for key, value in metrics(data).items()
        },
        "flags": flags(data),
        "forecast_curve": data.prediction.curve if data.prediction else [],
        "actual_curve": data.session["inside"] if data.session else [],
        "sessions": data.sessions,
        "backtest": data.backtest,
        "recent_episodes": [
            {
                "start": row.start,
                "end": row.end,
                "kind": row.kind,
                "rate": round(row.rate, 3),
                "outdoor": round(row.outdoor, 2),
                "confidence_weight": row.confidence,
            }
            for row in data.episodes[-40:]
        ],
    }


class PlannerEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, data: Coordinator, key: str) -> None:
        self.data = data
        self.key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{data.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, data.entry.entry_id)},
            entry_type=DeviceEntryType.SERVICE,
            name=NAME,
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.data.listeners.add(self.async_write_ha_state)
        self.async_on_remove(lambda: self.data.listeners.discard(self.async_write_ha_state))

    async def modify(self, action: Callable) -> None:
        async with self.data.lock:
            await action()
            self.data.publish()
