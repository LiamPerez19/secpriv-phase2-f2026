"""What each menu item does.

Uses the dosing engine, or internal.auth.accounts for account and log data. Nothing here
talks to the database directly.
"""

import re
from datetime import datetime, timedelta, timezone

from config import DEFAULT_THRESHOLDS
from dosing.models import REFUSAL_REASONS, Role
from internal.auth import accounts
from internal.clinician import ValidationError, validation as v

from .graph import chart_size, charts
from .ui import masked_input

# regex for time
_TIME = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?$")


# helper functions

class Cancelled(Exception):
    """User left a prompt blank."""


def _ask(input_fn, out, prompt, cast=str, check=None, error="Invalid value."):
    """Prompt until the value parses (and passes `check`); blank cancels."""
    while True:
        raw = input_fn(f"{prompt} (blank to cancel): ").strip()
        if not raw:
            raise Cancelled
        try:
            value = cast(raw)
            if check is None or check(value):
                return value
        except ValueError:
            pass
        out(error)


def _positive(x):
    return x == x and x not in (float("inf"),) and x > 0


def _ask_valid(input_fn, out, prompt, check, required=True):
    """Prompt until `check(text)` accepts the value. `check` is one of the validators in
    internal.clinician.validation: it returns the cleaned value, or raises ValidationError with a
    plain message. A blank answer cancels, or gives "" when the field is optional."""
    while True:
        raw = input_fn(f"{prompt} (blank to cancel): " if required else f"{prompt} (optional): ").strip()
        if not raw:
            if required:
                raise Cancelled
            return ""
        try:
            return check(raw)
        except ValidationError as err:
            out(f"Error: {err}.")


def _secret(input_fn, out, prompt):
    """A PIN (4-8 digits) or a password (8+ characters), typed twice. Returns what to store."""
    reader = masked_input if input_fn is input else (lambda p: input_fn(p))
    while True:
        first = reader(f"{prompt}: ")
        if not first:
            raise Cancelled
        try:
            first, _ = v.secret(first)
        except ValidationError as err:
            out(f"Error: {err}.")
            continue
        if reader("Confirm: ") == first:
            return first
        out("Entries did not match.")


# ---- read-only views ------------------------------------------------------

def view_glucose(session, ctx, input_fn, out):
    reading = ctx.engine.read_glucose(session.actor)
    out("No glucose readings yet." if reading is None
        else f"Latest glucose: {reading.value:g} mg/dL at {reading.at:%Y-%m-%d %H:%M} UTC")


def view_settings(session, ctx, input_fn, out):
    patient = accounts.get_patient()
    if patient is None:
        out("No patient account has been created yet.")
        return
    out(f"Patient: {patient.firstName} {patient.lastName} (ID {patient.userID})")
    out(f"Basal insulin rate: {patient.IBAIR} units    Basal dose time: {patient.BAIDT or 'not set'}")
    out(f"Bolus insulin rate: {patient.IBOIR} units")
    if session.role == Role.CLINICIAN:
        out(f"Dose limits: bolus {patient.BODL} / basal {patient.BADL} units")
        out(f"Alert thresholds: low {patient.LBSAT} / high {patient.HBSAT} mg/dL")


def view_history(session, ctx, input_fn, out):
    deliveries = ctx.engine.read_deliveries(session.actor)
    out(f"Insulin deliveries ({len(deliveries)}):")
    for d in deliveries:
        out(f"  {d.at:%Y-%m-%d %H:%M}  {d.kind:<5} {d.units:g} units  by {d.role.value}"
            + (f" ({d.actor_id})" if d.actor_id else ""))
    readings = accounts.glucose_readings()
    out(f"Glucose readings ({len(readings)}), most recent 20:")
    for log in sorted(readings, key=lambda l: (l.date, l.time), reverse=True)[:20]:
        out(f"  {log.date} {log.time[:5]}  {log.glucoseReading} mg/dL")


