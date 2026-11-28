"""Clinician menu screens (Alex): create patient, limits/thresholds, history,
emergency contact & suspend-on-low settings.

Each screen takes input_fn/out (and secret_fn for PINs) so it can be driven by
tests. Errors are shown as one plain sentence -- never a stack trace or SQL
(OWASP A05/A10). Authorization is enforced again inside the services, so these
screens are not the only line of defense (OWASP A01).
"""


from internal.auth import AuthError
from internal.clinician import DESCRIPTIONS, LIMIT_NAMES, ClinicianError
from internal.extra.status import settings_lines

from .ui import masked_input

_LOG_NAMES = {"BOID": "Bolus", "BAID": "Basal", "GR": "Glucose"}


def _fail(out, error) -> None:
    out(f"Error: {error}")


# ---- Create patient --------------------------------------------------------
def create_patient_menu(session, service, input_fn=input, out=print,
                        secret_fn=masked_input) -> bool:
    out("== Create patient account ==")
    fields = {
        "first_name": input_fn("First name: "),
        "middle_name": input_fn("Middle name (optional): "),
        "last_name": input_fn("Last name: "),
        "dob": input_fn("Date of birth (YYYY-MM-DD): "),
        "patient_id": input_fn("Unique patient ID (number): "),
        "basal_rate": input_fn("Initial basal insulin rate (units/day): "),
        "bolus_rate": input_fn("Initial bolus insulin rate (units/meal): "),
    }
    secret = secret_fn("Patient PIN (4-8 digits) or password (8+ chars): ")
    if secret != secret_fn("Repeat PIN/password: "):
        out("Error: PIN/password entries do not match. Patient not created.")
        return False
    try:
        patient = service.create_patient(session, secret=secret, **fields)
    except (ClinicianError, AuthError) as error:
        _fail(out, error)
        return False
    out(f"Patient {patient.firstName} {patient.lastName} (ID {patient.userID}) created.")
    out(f"Dosage limits start at the prescribed rates; alert thresholds "
        f"{patient.LBSAT:g}/{patient.HBSAT:g} mg/dL. Use 'Set dosage limits' to adjust.")
    return True


# ---- Limits, thresholds, delivery parameters -------------------------------
def limits_menu(session, service, input_fn=input, out=print) -> bool:
    try:
        current = service.current_settings(session)
    except (ClinicianError, AuthError) as error:
        _fail(out, error)
        return False

    out("== Dosage limits, delivery parameters and alert thresholds ==")
    for number, name in enumerate(LIMIT_NAMES, start=1):
        out(f"{number}) {DESCRIPTIONS[name]:<40} {current[name]:g}")
    out("a) Set low AND high alert thresholds together")
    choice = input_fn("Change which (blank to cancel) > ").strip().lower()
    if not choice:
        return False

    if choice == "a":
        changes = {"LBSAT": input_fn("New low threshold (mg/dL): "),
                   "HBSAT": input_fn("New high threshold (mg/dL): ")}
    elif choice.isdigit() and 1 <= int(choice) <= len(LIMIT_NAMES):
        name = LIMIT_NAMES[int(choice) - 1]
        changes = {name: input_fn(f"New {DESCRIPTIONS[name]}: ")}
    else:
        out("Unknown choice.")
        return False

    try:
        changed = service.set_limits(session, changes)
    except (ClinicianError, AuthError) as error:
        _fail(out, error)
        return False
    if not changed:
        out("No change.")
    for name, (old, new) in changed.items():
        out(f"{DESCRIPTIONS[name]}: {old:g} -> {new:g}")
    return bool(changed)


# ---- Delivery & glucose history -------------------------------------------
def format_log(log) -> str:
    kind = _LOG_NAMES.get(log.logType, log.logType)
    when = f"{log.date} {str(log.time)[:8]}"
    if log.logType == "GR":
        detail = f"{float(log.glucoseReading):g} mg/dL"
    else:
        who = log.initiatingClinicianUserName or log.initiatingUserRole or "system"
        detail = f"{float(log.insulinAmount):g} units  (by {who})"
    return f"#{log.logNumber:<5} {when}  {kind:<8} {detail}"


def history_menu(session, service, input_fn=input, out=print) -> int:
    date = input_fn("Date (YYYY-MM-DD, blank for all): ").strip() or None
    try:
        rows = service.view_logs(session, date)
    except (ClinicianError, AuthError) as error:
        _fail(out, error)
        return 0
    out(f"== Insulin deliveries and glucose readings{' on ' + date if date else ''} ({len(rows)}) ==")
    for log in rows:
        out(format_log(log))
    if not rows:
        out("No records.")
    return len(rows)


# ---- Emergency contact & suspend-on-low ------------------------------------
def emergency_menu(session, responder, input_fn=input, out=print) -> bool:
    if responder is None:
        out("Emergency-contact feature is not running in this session.")
        return False
    out("== Emergency contact & low-glucose safety ==")
    for line in settings_lines(responder.status(), responder.contact()):
        out(line)
    out("1) Set emergency contact")
    out("2) Turn contact notification " + ("OFF" if responder.notify_enabled else "ON"))
    out("3) Turn suspend-basal-on-low " + ("OFF" if responder.suspend_enabled else "ON"))
    choice = input_fn("Choose (blank to cancel) > ").strip()
    try:
        if choice == "1":
            contact = responder.set_contact(
                session,
                input_fn("Contact name: "),
                input_fn("Contact phone: "),
                input_fn("Relation to patient: "),
            )
            out(f"Emergency contact set: {contact.name} ({contact.relation}) {contact.masked_phone}")
        elif choice == "2":
            responder.set_enabled(session, notify=not responder.notify_enabled)
            out(f"Contact notification {'ON' if responder.notify_enabled else 'OFF'}.")
        elif choice == "3":
            responder.set_enabled(session, suspend=not responder.suspend_enabled)
            out(f"Suspend-basal-on-low {'ON' if responder.suspend_enabled else 'OFF'}.")
        elif choice:
            out("Unknown choice.")
            return False
        else:
            return False
    except (ClinicianError, AuthError) as error:
        _fail(out, error)
        return False
    return True
