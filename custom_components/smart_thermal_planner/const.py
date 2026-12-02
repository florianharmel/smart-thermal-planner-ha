"""Shared config and defaults."""

DOMAIN = "smart_thermal_planner"
NAME = "Smart Thermal Planner — Salon"
PLATFORMS = ("sensor", "binary_sensor", "datetime", "number", "switch", "button")
VT_PLATFORM = "versatile_thermostat"
DEFAULTS = {
    "absence": 10.0,
    "comfort": 19.0,
    "maximum": 23.0,
    "initial_rate": 0.8,
    "margin": 60,
    "lead": 48,
    "recalculate_minutes": 5,
    "sample_minutes": 15,
    "history_days": 30,
    "tolerance": 0.5,
    "stabilize_minutes": 15,
    "max_age_minutes": 90,
    "manage_absence": False,
    "restore_on_cancel": False,
    "trust_pac_action": False,
}
SOURCE_KEYS = ("thermostat", "indoor", "outdoor", "pac", "fallback", "weather", "humidity", "occupancy")
SOURCE_REQUIRED = ("thermostat", "indoor", "outdoor")
ATTR_KEYS = (
    "outdoor_attribute",
    "historical_thermostat",
    "historical_pac",
    "historical_indoor",
    "historical_outdoor",
)
VALID_STATES = (
    "disabled",
    "idle",
    "scheduled",
    "waiting",
    "preheating",
    "target_reached",
    "comfort",
    "manual_override",
    "degraded",
    "error",
)

DECISION_REASONS = (
    "idle",
    "disabled",
    "arrival_passed",
    "indoor_missing",
    "outdoor_missing",
    "thermostat_unavailable",
    "holding_comfort",
    "waiting_start",
    "already_warm",
    "command_retry_exhausted",
    "command_retry_wait",
    "command_failed",
    "preheating",
    "target_reached",
    "confirmed",
    "explicit_resume_required",
    "cancelled_restore_failed",
    "configuration_changed",
    "command_interrupted",
    "manual_thermostat_change",
    "thermostat_changed_since_observation",
)
