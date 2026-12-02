"""Shared state, data acquisition and command arbitration."""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from statistics import mean

from homeassistant.components.recorder import get_instance
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .backtest import validate
from .const import DEFAULTS, DOMAIN
from .history import MAX_WINDOWS, WINDOW_SECONDS, episodes, read_recorder
from .model import Episode, ThermalModel, celsius
from .planner import predict
from .sources import choose, temperature, trajectory, weather_bias
from .storage import PlannerStore
from .thermostat import Settings, Thermostat, settings

_LOGGER = logging.getLogger(__name__)
RUNNING = {"preheating", "target_reached", "comfort"}
MAX_SESSIONS = 40
HISTORY_SOURCES = (
    "thermostat",
    "pac",
    "indoor",
    "outdoor",
    "outdoor_attribute",
    "occupancy",
    "trust_pac_action",
    "historical_thermostat",
    "historical_pac",
    "historical_indoor",
    "historical_outdoor",
)


@dataclass(frozen=True)
class Arrival:
    at: str
    target: float
    absence: float

    @property
    def time(self) -> datetime:
        return datetime.fromisoformat(self.at)


class Coordinator:
    """Own the scheduled arrival, the editable draft, and command state."""

    def __init__(self, hass: HomeAssistant, entry) -> None:
        self.hass = hass
        self.entry = entry
        self.config = {
            **DEFAULTS,
            **entry.data,
            **entry.options,
            "temperature_unit": hass.config.units.temperature_unit,
        }
        self.store = PlannerStore(hass, entry.entry_id)
        self.thermostat = Thermostat(hass, self.config["thermostat"])
        self.lock = asyncio.Lock()
        self.listeners: set[Callable] = set()
        self.unsubscribers: list[Callable] = []
        self.wake: Callable | None = None
        self.import_task: asyncio.Task | None = None
        self.root_task: asyncio.Task | None = None
        self.closing = False
        self.enabled = True
        self.simulation = True
        self.arrival: Arrival | None = None
        self.draft_at: datetime | None = None
        self.draft_target = self.config["comfort"]
        self.draft_absence = self.config["absence"]
        self.phase = "idle"
        self.status = "idle"
        self.reason = "idle"
        self.manual = False
        self.interventions: list[dict] = []
        self.command: dict = {}
        self.baseline: Settings | None = None
        self.stable_since: datetime | None = None
        self.prediction = None
        self.quality = None
        self.heat_rate = None
        self.cool_rate = None
        self.applied_margin = None
        self.comparable_count = None
        self.windows: list[Episode] = []
        self.episodes: list[Episode] = []
        self.backtest: dict = {}
        self.cursor: float = 0
        self.import_error = False
        self.history_status = "pending"
        self.earliest_learning: float = 0
        self.inside = self.local = self.outside = self.last_local = None
        self.bias_samples: list[tuple[str, float]] = []
        self.bias = None
        self.forecast: list[tuple[datetime, float]] = []
        self.forecast_attempt: datetime | None = None
        self.session: dict | None = None
        self.sessions: list[dict] = []
        self.model = None
        self.force_start = False
        self.expired = False
        self._checkpoint: tuple | None = None
        self.last_indoor = None
        self.planned_start: datetime | None = None

    async def load(self) -> None:
        data = await self.store.async_load() or {}
        self.enabled = data.get("enabled", True)
        self.simulation = data.get("simulation", True)
        self.draft_at = _date(data.get("draft_at"))
        self.draft_target = data.get("draft_target", self.config["comfort"])
        self.draft_absence = data.get("draft_absence", self.config["absence"])
        self.arrival = Arrival(**data["arrival"]) if data.get("arrival") else None
        self.phase = data.get("phase", "idle")
        self.status = data.get("status", "idle")
        self.reason = data.get("reason", "idle")
        self.manual = data.get("manual", False)
        self.baseline = Settings(*data["baseline"]) if data.get("baseline") else None
        self.command = data.get("command", {})
        self.stable_since = _date(data.get("stable_since"))
        self.session = data.get("session")
        if self.session and self.session.get("reached") is None:
            self.stable_since = None
        self.force_start = data.get("force_start", False)
        self.expired = data.get("expired", False)
        self.planned_start = _date(data.get("planned_start"))
        self.sessions = data.get("sessions", [])
        self.interventions = data.get("interventions", [])
        self.earliest_learning = data.get("earliest_learning", 0)
        if data.get("source_signature") == self._signature():
            self.cursor = data.get("cursor", 0)
            self.windows = [Episode(**row) for row in data.get("windows", [])]
            self.bias_samples = [tuple(row) for row in data.get("bias_samples", [])]
            self.bias = weather_bias([delta for _, delta in self.bias_samples])
        elif data and self.arrival and not self.simulation:
            self._manual_event("configuration_changed")
        if self.command.get("pending"):
            self.command["pending"] = False
            if self.arrival and not self.simulation:
                self._manual_event("command_interrupted")
        await self._refresh_model()

    def _signature(self):
        return [
            self.config.get(key)
            for key in (
                *HISTORY_SOURCES,
                "fallback",
                "weather",
                "temperature_unit",
                "sample_minutes",
                "max_age_minutes",
                "history_days",
            )
        ]

    def _data(self) -> dict:
        return {
            "enabled": self.enabled,
            "simulation": self.simulation,
            "draft_at": self.draft_at.isoformat() if self.draft_at else None,
            "draft_target": self.draft_target,
            "draft_absence": self.draft_absence,
            "arrival": asdict(self.arrival) if self.arrival else None,
            "phase": self.phase,
            "status": self.status,
            "reason": self.reason,
            "manual": self.manual,
            "baseline": self.baseline,
            "command": self.command,
            "stable_since": self.stable_since.isoformat() if self.stable_since else None,
            "session": self.session,
            "sessions": self.sessions,
            "interventions": self.interventions,
            "force_start": self.force_start,
            "expired": self.expired,
            "planned_start": self.planned_start.isoformat() if self.planned_start else None,
            "windows": [asdict(row) for row in self.windows],
            "cursor": self.cursor,
            "source_signature": self._signature(),
            "bias_samples": self.bias_samples,
            "earliest_learning": self.earliest_learning,
        }

    @callback
    def publish(self) -> None:
        checkpoint = (
            self.status,
            self.reason,
            self.phase,
            self.manual,
            self.arrival,
            self.draft_at,
            self.draft_target,
            self.draft_absence,
            self.cursor,
            self.stable_since,
            self.planned_start.replace(second=0, microsecond=0) if self.planned_start else None,
            self.bias_samples[-1] if self.bias_samples else None,
            int(dt_util.utcnow().timestamp()) // 1800 if self.session else None,
        )
        if self._checkpoint != checkpoint:
            self._checkpoint = checkpoint
            self.store.async_delay_save(self._data, 45)
        for listener in tuple(self.listeners):
            listener()

    async def start(self) -> None:
        self.unsubscribers.extend(
            (
                async_track_time_interval(
                    self.hass,
                    self.tick,
                    timedelta(minutes=self.config["recalculate_minutes"]),
                ),
                async_track_time_interval(self.hass, self._increment, timedelta(hours=1)),
                async_track_state_change_event(self.hass, [self.thermostat.entity_id], self._observe),
            )
        )
        self.root_task = self.entry.async_create_background_task(
            self.hass,
            self._startup(),
            f"{DOMAIN} startup",
        )

    async def _startup(self) -> None:
        await self.tick()
        if not self.closing:
            self.start_import(full=not self.cursor)

    async def stop(self) -> None:
        self.closing = True
        if self.wake:
            self.wake()
        for unsubscribe in self.unsubscribers:
            unsubscribe()
        for task in (self.root_task, self.import_task):
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        async with self.lock:
            await self.store.async_save(self._data())

    async def _increment(self, _now: datetime) -> None:
        if not self.closing:
            self.start_import(full=not self.cursor)

    @callback
    def start_import(self, full: bool = True) -> None:
        if self.closing or (self.import_task and not self.import_task.done()):
            return
        self.history_status = "importing"
        self.publish()
        self.import_task = self.entry.async_create_background_task(
            self.hass,
            self._import(full),
            f"{DOMAIN} history",
        )

    async def _import(self, full: bool) -> None:
        now = dt_util.utcnow()
        end = now - timedelta(minutes=2)
        cutoff = max(now.timestamp() - self.config["history_days"] * 86400, self.earliest_learning)
        first = datetime.fromtimestamp(cutoff, dt_util.UTC)
        if not full and self.cursor:
            first = max(first, datetime.fromtimestamp(self.cursor - WINDOW_SECONDS, dt_util.UTC))
        rows = []
        try:
            recorder = get_instance(self.hass)
            if not await asyncio.shield(recorder.async_db_ready):
                raise HomeAssistantError("recorder_unavailable")
            while first < end:
                stop = min(end, first + timedelta(days=2))
                rows.extend(
                    await recorder.async_add_executor_job(
                        read_recorder,
                        self.hass,
                        self.config,
                        first,
                        stop,
                    )
                )
                if stop == end:
                    break
                first = datetime.fromtimestamp(
                    int(stop.timestamp()) // WINDOW_SECONDS * WINDOW_SECONDS,
                    dt_util.UTC,
                )
            async with self.lock:
                merged = {} if full else {row.start: row for row in self.windows if row.start >= cutoff}
                merged.update({row.start: row for row in rows})
                self.windows = sorted(merged.values(), key=lambda row: row.start)[-MAX_WINDOWS:]
                self.cursor = end.timestamp()
                self.import_error = False
                self.history_status = "ready" if self.windows else "empty"
                await self._refresh_model()
                self.publish()
        except HomeAssistantError, OSError, RuntimeError, ValueError:
            self.import_error = True
            self.history_status = "error"
            _LOGGER.warning("Recorder analysis failed")
            self.publish()
        except Exception:
            self.import_error = True
            self.history_status = "error"
            _LOGGER.exception("Unexpected Recorder analysis failure")
            self.publish()
        await self.tick()

    async def _refresh_model(self) -> None:
        windows = self.windows
        now = dt_util.utcnow()
        initial = self.config["initial_rate"]

        def aggregate():
            grouped = episodes(windows)
            return grouped, ThermalModel(grouped, now, initial), validate(grouped, initial)

        self.episodes, self.model, self.backtest = await self.hass.async_add_executor_job(aggregate)

    async def reset(self) -> None:
        if self.import_task and not self.import_task.done():
            self.import_task.cancel()
            await asyncio.gather(self.import_task, return_exceptions=True)
        self.windows = []
        self.cursor = 0
        self.earliest_learning = dt_util.utcnow().timestamp()
        self.history_status = "empty"
        self.import_error = False
        self.bias_samples = []
        self.bias = None
        self.sessions = []
        if self.session:
            self.session["exclude_from_learning"] = True
        await self._refresh_model()
        await self.store.async_save(self._data())
        self.publish()

    @callback
    def _observe(self, event) -> None:
        if self.simulation or not self.arrival or not self.enabled or self.manual:
            return
        old = settings(event.data["old_state"])
        new = settings(event.data["new_state"])
        if new is None or new == (self.baseline if old is None else old):
            return
        if self.thermostat.owns_change(old, new, event.context):
            self.baseline = new
            return
        if old is not None or self.baseline is not None:
            self._manual_event("manual_thermostat_change")

    @callback
    def _manual_event(self, reason: str) -> None:
        self.manual = True
        self.interventions = (
            [*self.interventions, {"at": dt_util.utcnow().isoformat(), "reason": reason}]
        )[-MAX_SESSIONS:]
        if self.session:
            self.session["interrupted"] = True
        self._set_status("manual_override", reason)
        self.publish()

    def _set_status(self, status: str, reason: str, phase: str | None = None) -> None:
        if self.status != status or self.reason != reason or (phase and self.phase != phase):
            _LOGGER.debug("Planner transition %s to %s (%s)", self.status, status, reason)
        self.status, self.reason = status, reason
        if phase:
            self.phase = phase

    def _source(self, key: str):
        entity = self.config.get(key)
        return self.hass.states.get(entity) if entity else None

    def _measure(self, now: datetime) -> None:
        age = self.config["max_age_minutes"]
        unit = self.config["temperature_unit"]
        inside = temperature(self._source("indoor"), now, age, "switchbot", unit, indoor=True)
        if (
            self.last_indoor
            and inside
            and inside.at - self.last_indoor.at < timedelta(minutes=5)
            and abs(inside.value - self.last_indoor.value) > 4
        ):
            inside = None
        self.inside = inside
        if inside:
            self.last_indoor = inside
        self.local = temperature(
            self._source("outdoor"), now, age, "mitsubishi", unit, self.config.get("outdoor_attribute")
        )
        fallback = temperature(self._source("fallback"), now, age, "fallback", unit)
        weather = temperature(self._source("weather"), now, age, "weather", unit, "temperature")
        if self.local or fallback:
            self.last_local = self.local or fallback
        if weather and self.bias is not None:
            weather = type(weather)(weather.value + self.bias, weather.at, weather.source)
        self.outside = choose(now, age, (self.local, fallback, weather), self.last_local)

    async def _weather(self, now: datetime) -> None:
        entity = self.config.get("weather")
        if not entity or (self.forecast_attempt and now - self.forecast_attempt < timedelta(minutes=45)):
            return
        self.forecast_attempt = now
        weather = self._source("weather")
        unit = self.config["temperature_unit"]
        current = temperature(weather, now, self.config["max_age_minutes"], "weather", unit, "temperature")
        if (
            self.local
            and current
            and abs(self.local.value - current.value) <= 12
            and abs(self.local.at - current.at) <= timedelta(minutes=45)
            and (not self.bias_samples or self.bias_samples[-1][0] != self.local.at.isoformat())
        ):
            self.bias_samples = (
                [*self.bias_samples, (self.local.at.isoformat(), self.local.value - current.value)]
            )[-96:]
            self.bias = weather_bias([delta for _, delta in self.bias_samples])
        try:
            async with asyncio.timeout(8):
                data = await self.hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"entity_id": entity, "type": "hourly"},
                    blocking=True,
                    return_response=True,
                )
            points = {}
            for row in (data or {}).get(entity, {}).get("forecast", []):
                at = dt_util.parse_datetime(row["datetime"])
                external = celsius(
                    row.get("temperature"),
                    weather.attributes.get("temperature_unit", unit) if weather else unit,
                )
                if at and at.tzinfo and external is not None and now < at < now + timedelta(days=7):
                    points[at] = external
            self.forecast = sorted(points.items())
        except HomeAssistantError, TimeoutError, ValueError, TypeError, KeyError:
            self.forecast = []

    async def tick(self, _now: datetime | None = None) -> None:
        if self.closing:
            return
        async with self.lock:
            await self._tick()
            self.publish()

    async def _tick(self) -> None:
        now = dt_util.utcnow()
        self._measure(now)
        await self._weather(now)
        self._measure(dt_util.utcnow())
        now = dt_util.utcnow()
        self.prediction = None
        self.quality = None
        if self.wake:
            self.wake()
            self.wake = None
        if self.model and self.inside and self.outside:
            self.quality = self.model.quality(self.outside.value, self.outside.source)
            if self.quality == "supported" and not any(at > now for at, _ in self.forecast):
                self.quality = "limited"
            self.cool_rate = self.model.loss(self.inside.value, self.outside.value)
        else:
            self.cool_rate = None
        self.heat_rate = self.applied_margin = self.comparable_count = None
        if not self.enabled:
            self._set_status("disabled", "disabled")
            return
        if not self.arrival:
            self._set_status("idle", "idle", "idle")
            return
        if self.manual:
            self._set_status("manual_override", self.reason)
            return
        if self.expired:
            self._set_status("degraded", "arrival_passed")
            return
        if now >= self.arrival.time and self.phase not in RUNNING and not self.force_start:
            self.expired = True
            self._set_status("degraded", "arrival_passed")
            return
        if not (self.inside and self.outside and self.model):
            self.stable_since = None
            self._set_status("degraded", "indoor_missing" if not self.inside else "outdoor_missing")
            return
        await self._plan(now, active=self.force_start or self.phase in RUNNING)
        if self.manual:
            return
        if not self.simulation and not self._control_ready():
            if not self.manual:
                self._set_status("degraded", "thermostat_unavailable")
            return
        if self.manual:
            return
        if self.phase in RUNNING:
            if self.phase == "comfort":
                self._set_status("comfort", "holding_comfort")
            else:
                self._progress(now)
            return
        assert self.prediction is not None
        start = self.prediction.start
        if self.force_start or (start is not None and start <= now + timedelta(seconds=1)):
            if await self._command("comfort", self.arrival.target):
                self._begin(now)
                self._progress(now)
            return
        self.planned_start = start
        # If passive conditions suffice, switch to comfort at arrival, with no early heating.
        self._set_status("waiting", "waiting_start" if start else "already_warm", "waiting")
        self.wake = async_track_point_in_utc_time(self.hass, self._at_start, start or self.arrival.time)
        if self.config["manage_absence"]:
            await self._command("absence", self.arrival.absence)

    async def _at_start(self, _at: datetime) -> None:
        self.wake = None
        if (
            self.arrival
            and dt_util.utcnow() >= self.arrival.time
            and self.prediction
            and self.prediction.start is None
            and self.phase == "waiting"
        ):
            async with self.lock:
                if (
                    self.arrival
                    and dt_util.utcnow() >= self.arrival.time
                    and not self.expired
                    and self.phase == "waiting"
                ):
                    self.force_start = True
        await self.tick()

    async def _plan(self, now: datetime, active: bool) -> None:
        assert self.arrival and self.inside and self.outside and self.model
        margin = self.config["margin"]
        if self.quality == "supported":
            margin = max(0, margin - 15)
        elif self.outside.source != "mitsubishi":
            margin += 30
        outside = trajectory(now, self.outside, self.forecast, self.bias)
        self.applied_margin = margin
        self.comparable_count = self.model.comparable(self.outside.value)
        self.heat_rate = self.model.heat_rate(self.inside.value, self.outside.value, self.arrival.target)
        floor = self.arrival.absence if self.config["manage_absence"] else self.thermostat.target_celsius()
        # A floor applies only against additional cooling.
        floor = min(floor, self.inside.value) if floor is not None else None
        self.prediction = await self.hass.async_add_executor_job(
            predict,
            now,
            self.arrival.time,
            self.inside.value,
            outside,
            self.arrival.target,
            floor,
            self.model,
            int(self.config["lead"]),
            margin,
            self.config["tolerance"],
            active,
        )

    def _control_ready(self) -> bool:
        actual = settings(self.thermostat.state)
        pac = self._source("pac")
        if actual is None or (
            self.config.get("pac") and (pac is None or pac.state in ("unknown", "unavailable"))
        ):
            return False
        if self.baseline is not None and self.baseline != actual:
            self._manual_event("thermostat_changed_since_observation")
            return False
        self.baseline = actual
        return True

    async def _command(self, kind: str, target: float) -> bool:
        if self.simulation:
            return True
        now = dt_util.utcnow()
        if self.command.get("kind") == kind and self.command.get("target") == target:
            if self.command.get("verified"):
                return True
            if self.command["attempts"] >= 3 or now.timestamp() < self.command.get("retry_at", 0):
                self._set_status(
                    "error",
                    "command_retry_exhausted" if self.command["attempts"] >= 3 else "command_retry_wait",
                )
                return False
            attempts = self.command["attempts"] + 1
        else:
            attempts = 1
        self.command = {
            "kind": kind,
            "target": target,
            "requested_at": now.isoformat(),
            "verified": False,
            "attempts": attempts,
            "pending": True,
        }
        await self.store.async_save(self._data())

        def allowed() -> bool:
            self._measure(dt_util.utcnow())
            return (
                not self.closing
                and self.enabled
                and not self.manual
                and self.inside is not None
                and self.outside is not None
                and self._control_ready()
            )

        try:
            sent = await self.thermostat.apply(
                target, self.config["maximum"], simulation=self.simulation, allowed=allowed
            )
        except (HomeAssistantError, OSError) as error:
            _LOGGER.warning("Versatile Thermostat request failed (%s)", type(error).__name__)
            self.command["retry_at"] = now.timestamp() + 60 * 2 ** (attempts - 1)
            if not self.manual:
                self._set_status("error", "command_failed")
            return False
        else:
            if self.manual:
                return False
            self.baseline = settings(self.thermostat.state)
            self.command.update(verified=True, verified_at=dt_util.utcnow().isoformat(), services=sent)
            return True
        finally:
            self.command["pending"] = False
            await self.store.async_save(self._data())

    def _begin(self, now: datetime) -> None:
        assert self.arrival and self.inside and self.prediction
        self.force_start = False
        self.session = {
            "scheduled_arrival": self.arrival.at,
            "target": self.arrival.target,
            "simulation": self.simulation,
            "initial_temperature": self.inside.value,
            "planned_start": (self.planned_start or self.prediction.start or now).isoformat(),
            "start": now.isoformat(),
            "estimated_target": (self.prediction.reached.isoformat() if self.prediction.reached else None),
            "predicted_arrival": round(self.prediction.arrival_temp, 2),
            "reached": None,
            "quality": self.quality,
            "outside": [],
            "inside": [],
        }
        self._set_status("preheating", "preheating", "preheating")

    def _progress(self, now: datetime) -> None:
        assert self.inside and self.outside and self.arrival
        if self.session:
            for key, reading in (("outside", self.outside), ("inside", self.inside)):
                trail = self.session[key]
                if not trail or trail[-1][0] != reading.at.isoformat():
                    trail.append((reading.at.isoformat(), reading.value))
                    del trail[:-600]
        if self.inside.value >= self.arrival.target - self.config["tolerance"]:
            if self.stable_since is None:
                self.stable_since = now
            # A second distinct sensor report is required.
            if self.inside.at - self.stable_since >= timedelta(minutes=self.config["stabilize_minutes"]):
                if self.session and not self.session["reached"]:
                    self.session["reached"] = now.isoformat()
                self._set_status("target_reached", "target_reached", "target_reached")
        else:
            self.stable_since = None
            self._set_status("preheating", "preheating", "preheating")
        if now >= self.arrival.time:
            if self.session and "arrival_temperature" not in self.session:
                distance = abs(self.inside.at - self.arrival.time)
                window = timedelta(minutes=self.config["sample_minutes"])
                if distance <= window:
                    self._finish_arrival(self.inside.value)
                    self.session["arrival_measured_at"] = self.inside.at.isoformat()
                elif now >= self.arrival.time + window:
                    self._finish_arrival(None)
            if self.phase == "target_reached":
                self._archive("completed")
                self._set_status("comfort", "holding_comfort", "comfort")

    def _finish_arrival(self, value: float | None) -> None:
        assert self.session is not None
        self.session["arrival_temperature"] = value
        self.session["error"] = (
            round(self.session["predicted_arrival"] - value, 2) if value is not None else None
        )

    def _archive(self, outcome: str) -> None:
        if self.session and not self.session.get("exclude_from_learning"):
            row = self.session
            row["outcome"] = outcome
            row.setdefault("arrival_temperature", None)
            row.setdefault("error", None)
            row["mean_outdoor"] = (
                round(mean(temp for _, temp in row["outside"]), 2) if row["outside"] else None
            )
            if row["reached"]:
                row["heating_minutes"] = round(
                    (
                        datetime.fromisoformat(row["reached"]) - datetime.fromisoformat(row["start"])
                    ).total_seconds()
                    / 60,
                    1,
                )
            self.sessions = ([*self.sessions, row])[-MAX_SESSIONS:]
        self.session = None

    async def schedule(self, at: datetime, target: float, absence: float) -> None:
        now = dt_util.utcnow()
        if at <= now or at - now > timedelta(days=365):
            raise HomeAssistantError("arrival_must_be_within_next_year")
        if absence > target:
            raise HomeAssistantError("absence_must_not_exceed_target")
        self.thermostat.setpoint(target, self.config["maximum"], require_state=False)
        self.thermostat.setpoint(absence, self.config["maximum"], require_state=False)
        self._archive("rescheduled")
        self.arrival = Arrival(at.isoformat(), target, absence)
        self.draft_at, self.draft_target, self.draft_absence = at, target, absence
        self._set_status("scheduled", "confirmed", "scheduled")
        self.command = {}
        self.stable_since = None
        self.force_start = self.expired = False
        self.planned_start = None
        self.baseline = settings(self.thermostat.state)
        if self.manual:
            self._set_status("manual_override", "explicit_resume_required")
        await self.store.async_save(self._data())
        await self._tick()

    async def cancel(self) -> None:
        restore_failed = False
        if (
            self.arrival
            and self.config["restore_on_cancel"]
            and not self.manual
            and self.enabled
            and not self.simulation
            and self.command.get("kind") == "comfort"
            and self.command.get("verified")
        ):
            self._measure(dt_util.utcnow())
            restore_failed = not await self._command("cancel", self.arrival.absence)
        self._archive("cancelled")
        self.arrival = None
        self.manual = self.force_start = self.expired = False
        self.stable_since = None
        self.baseline = None
        self.planned_start = None
        await self._tick()
        if restore_failed:
            self._set_status("error", "cancelled_restore_failed", "idle")
        await self.store.async_save(self._data())
        self.publish()
        if restore_failed:
            raise HomeAssistantError("arrival_cancelled_absence_not_confirmed")

    async def set_mode(self, simulation: bool) -> None:
        if self.simulation != simulation:
            self.simulation = simulation
            self._archive("mode_changed")
            self.arrival = None
            self.manual = self.force_start = self.expired = False
            self.command = {}
            self.baseline = None
            self.stable_since = None
            self.planned_start = None
            await self._tick()
            await self.store.async_save(self._data())

    async def operate(self, action: str) -> None:
        if action == "start_now":
            if not self.arrival or not self.enabled or self.manual:
                raise HomeAssistantError("confirmed_enabled_arrival_required")
            self.force_start = self.phase not in RUNNING
            self.expired = False
        elif action == "resume":
            self.manual = False
            self.command = {}
            self.baseline = settings(self.thermostat.state)
            if self.phase in RUNNING and self.phase != "comfort":
                self._archive("interrupted")
                self.phase = "scheduled"
                self.force_start = True
            self.stable_since = None
        await self._tick()
        if action != "recalculate":
            await self.store.async_save(self._data())


def _date(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None
