"""Clinician tasks (spec section 5.5, "Clinicians must be able to").

- create a patient account (full name, DOB, unique patient ID, initial basal and bolus rates)
- view logs of all insulin deliveries and glucose readings (optionally by date)
- set dosage limits, safety thresholds and alert conditions
- adjust insulin delivery parameters
- set alert defaults for low and high blood sugar events

Security notes:
- Every public method re-checks that the session is a clinician *inside* the
  operation, not just in the menu (OWASP A01, deny by default).
- All input is validated before use (validation.py); database access goes
  through the parameterized helpers in internal.database (OWASP A05).
- Every change and every view of patient data is written to the
  HealthSafetyLog / AuthenticationLog with the clinician's username and a
  timestamp (OWASP A09). PINs/passwords are hashed and never logged.
"""

from datetime import datetime, timezone
from importlib import import_module
from typing import Callable

from config import DEFAULT_THRESHOLDS
from dosing.models import Role
from dosing.time_utils import as_utc
from internal.database.log_writer import next_log_number, write_safety_log
from internal.auth import Action, Forbidden, Session, authorize
from internal.database.classes import Log, Patient

from . import validation as v
from .credentials import hash_secret
from .errors import NoPatient, PatientExists, ValidationError

# Log types shown by "view logs": bolus, basal deliveries and glucose readings.
DELIVERY_AND_GLUCOSE = ("BOID", "BAID", "GR")
DEFAULT_BASAL_TIME = "08:00:00"
VIEW_PATIENT_DATA = "VPD"


def require_clinician(session: Session, action: Action) -> str:
    """Deny unless `session` is a live clinician session allowed to do `action`.

    Returns the clinician's username for audit logging.
    """
    if session is None:
        raise Forbidden("login required")
    session.check()                 # raises SessionExpired when idle/logged out
    authorize(session, action)      # central permission matrix (internal.auth)
    # Defense in depth: never rely only on the matrix for clinician-only actions.
    if session.role != Role.CLINICIAN or not session.user_id:
        raise Forbidden("clinician login required")
    return session.user_id


