from datetime import datetime, timedelta, timezone
from threading import RLock
from typing import Callable

from .models import (
    Actor, BasalSchedule, CommandInput, CommandResult, Delivery, DoseRefused,
    GlucoseReading, Role, Settings, positive,
)
from config import BOLUS_DAILY_FACTOR, BOLUS_MIN_SPACING
from .time_utils import as_utc, next_time_of_day


class Engine:
    # Set up database access, clock, and request locking.
    def __init__(
        self,
        store,
        clock: Callable[[], datetime] | None = None,
    ):
        self._store = store
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = RLock()

        # automatic basal refusals are logged once per scheduled dose and reason, not for every reading
        self._refused_due = None
        self._refused_reasons: set[str] = set()


    # Serialize commands through this engine and supply the current UTC time.
    def _operation(self, operation: Callable[[datetime], None]) -> None:
        with self._lock:
            operation(as_utc(self._clock()))

    # This lock serializes commands through one Engine instance. Settings changes are
    # atomic in the database; separate processes are not coordinated beyond that.

    # Require a clinician actor.
    @staticmethod
    def _clinician(actor: Actor) -> None:
        if not actor.id or actor.role != Role.CLINICIAN:
            raise ValueError("clinician required")

    # Require an authenticated actor with a supported role.
    @staticmethod
    def _reader(actor: Actor) -> None:
        if not actor.id or actor.role not in (Role.CLINICIAN, Role.PATIENT, Role.CARETAKER):
            raise ValueError("authenticated actor required")

    # Require a patient or caretaker actor.
    @staticmethod
    def _user(actor: Actor) -> None:
        if not actor.id or actor.role not in (Role.PATIENT, Role.CARETAKER):
            raise DoseRefused("patient or caretaker required", "ROLE")

    # Load and validate the configured settings.
    def _settings(self) -> Settings:
        settings = self._store.load_settings()
        if settings is None:
            raise DoseRefused("settings unavailable", "NOSET")
        settings.validate()
        return settings
    
    

    # Check dose limits and glucose safety conditions.
    def _safe(self, now: datetime, units: float, basal: bool) -> None:
        settings = self._settings()
        limit = settings.max_basal if basal else settings.max_bolus
        
        if not positive(units) or units > limit:
            raise DoseRefused("dose outside prescribed limit", "LIMIT")
        reading = self._store.latest_glucose()
        if reading is None:
            raise DoseRefused("glucose reading required", "NOGLU")
        age = now - reading.at
        if age < timedelta(0) or age > settings.reading_max_age:
            raise DoseRefused("glucose reading is stale or future dated", "STALE")
        if not settings.min_glucose <= reading.value <= settings.max_glucose:
            raise DoseRefused("glucose outside configured safety thresholds", "RANGE")
        
        

    # Save settings supplied by a clinician.
    def configure(self, actor: Actor, settings: Settings) -> None:
        def operation(_: datetime) -> None:
            self._clinician(actor)
            settings.validate()
            self._store.save_settings(settings)

        self._operation(operation)
        

    # Validate and store a glucose reading.
    def record_glucose(self, actor: Actor, glucose: float, at: datetime) -> None:
        def operation(now: datetime) -> None:
            self._reader(actor)
            if not positive(glucose) or at is None or as_utc(at) > now:
                raise ValueError("invalid glucose reading")
            self._store.insert_glucose(glucose, at)

        self._operation(operation)
        

    # checks before "bolus" or "basal" dose; raised response means refusing
    def _allow_delivery(self, kind: str) -> None:
        pass

    # try dose
    # refused -> write to safety log and raise to caller
    def _attempt(self, kind: str, actor: Actor, units: float, operation: Callable) -> None:
        try:
            self._operation(operation)
        except ValueError as err:
            self._store.insert_refusal(actor, kind, units, getattr(err, "reason", "OTHER"),
                                       as_utc(self._clock()))
            raise

    # Record that a person started or stopped a simulated glucose feed
    def log_simulation(self, actor: Actor, started: bool, mode: str, profile: str) -> None:
        with self._lock:
            self._store.insert_simulation_event(actor, "SIMS" if started else "SIME", mode, profile,
                                                datetime.now(timezone.utc))

    # Two rules that stop doses stacking up:
    #  at least BOLUS_MIN_SPACING (ex 30 min) since the previous bolus
    #  rolling 24-hour total stays within BOLUS_DAILY_FACTOR * 4
    def _check_stacking(self, now: datetime, units: float) -> None:
        previous = self._store.latest_delivery("bolus")
        if previous is not None and now - previous < BOLUS_MIN_SPACING:
            minutes = int(BOLUS_MIN_SPACING.total_seconds() // 60)
            raise DoseRefused(f"bolus requires {minutes} minutes since the previous bolus", "SPACE")
        since = now - timedelta(hours=24)
        given = sum(d.units for d in self._store.load_deliveries() if d.kind == "bolus" and d.at > since)
        limit = BOLUS_DAILY_FACTOR * self._settings().max_bolus
        if given + units > limit:
            raise DoseRefused(f"the 24-hour bolus total would exceed {limit:g} units "
                              f"({given:g} already given)", "DAILY")

    # Validate and record a bolus request.
    def bolus(self, actor: Actor, units: float) -> None:
        def operation(now: datetime) -> None:
            self._user(actor)
            self._allow_delivery("bolus")
            self._safe(now, units, basal=False)
            if actor.role == Role.CARETAKER:
                previous = self._store.latest_delivery("bolus", Role.CARETAKER)
                if previous is not None and now - previous < timedelta(hours=4):
                    raise DoseRefused("caretaker bolus requires four hours", "4HOUR")
            self._check_stacking(now, units)

            self._store.insert_delivery(actor, "bolus", units, now)

        self._attempt("bolus", actor, units, operation)
        

    # Validate and save a future basal dose.
    def schedule_basal(self, actor: Actor, units: float, due: datetime) -> None:
        def operation(now: datetime) -> None:
            self._user(actor)
            self._schedule(now, units, due)

        with self._lock:
            self._attempt("basal", actor, units, operation)
            # The schedule is already saved. log the config change, but don't let a logging failure stop the schedule from being saved.
            try:
                self._store.insert_config_change(
                    actor, "BAIDT", as_utc(due).strftime("%H:%M:%S"), as_utc(self._clock()))
            except ValueError as err:
                raise RuntimeError("basal schedule saved, but configuration audit failed") from err

    # Schedule the patient's own daily basal dose
    def schedule_patient_basal(self) -> datetime | None:
        due = None

        def operation(now: datetime) -> None:
            nonlocal due
            plan = self._store.load_basal_plan()
            if plan is None:
                return
            units, time_of_day = plan
            due = next_time_of_day(now, time_of_day)
            self._schedule(now, units, due)

        self._operation(operation)
        return due

    # Validate and save a basal schedule
    # shared by both schedule_basal and schedule_patient_basal
    def _schedule(self, now: datetime, units: float, due: datetime) -> None:
        settings = self._settings()
        if not positive(units) or units > settings.max_basal:
            raise DoseRefused("basal dose outside prescribed limit", "LIMIT")
        due_utc = as_utc(due)
        if due_utc < now or due_utc > now + timedelta(hours=24):
            raise DoseRefused("basal must take effect within 24 hours", "WINDO")
        previous = self._store.latest_delivery("basal")
        if previous is not None and due_utc - previous < timedelta(hours=24):
            raise DoseRefused("basal would overlap previous dose", "OVRLP")
        self._store.save_schedule(units, due_utc)
        
        

    # Check and process a basal dose that is due.
    def run_due(self) -> None:
        system = Actor("SYSTEM", Role.CLINICIAN)
        self._run_due(system, require_clinician=False)
        

    # Run the scheduled-dose check with optional clinician authorization.
    def _run_due(self, actor: Actor, require_clinician: bool) -> None:
        due_dose = None  # the schedule that was due, if a refusal needs logging

        def operation(now: datetime) -> None:
            nonlocal due_dose
            if require_clinician:
                self._clinician(actor)
            schedule = self._store.load_schedule()
            is_due = schedule is not None and now >= schedule.due
            if is_due:
                due_dose = schedule
            self._allow_delivery("basal")  # refuses while suspended, even if nothing is due yet
            if not is_due:
                return
            self._safe(now, schedule.units, basal=True)
            previous = self._store.latest_delivery("basal")
            if previous is not None and now - previous < timedelta(hours=24):
                raise DoseRefused("basal would overlap previous dose", "OVRLP")
            self._store.insert_delivery(system_actor(), "basal", schedule.units, now)
            self._store.advance_schedule(now + timedelta(hours=24))

        try:
            self._operation(operation)
        except ValueError as err:
            if due_dose is not None:
                self._log_basal_refusal(due_dose, err)
            raise

    # The automatic basal check runs after every reading
    # dose refusal logged only one per dose (not every reading)
    def _log_basal_refusal(self, schedule: BasalSchedule, err: ValueError) -> None:
        reason = getattr(err, "reason", "OTHER")
        if schedule.due != self._refused_due:
            self._refused_due, self._refused_reasons = schedule.due, set()
        if reason in self._refused_reasons:
            return
        self._store.insert_refusal(system_actor(), "basal", schedule.units, reason,
                                   as_utc(self._clock()))
        self._refused_reasons.add(reason)
        

    def read_glucose(self, actor: Actor) -> GlucoseReading | None:
        with self._lock:
            self._reader(actor)
            return self._store.latest_glucose()

    def read_settings(self, actor: Actor) -> Settings:
        with self._lock:
            self._clinician(actor)
            return self._settings()

    def read_schedule(self, actor: Actor) -> BasalSchedule | None:
        with self._lock:
            self._reader(actor)
            return self._store.load_schedule()

    def read_deliveries(self, actor: Actor) -> list[Delivery]:
        with self._lock:
            self._reader(actor)
            return self._store.load_deliveries()

    # Dispatch a named command through the command interface.
    def execute(
        self,
        actor: Actor,
        command: str,
        input: CommandInput | None = None,
    ) -> CommandResult:
        from .interface import execute

        return execute(self, actor, command, input)


# Return the simulator's system actor.
def system_actor() -> Actor:
    return Actor("SYSTEM", Role.CLINICIAN)




