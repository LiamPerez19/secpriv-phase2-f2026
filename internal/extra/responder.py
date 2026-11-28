"""Extra feature: emergency-contact notification + suspend-on-low.

Called once per CGM reading (see engine.SafetyEngine):

1. Suspend-on-low. When glucose drops below the patient's low threshold
   (LBSAT), automatic basal delivery is suspended. It resumes only once glucose
   has recovered to LBSAT + RESUME_MARGIN, so a reading hovering around the
   threshold does not flip the pump on and off every minute.

2. Emergency-contact notification. When glucose *enters* the high or low
   range, the patient's emergency contact is called/texted. Repeats are
   suppressed: no second notification for the same kind of event within
   COOLDOWN, even if glucose bounces across the threshold.

Every suspend, resume, notification attempt, contact change and toggle change
is written to the HealthSafetyLog (ECN / BSUS / BRES / PSL) -- OWASP A09.
The contact's phone number is never written to the logs.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib import import_module
from typing import Callable

from config import DEFAULT_THRESHOLDS, HIGH, LOW
from dosing.models import Role
from dosing.time_utils import as_utc
from internal.alerts.core import classify
from internal.database.log_writer import next_log_number, write_safety_log
from internal.auth import Action, Session
from internal.clinician.errors import NoPatient
from internal.clinician.service import require_clinician
from internal.database.classes import Log

from .contact import EmergencyContact, contact_from_patient, validate_contact
from .notifier import Notifier, SimulatedNotifier

COOLDOWN = timedelta(minutes=30)
RESUME_MARGIN = 10.0  # mg/dL above LBSAT before basal resumes

# PSL safetyLimitChanged codes for this feature (VARCHAR(5))
CONTACT_CHANGED = "EMCON"
NOTIFY_TOGGLE = "ECNEN"
SUSPEND_TOGGLE = "SOLEN"


@dataclass(frozen=True)
class SafetyStatus:
    """What patients/caretakers see in the CLI banner."""
    notify_enabled: bool
    suspend_enabled: bool
    suspended: bool
    suspended_since: datetime | None
    suspended_glucose: float | None
    contact_configured: bool
    last_notified: datetime | None
    last_notified_kind: str | None
    last_notify_ok: bool | None


class EmergencyResponder:
    def __init__(
        self,
        users=None,
        logs=None,
        notifier: Notifier | None = None,
        thresholds: Callable[[], tuple[float, float] | None] | None = None,
        next_number: Callable[[], int] | None = None,
        cooldown: timedelta = COOLDOWN,
        resume_margin: float = RESUME_MARGIN,
        clock: Callable[[], datetime] | None = None,
    ):
        self._users = users if users is not None else import_module(
            "internal.database.users_interaction")
        self._logs = logs if logs is not None else import_module(
            "internal.database.logs_interaction")
        self._notifier = notifier or SimulatedNotifier()
        self._thresholds = thresholds or self._patient_thresholds
        self._next_number = next_number or next_log_number
        self._cooldown = cooldown
        self._margin = resume_margin
        self._clock = clock or (lambda: datetime.now(timezone.utc))

        # Both behaviours are on by default (safe default); a clinician can turn them off.
        self.notify_enabled = True
        self.suspend_enabled = True

        self.suspended = False
        self.suspended_since: datetime | None = None
        self.suspended_glucose: float | None = None
        self._previous_kind: str | None = None
        self._last_sent: dict[str, datetime] = {}
        self._last_kind: str | None = None
        self._last_ok: bool | None = None

    # ---- data access -----------------------------------------------------
    def _patient(self):
        try:
            return self._users.get_patient_record()
        except TypeError:  # no patient row yet
            return None

    def _patient_thresholds(self) -> tuple[float, float] | None:
        patient = self._patient()
        if patient is None or patient.LBSAT in (None, "") or patient.HBSAT in (None, ""):
            return None
        return float(patient.LBSAT), float(patient.HBSAT)

    def contact(self) -> EmergencyContact | None:
        return contact_from_patient(self._patient())

    def _log(self, kind: str, at: datetime, glucose: float) -> None:
        at = as_utc(at)
        date, time = at.date().isoformat(), at.time().isoformat(timespec="microseconds")
        write_safety_log(
            getattr(self._logs, f"add_{kind}_log"),
            lambda n: Log(date, time, n, kind, "", "system", glucoseReading=glucose),
            self._next_number,
        )

    def _psl(self, clinician: str, name: str, value) -> None:
        now = as_utc(self._clock())
        date, time = now.date().isoformat(), now.time().isoformat(timespec="microseconds")
        write_safety_log(
            self._logs.add_PSL_log,
            lambda n: Log(date, time, n, "PSL", clinician, Role.CLINICIAN.value,
                          safetyLimit=name, newLimitVal=value),
            self._next_number,
        )

    # ---- clinician configuration -----------------------------------------
    def set_contact(self, session: Session, name: str, phone: str, relation: str) -> EmergencyContact:
        """Clinician-only: set the patient's emergency contact."""
        clinician = require_clinician(session, Action.SET_EMERGENCY_CONTACT)
        contact = validate_contact(name, phone, relation)
        if self._patient() is None:
            raise NoPatient("no patient account exists yet - create one first")
        self._users.set_patient_emergency_contact(contact.name, contact.phone, contact.relation)
        self._psl(clinician, CONTACT_CHANGED, None)  # the number itself is not logged
        return contact

    def set_enabled(self, session: Session, *, notify: bool | None = None,
                    suspend: bool | None = None) -> None:
        """Clinician-only: turn notification and/or suspend-on-low on or off."""
        clinician = require_clinician(session, Action.SET_LIMITS)
        if notify is not None and notify != self.notify_enabled:
            self.notify_enabled = bool(notify)
            self._psl(clinician, NOTIFY_TOGGLE, int(self.notify_enabled))
        if suspend is not None and suspend != self.suspend_enabled:
            self.suspend_enabled = bool(suspend)
            self._psl(clinician, SUSPEND_TOGGLE, int(self.suspend_enabled))
            if not self.suspend_enabled and self.suspended:
                self._resume(as_utc(self._clock()), self.suspended_glucose or 0.0)

    # ---- per-reading logic -----------------------------------------------
    def observe(self, glucose: float, at: datetime) -> list[str]:
        """Process one validated CGM reading. Returns a list of event codes for display."""
        at = as_utc(at)
        low, high = self._thresholds() or DEFAULT_THRESHOLDS
        kind = classify(glucose, low, high)
        events = []

        if self.suspend_enabled:
            if not self.suspended and glucose < low:
                self.suspended = True
                self.suspended_since = at
                self.suspended_glucose = float(glucose)
                self._log("BSUS", at, glucose)
                events.append("BSUS")
            elif self.suspended and glucose >= low + self._margin:
                self._resume(at, glucose)
                events.append("BRES")

        entering = kind is not None and kind != self._previous_kind
        if self.notify_enabled and entering and self._cooled_down(kind, at):
            self._notify(kind, glucose, at, low, high)
            events.append("ECN")

        self._previous_kind = kind
        return events

    def _resume(self, at: datetime, glucose: float) -> None:
        self.suspended = False
        self.suspended_since = None
        self.suspended_glucose = None
        self._log("BRES", at, glucose)

    def _cooled_down(self, kind: str, at: datetime) -> bool:
        last = self._last_sent.get(kind)
        return last is None or at - last >= self._cooldown

    def _notify(self, kind: str, glucose: float, at: datetime, low: float, high: float) -> None:
        contact = self.contact()
        self._last_sent[kind] = at   # counts as an attempt even if it fails (no retry storm)
        self._last_kind = kind
        if contact is None:
            self._last_ok = False
            self._log("ECN", at, glucose)  # attempt is still recorded
            return
        if kind == LOW:
            message = (f"LOW blood sugar alert: {glucose:g} mg/dL (below {low:g}). "
                       "Basal insulin has been suspended. Please check on the patient.")
        else:
            message = (f"HIGH blood sugar alert: {glucose:g} mg/dL (above {high:g}). "
                       "Please check on the patient.")
        try:
            self._last_ok = bool(self._notifier.notify(contact, message, at))
        except Exception:  # a failed notifier must never stop insulin safety logic
            self._last_ok = False
        self._log("ECN", at, glucose)

    def status(self) -> SafetyStatus:
        return SafetyStatus(
            notify_enabled=self.notify_enabled,
            suspend_enabled=self.suspend_enabled,
            suspended=self.suspended,
            suspended_since=self.suspended_since,
            suspended_glucose=self.suspended_glucose,
            contact_configured=self.contact() is not None,
            last_notified=self._last_sent.get(self._last_kind) if self._last_kind else None,
            last_notified_kind=self._last_kind,
            last_notify_ok=self._last_ok,
        )

    def reset(self) -> None:
        """Forget transient state (new simulation day). Suspension is kept for safety."""
        self._previous_kind = None
        self._last_sent.clear()


__all__ = ["COOLDOWN", "EmergencyResponder", "HIGH", "LOW", "RESUME_MARGIN", "SafetyStatus"]
