"""Diagnostics intentionally omit configuration, setpoints, dates and raw data."""

from .entities import flags


async def async_get_config_entry_diagnostics(hass, entry):
    data = entry.runtime_data
    return {
        "phase": data.phase,
        "status": data.status,
        "reason": data.reason,
        "simulation": data.simulation,
        "model_quality": data.quality,
        "history_status": data.history_status,
        "window_count": len(data.windows),
        "episode_count": len(data.episodes),
        "flags": flags(data),
        "outside_source": data.outside.source if data.outside else None,
        "command_attempts": data.command.get("attempts", 0),
    }
