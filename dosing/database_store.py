"""
Translate dosing operations into the internal.database API.
"""
from datetime import datetime, timedelta
from importlib import import_module

from config import HIGH, LOW
from .models import BasalSchedule, Delivery, GlucoseReading, Role, Settings
from .time_utils import as_utc


class DatabaseStore:
    """Translate dosing models into calls to internal.database."""

    def __init__(self, *, reading_max_age: timedelta, users=None, logs=None):
        if reading_max_age <= timedelta(0):
            raise ValueError("reading_max_age must be positive")
        self.users = users if users is not None else import_module(
            "internal.database.users_interaction"
        )
        self.logs = logs if logs is not None else import_module(
            "internal.database.logs_interaction"
        )
        # Reading freshness is application configuration (config.MAX_AGE_MIN), not a
        # patient field, so it is deliberately not persisted in the database.
        self.reading_max_age = reading_max_age

    # Settings are saved in one transaction (see set_patient_safety_limits). The database
    # layer also serializes writes with its own process-wide lock.

    def load_settings(self):
        patient = self.users.get_patient_record()
        if patient is None:
            return None
        return Settings(patient.BODL, patient.BADL, patient.LBSAT, patient.HBSAT,
                        self.reading_max_age)

    def save_settings(self, settings):
        settings.validate()
        if settings.reading_max_age != self.reading_max_age:
            raise ValueError("reading_max_age is application configuration, not a patient field")
        # One transaction: a failure cannot leave only some of the limits updated.
        self.users.set_patient_safety_limits(settings.max_bolus, settings.max_basal,
                                             settings.min_glucose, settings.max_glucose)

    @staticmethod
    def _parts(at):
        value = as_utc(at)
        return value.date().isoformat(), value.time().isoformat(timespec="microseconds")

    @staticmethod
    def _at(log):
        # The database Log contract uses ISO date/time strings, with naive
        # values interpreted as UTC just as in the existing simulator.
        return as_utc(datetime.fromisoformat(f"{log.date}T{log.time}"))

    def _logs(self, event):
        records = self.logs.get_logs_by_type("safety", event)
        if records is None:
            raise NotImplementedError("get_logs_by_type() must return a sequence, including [] when empty")
        return records

    def insert_glucose(self, glucose, at):
        self._write_log(self.logs.add_GR_log, "GR", at, glucoseReading=glucose)

    def _write_log(self, writer, event, at, username="", role="", **details):
        from internal.database.classes import Log
        from internal.database.log_writer import write_safety_log

        write_safety_log(
            writer,
            lambda number: Log(*self._parts(at), number, event, username, role, **details),
            self.logs.next_health_safety_log_number,
        )

    # alerts and the safety log (used by internal.alerts) --------------

    # low high threshold from patient info; none if no threshold
    def load_thresholds(self):
        try:
            patient = self.users.get_patient_record()
        except TypeError:  # the real helper raises this when there is no patient row yet
            return None
        if patient is None or patient.LBSAT is None or patient.HBSAT is None:
            return None
        return float(patient.LBSAT), float(patient.HBSAT)

    def insert_alert(self, kind, glucose, at):
        writer = self.logs.add_HBSA_log if kind == HIGH else self.logs.add_LBSA_log
        self._write_log(writer, kind, at, glucoseReading=glucose)

    # every stored alert as (at, log number, kind, glucose), not in any order
    def load_alerts(self):
        return [(self._at(log), log.logNumber, kind, float(log.glucoseReading))
                for kind in (HIGH, LOW)
                for log in self.logs.get_logs_by_type("safety", kind)]

    def next_log_number(self):
        return self.logs.next_health_safety_log_number()

    def logs_between(self, first, last):
        return self.logs.get_logs_by_range("safety", first, last)

    def latest_glucose(self):
        records = self._logs("GR")
        latest = max(records, key=self._at, default=None)
        return None if latest is None else GlucoseReading(latest.glucoseReading, self._at(latest))

    def insert_delivery(self, actor, kind, units, at):
        if kind not in ("bolus", "basal"):
            raise ValueError("unknown delivery kind")
        method = self.logs.add_BOID_log if kind == "bolus" else self.logs.add_BAID_log
        # For clinician actors, Actor.id must be the authenticated username.
        username = actor.id if actor.role == Role.CLINICIAN else ""
        event = "BOID" if kind == "bolus" else "BAID"
        self._write_log(method, event, at, username, actor.role.value, insulinAmount=units)

    # log a refused bolus or basal request
    def insert_refusal(self, actor, kind, units, reason, at):
        reading = self.latest_glucose()
        event, writer = (("BOIR", self.logs.add_BOIR_log) if kind == "bolus"
                         else ("BAIR", self.logs.add_BAIR_log))
        username = actor.id if actor.role == Role.CLINICIAN else ""
        self._write_log(writer, event, at, username, actor.role.value, insulinAmount=units,
                        glucoseReading=None if reading is None else reading.value, safetyLimit=reason)

    # log start/stop simulation 
    def insert_simulation_event(self, actor, event, mode, profile, at):
        writer = self.logs.add_SIMS_log if event == "SIMS" else self.logs.add_SIME_log
        username = actor.id if actor.role == Role.CLINICIAN else ""
        self._write_log(writer, event, at, username, actor.role.value, safetyLimit=mode, newLimitVal=profile)

    # log insulin setting change
    def insert_config_change(self, actor, name, value, at):
        username = actor.id if actor.role == Role.CLINICIAN else ""
        self._write_log(self.logs.add_PSL_log, "PSL", at, username, actor.role.value,
                        safetyLimit=name, newLimitVal=value)

    def load_deliveries(self):
        result = []
        for event, kind in (("BOID", "bolus"), ("BAID", "basal")):
            for log in self._logs(event):
                role = Role(log.initiatingUserRole)
                # Existing logs retain clinician username but no patient/caretaker
                # ID. Empty IDs explicitly represent that unavailable information.
                actor_id = log.initiatingClinicianUserName or ""
                result.append(Delivery(actor_id, role, kind, log.insulinAmount, self._at(log)))
        return sorted(result, key=lambda delivery: delivery.at, reverse=True)

    def latest_delivery(self, kind, role=None):
        return max((delivery.at for delivery in self.load_deliveries()
                    if delivery.kind == kind and (role is None or delivery.role == role)),
                   default=None)

    # basal plan from patient info; none if no patient or no plan
    def load_basal_plan(self):
        try:
            patient = self.users.get_patient_record()
        except TypeError: # raised when no patient
            return None
        if patient is None or not patient.IBAIR or not patient.BAIDT:
            return None
        return float(patient.IBAIR), str(patient.BAIDT)

    def save_schedule(self, units, due):
        self.users.save_basal_schedule(units, as_utc(due).isoformat())

    def load_schedule(self) -> BasalSchedule | None:
        row = self.users.load_basal_schedule()
        return None if row is None else BasalSchedule(float(row[0]), as_utc(datetime.fromisoformat(row[1])))

    def advance_schedule(self, due):
        self.users.advance_basal_schedule(as_utc(due).isoformat())

