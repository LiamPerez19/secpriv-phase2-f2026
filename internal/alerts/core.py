"""
Alert: detect and store alerts

AlertService: alert rules. Everything it stores or loads goes through the store
(dosing.DatabaseStore), so this module never touches the database directly.
AlertingEngine: hooks the rule with the dosing Engine
"""

from dataclasses import dataclass
from datetime import datetime

from config import DEFAULT_THRESHOLDS, HIGH, LOW
from dosing.engine import Engine
from dosing.models import Actor, Role
from dosing.time_utils import as_utc

# alert data types and the threshold rule ----------------------------
@dataclass(frozen=True)
class Alert:
    kind: str  # HIGH or LOW
    glucose: float
    at: datetime

    @property
    def label(self) -> str:
        return "HIGH" if self.kind == HIGH else "LOW"

# classify alert based on glucose value and thresholds
def classify(value: float, low: float, high: float) -> str | None:
    if value < low:
        return LOW
    if value > high:
        return HIGH
    return None


# ALERTSERVICE !!!!!! ------------------------------------------------------

# store is a dosing.DatabaseStore (or anything with the same alert methods)
class AlertService:
    def __init__(self, store):
        self._store = store

    # getting thresholds from patient record
    def thresholds(self) -> tuple[float, float] | None:
        return self._store.load_thresholds()

    # adding alert to database
    def add(self, alert: Alert) -> None:
        self._store.insert_alert(alert.kind, alert.glucose, alert.at)

    # getting next log number
    def next_log_number(self) -> int:
        return self._store.next_log_number()

    # get logs bw two log numbers
    def logs_between(self, first: int, last: int) -> list:
        return self._store.logs_between(first, last)

    # get all alerts; new first
    def all_alerts(self) -> list[Alert]:
        rows = sorted(self._store.load_alerts(), key=lambda row: (row[0], row[1]), reverse=True)
        return [Alert(kind, glucose, at) for at, _, kind, glucose in rows]

    # decide whether value leads to alert
    # only alert if prev didnt alert and current needs alert
    # return none means no need for alert
    def evaluate(self, value: float, at, previous_value: float | None) -> Alert | None:
        low, high = self.thresholds() or DEFAULT_THRESHOLDS

        # if value in range, returns none
        kind = classify(value, low, high)
        if kind is None:
            return None

        # if previous value in same range, returns none
        if previous_value is not None and classify(previous_value, low, high) == kind:
            return None

        # alert needed    
        alert = Alert(kind, float(value), as_utc(at))
        self.add(alert)
        return alert

    # read alert (only for patient, caretaker, and clinician)
    def read_alerts(self, actor: Actor) -> list[Alert]:
        # wrong role
        if not actor.id or actor.role not in (Role.CLINICIAN, Role.PATIENT, Role.CARETAKER):
            raise ValueError("authenticated actor required")

        return self.all_alerts()


# AlertingEngine: the dosing Engine plus alert detection
# maybe move to dosing...
_UNSET = object()

class AlertingEngine(Engine):
    def __init__(self, store, clock=None, alerts: AlertService | None = None):
        super().__init__(store, clock)
        self.alerts = alerts or AlertService(store)
        self._previous = _UNSET

    # for new sim day, reset previous
    def reset_previous(self) -> None:
        with self._lock:
            self._previous = None

    # record glucose and check for alert
    def record_glucose(self, actor: Actor, glucose: float, at) -> None:
        with self._lock:

            # set prev reading
            if self._previous is _UNSET:
                latest = self._store.latest_glucose()
                # first reading
                self._previous = None if latest is None else latest.value
            
            super().record_glucose(actor, glucose, at)  # error means below wont run

            # check for alert
            self.alerts.evaluate(glucose, at, self._previous)
            self._previous = glucose

    def read_alerts(self, actor: Actor) -> list[Alert]:
        with self._lock:
            return self.alerts.read_alerts(actor)