class ClinicianService:
    def __init__(
        self,
        users=None,
        logs=None,
        clock: Callable[[], datetime] | None = None,
        hasher: Callable[[str], str] = hash_secret,
        next_safety_number: Callable[[], int] | None = None,
        next_auth_number: Callable[[], int] | None = None,
    ):
        # users / logs default to the real database modules; tests pass fakes.
        self._users = users if users is not None else import_module(
            "internal.database.users_interaction")
        self._logs = logs if logs is not None else import_module(
            "internal.database.logs_interaction")
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._hasher = hasher
        self._next_safety = next_safety_number or next_log_number
        self._next_auth = next_auth_number or self._logs.next_authentication_log_number

    # ---- helpers --------------------------------------------------------
    def _now(self) -> datetime:
        return as_utc(self._clock())

    def _stamp(self) -> tuple[str, str]:
        now = self._now()
        return now.date().isoformat(), now.time().isoformat(timespec="microseconds")

    def _patient(self) -> Patient:
        try:
            patient = self._users.get_patient_record()
        except TypeError:  # the DB helper subscripts None when no patient row exists
            patient = None
        if patient is None:
            raise NoPatient("no patient account exists yet - create one first")
        return patient

    def _psl(self, clinician: str, name: str, value) -> None:
        date, time = self._stamp()
        write_safety_log(
            self._logs.add_PSL_log,
            lambda n: Log(date, time, n, "PSL", clinician, Role.CLINICIAN.value,
                          safetyLimit=name, newLimitVal=value),
            self._next_safety,
        )

    @staticmethod
    def _values(patient: Patient) -> dict:
        return {
            v.IBAIR: float(patient.IBAIR), v.IBOIR: float(patient.IBOIR),
            v.BADL: float(patient.BADL), v.BODL: float(patient.BODL),
            v.LBSAT: float(patient.LBSAT), v.HBSAT: float(patient.HBSAT),
        }

    # ---- create patient -------------------------------------------------
    def create_patient(
        self,
        session: Session,
        *,
        first_name: str,
        middle_name: str = "",
        last_name: str,
        dob: str,
        patient_id,
        basal_rate,
        bolus_rate,
        secret: str,
    ) -> Patient:
        """Create the (single) patient account for this device.

        Initial dosage limits default to the prescribed rates and alert
        thresholds default to 70/180 mg/dL; the clinician can change both later.
        """
        clinician = require_clinician(session, Action.CREATE_PATIENT)

        first = v.name_part(first_name, "first name")
        middle = v.name_part(middle_name, "middle name", required=False)
        last = v.name_part(last_name, "last name")
        birthday = v.date_of_birth(dob, self._now().date())
        user_id = v.patient_id(patient_id)
        basal = v.limit_value(v.IBAIR, basal_rate)
        bolus = v.limit_value(v.IBOIR, bolus_rate)
        plain, is_password = v.secret(secret)
        low, high = DEFAULT_THRESHOLDS

        values = {v.IBAIR: basal, v.IBOIR: bolus, v.BADL: basal, v.BODL: bolus,
                  v.LBSAT: low, v.HBSAT: high}
        v.check_consistency(values)

        if self._users.patient_exists():
            raise PatientExists("this device already has a patient account")

        patient = Patient(
            user_id, first, middle, last, birthday,
            basal, bolus, basal, bolus, low, high, DEFAULT_BASAL_TIME,
            self._hasher(plain), is_password,
            "", "", "",  # emergency contact is set separately (extra feature)
        )
        self._users.add_patient(patient)

        date, time = self._stamp()
        write_safety_log(
            self._logs.add_PRC_log,
            lambda n: Log(date, time, n, "PRC", clinician, Role.CLINICIAN.value),
            self._next_auth,
        )
        for name, value in values.items():  # record the initial prescription
            self._psl(clinician, name, value)
        return patient

    # ---- read current settings ------------------------------------------
    def current_settings(self, session: Session) -> dict:
        """Current rates, limits and thresholds keyed by limit name."""
        require_clinician(session, Action.SET_LIMITS)
        return self._values(self._patient())

    # ---- set limits / adjust delivery parameters -------------------------
    _SETTERS = {
        v.IBAIR: "set_patient_IBAIR", v.IBOIR: "set_patient_IBOIR",
        v.BADL: "set_patient_BADL", v.BODL: "set_patient_BODL",
        v.LBSAT: "set_patient_LBSAT", v.HBSAT: "set_patient_HBSAT",
    }

    def set_limit(self, session: Session, name: str, value) -> tuple[float, float]:
        """Change one rate/limit/threshold. Returns (old value, new value)."""
        return self.set_limits(session, {name: value})[name]

    def set_limits(self, session: Session, changes: dict) -> dict:
        """Change several settings at once; all are validated together first.

        Returns {name: (old, new)} for the values that actually changed.
        """
        clinician = require_clinician(session, Action.SET_LIMITS)
        if not changes:
            raise ValidationError("no settings to change")
        for name in changes:
            if name not in self._SETTERS:
                raise ValidationError(f"unknown setting {name!r}")

        current = self._values(self._patient())
        proposed = dict(current)
        for name, raw in changes.items():
            proposed[name] = v.limit_value(name, raw)
        v.check_consistency(proposed)  # nothing is written unless all rules pass

        changed = {}
        for name in changes:
            old, new = current[name], proposed[name]
            if old == new:
                continue
            getattr(self._users, self._SETTERS[name])(new)
            self._psl(clinician, name, new)
            changed[name] = (old, new)
        return changed

    def set_alert_thresholds(self, session: Session, low, high) -> dict:
        """Set the low/high blood sugar alert defaults together."""
        return self.set_limits(session, {v.LBSAT: low, v.HBSAT: high})

    # ---- view logs ------------------------------------------------------
    def view_logs(self, session: Session, date: str | None = None,
                  kinds: tuple[str, ...] = DELIVERY_AND_GLUCOSE) -> list[Log]:
        """Insulin deliveries and glucose readings, oldest first.

        `date` (YYYY-MM-DD) filters to a single day. The view itself is logged
        as a VPD event so access to patient data is auditable.
        """
        clinician = require_clinician(session, Action.VIEW_HISTORY)
        if date:
            date = v.log_date(date)
            rows = [log for log in self._logs.get_logs_by_date("safety", date)
                    if log.logType in kinds]
        else:
            rows = [log for kind in kinds
                    for log in (self._logs.get_logs_by_type("safety", kind) or [])]
        rows.sort(key=lambda log: (str(log.date), str(log.time), int(log.logNumber)))
        self._psl(clinician, VIEW_PATIENT_DATA, None)
        return rows