def view_graph(session, ctx, input_fn, out):
    """Glucose readings and insulin doses over the last 24 hours of stored data."""
    readings = accounts.glucose_points()
    doses = [(d.at, d.units, d.kind) for d in ctx.engine.read_deliveries(session.actor)]
    times = [at for at, _ in readings] + [at for at, _, _ in doses]
    if not times:
        out("No glucose readings or insulin doses yet.")
        return
    end = max(times)
    start = max(end - timedelta(hours=24), min(times))
    low, high = ctx.engine.alerts.thresholds() or DEFAULT_THRESHOLDS
    out(f"Glucose and insulin doses, {start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC")
    for line in charts(readings, doses, start, end, low, high, *chart_size()):
        out(line)


_AUTH_EVENTS = {
    "SLI": "logged in", "SLO": "logged out", "PWC": "password/PIN changed",
    "UNC": "username changed", "PRC": "patient created", "CRC": "clinician created",
    "LFL": "FAILED login", "LLO": "login blocked (locked out)",
    "CTC": "caretaker created", "UNL": "lockout cleared by a clinician", "RSP": "patient PIN reset",
    "RSC": "caretaker PIN reset", "CRR": "clinician removed", "KRR": "caretaker removed", "VAL": "audit log viewed",
}
_SAFETY_EVENTS = {
    "BOID": "bolus given", "BAID": "basal given", "GR": "glucose reading", "PSL": "setting changed",
    "HBSA": "high glucose alert", "LBSA": "low glucose alert", "ECN": "emergency contact notified",
    "BSUS": "basal suspended", "BRES": "basal resumed", "BOIR": "bolus REFUSED", "BAIR": "basal REFUSED",
    "SIMS": "simulation STARTED", "SIME": "simulation stopped",
}


def _safety_detail(log) -> str:
    if log.logType in ("BOIR", "BAIR"):  # asked for, not delivered
        glucose = f", glucose {log.glucoseReading} mg/dL" if log.glucoseReading not in (None, "") else ""
        why = REFUSAL_REASONS.get(log.safetyLimit, log.safetyLimit)
        return f"asked for {log.insulinAmount} units{glucose} - refused: {why}"
    if log.logType in ("SIMS", "SIME"):  # mode, then the data profile that was fed
        return f"{log.safetyLimit}: {log.newLimitVal}"
    return next((f"{k}={v}" for k, v in (("units", log.insulinAmount),
                                         ("glucose", log.glucoseReading),
                                         (log.safetyLimit, log.newLimitVal))
                 if v not in (None, "")), "")


def view_audit_log(session, ctx, input_fn, out):
    accounts.log_auth_event("VAL", session.user_id, session.role.value)  # who looked at the audit log
    auth_logs, safety_logs = accounts.audit_logs()
    out("Authentication events:")
    for log in auth_logs:
        who = log.initiatingClinicianUserName or log.initiatingUserRole
        what = _AUTH_EVENTS.get(log.logType, "")
        out(f"  #{log.logNumber} {log.date} {log.time[:8]}  {log.logType}  {what}  {who} ({log.initiatingUserRole})")
    out("Health & safety events:")
    for log in safety_logs:
        who = log.initiatingClinicianUserName or log.initiatingUserRole or "system"
        what = _SAFETY_EVENTS.get(log.logType, "")
        out(f"  #{log.logNumber} {log.date} {log.time[:8]}  {log.logType:<4} {what}  {_safety_detail(log)}  by {who}")


# ---- patient / caretaker --------------------------------------------------

def request_bolus(session, ctx, input_fn, out):
    try:
        units = _ask(input_fn, out, "Bolus units", float, _positive, "Enter a positive number.")
    except Cancelled:
        return
    try:
        ctx.engine.bolus(session.actor, units)
    except ValueError as err:  
        out(f"Bolus refused: {err}")
    else:
        out(f"Bolus of {units:g} units delivered.")


def set_basal_time(session, ctx, input_fn, out):
    try:
        value = _ask(input_fn, out, "New basal dose time (HH:MM)", str,
                     lambda v: _TIME.match(v) is not None, "Use 24-hour HH:MM, e.g. 07:30.")
    except Cancelled:
        return
    value = value if value.count(":") == 2 else value + ":00"
    patient = accounts.get_patient()
    if patient is None:
        out("No patient account has been created yet.")
        return
    now = ctx.clock()
    hour, minute, second = map(int, value.split(":"))
    due = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
    if due <= now:
        due += timedelta(days=1)
    ctx.engine.schedule_basal(session.actor, float(patient.IBAIR), due)
    out(f"Basal dose of {patient.IBAIR:g} units scheduled for {due:%Y-%m-%d %H:%M:%S} UTC.")


# ---- clinician ------------------------------------------------------------

def create_patient(session, ctx, input_fn, out):
    if accounts.get_patient() is not None:
        out("This device already has a patient account (one patient per device).")
        return
    today = datetime.now(timezone.utc).date()
    try:
        # every value goes through the same validators the clinician service uses: names are
        # letters only, the date is a real past date, and doses must be inside the hard bounds
        first = _ask_valid(input_fn, out, "First name", lambda t: v.name_part(t, "first name"))
        middle = _ask_valid(input_fn, out, "Middle name", lambda t: v.name_part(t, "middle name"),
                            required=False)
        last = _ask_valid(input_fn, out, "Last name", lambda t: v.name_part(t, "last name"))
        dob = _ask_valid(input_fn, out, "Date of birth (YYYY-MM-DD)", lambda t: v.date_of_birth(t, today))
        basal = _ask_valid(input_fn, out, "Initial basal insulin rate (units)",
                           lambda t: v.limit_value(v.IBAIR, t))
        bolus = _ask_valid(input_fn, out, "Initial bolus insulin rate (units)",
                           lambda t: v.limit_value(v.IBOIR, t))
        max_basal = _ask_valid(input_fn, out, "Max basal dose (units)", lambda t: v.limit_value(v.BADL, t))
        max_bolus = _ask_valid(input_fn, out, "Max bolus dose (units)", lambda t: v.limit_value(v.BODL, t))
        try:  # a rate above its own maximum can never be given, so catch it before asking for a PIN
            low, high = DEFAULT_THRESHOLDS
            v.check_consistency({v.IBAIR: basal, v.IBOIR: bolus, v.BADL: max_basal, v.BODL: max_bolus,
                                 v.LBSAT: low, v.HBSAT: high})
        except ValidationError as err:
            out(f"Error: {err}. Nothing was created; please start again.")
            return
        secret = _secret(input_fn, out, "Initial patient PIN (4-8 digits) or password (8+ characters)")
    except Cancelled:
        out("Cancelled.")
        return
    try:
        user_id = accounts.add_patient(first, middle, last, dob, basal, bolus,
                                       max_basal, max_bolus, secret)  # ID: next largest
    except accounts.IdTaken:
        out("That ID was just taken by another account. Please try again.")
        return
    accounts.log_auth_event("PRC", session.user_id, session.role.value)
    out(f"Patient account created. Patient ID: {user_id}")
    out(f"Daily basal insulin will be given at {accounts.DEFAULT_BASAL_TIME[:5]}. "
        "The patient can change this time later with 'Set basal dose time'.")


def create_caretaker(session, ctx, input_fn, out):
    if accounts.caretaker_hash() is not None:
        out("This device already has a caretaker account (one caretaker per device).")
        return
    try:
        secret = _secret(input_fn, out, "Caretaker PIN (4-8 digits) or password (8+ characters)")
    except Cancelled:
        out("Cancelled.")
        return
    accounts.add_caretaker(secret)
    accounts.log_auth_event("CTC", session.user_id, session.role.value)
    out("Caretaker account created.")


def set_limits(session, ctx, input_fn, out):
    patient = accounts.get_patient()
    if patient is None:
        out("No patient account has been created yet.")
        return
    from internal.clinician import ClinicianService, ClinicianError
    service = ClinicianService(clock=ctx.clock)
    out(f"Current: max bolus {patient.BODL}, max basal {patient.BADL}, "
        f"alert low {patient.LBSAT}, alert high {patient.HBSAT}")
    try:
        changes = {
            "BODL": _ask(input_fn, out, "Max bolus dose (units)"),
            "BADL": _ask(input_fn, out, "Max basal dose (units)"),
            "LBSAT": _ask(input_fn, out, "Low glucose alert threshold (mg/dL)"),
            "HBSAT": _ask(input_fn, out, "High glucose alert threshold (mg/dL)"),
        }
        service.set_limits(session, changes)
    except Cancelled:
        out("Cancelled.")
        return
    except ClinicianError as err:
        out(f"Invalid limits: {err}")
        return
    out("Limits updated.")
