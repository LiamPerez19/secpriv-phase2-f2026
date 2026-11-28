"""The auth layer's and the CLI's gateway to account and log data.

Everything goes through internal.database (users_interaction / logs_interaction /
log_writer), so no SQL lives here and the CLI never imports the database modules.
"""

import re
import sqlite3
from datetime import datetime, timedelta, timezone

from config import DEFAULT_THRESHOLDS
from dosing.models import Role
from internal.database import logs_interaction, users_interaction
from internal.database.classes import Caretaker, Clinician, Log, Patient
from internal.database import log_chain
from internal.database.log_writer import log_time, write_safety_log

from .hashing import hash_secret

DEFAULT_BASAL_TIME = "08:00:00"


class IdTaken(ValueError):
    """Another account took this user ID first. (A ValueError, so menus report it and carry on.)"""


# userID is one primary key shared by clinicians, the caretaker and the patient,
# so every new account just gets the next largest ID.
def next_user_id() -> int:
    return users_interaction.next_userID()


def has_clinician() -> bool:
    return users_interaction.clinician_exists()


_USERNAME = re.compile(r"[A-Za-z0-9_.-]{3,24}")


def validate_new_clinician_username(name: str) -> str:
    """The username (trimmed), or a ValueError saying what is wrong with it.

    Names that differ only in capitals count as the same name, so one clinician
    can't be impersonated by creating "Dr_Smith" next to "dr_smith".
    """
    name = name.strip()
    if not _USERNAME.fullmatch(name):
        raise ValueError("Use 3-24 letters, digits, '.', '_' or '-' (no spaces).")
    if name.lower() in (existing.lower() for existing in users_interaction.get_clinician_usernames()):
        raise ValueError("That username is already taken.")
    return name


# --- credential lookups: return the stored hash, or None if the account doesn't exist ---

def clinician_hash(username: str) -> str | None:
    return users_interaction.get_hashed_clinician_password(username)


def caretaker_hash() -> str | None:
    return users_interaction.get_hashed_caretaker_login()


def get_patient():
    """The patient record, or None. (Tolerates the database layer raising on an empty table.)"""
    try:
        return users_interaction.get_patient_record()
    except (TypeError, IndexError):
        return None


def patient_hash() -> str | None:
    patient = get_patient()
    return None if patient is None else patient.authenticator


def patient_user_id() -> str | None:
    patient = get_patient()
    return None if patient is None else str(patient.userID)


# --- creating accounts: each takes the next free ID and returns it ---

def _insert(add, record) -> int:
    try:
        add(record)
    except sqlite3.IntegrityError as err:  # another writer took this ID
        raise IdTaken("that ID was just taken by another account") from err
    return record.userID


def add_clinician(username: str, secret: str) -> int:
    return _insert(users_interaction.add_clinician,
                   Clinician(next_user_id(), username, hash_secret(secret)))


def add_caretaker(secret: str) -> int:
    return _insert(users_interaction.add_caretaker,
                   Caretaker(next_user_id(), hash_secret(secret), False))


def add_patient(first: str, middle: str, last: str, dob: str, basal_rate: float,
                bolus_rate: float, max_basal: float, max_bolus: float, secret: str) -> int:
    """Create the patient with the default alert thresholds and basal dose time."""
    low, high = DEFAULT_THRESHOLDS
    patient = Patient(next_user_id(), first, middle, last, dob, basal_rate, bolus_rate,
                      max_basal, max_bolus, low, high, DEFAULT_BASAL_TIME,
                      hash_secret(secret), False, "", "", "")
    return _insert(users_interaction.add_patient, patient)


# --- changing secrets and removing accounts ---

def change_secret(role: Role, username: str | None, new_secret: str, is_password: bool = True) -> None:
    """Replace the PIN/password of a clinician (by username), or of the patient or caretaker."""
    hashed = hash_secret(new_secret)
    if role == Role.CLINICIAN:
        users_interaction.set_clinician_password(username, hashed)
    else:
        users_interaction.set_secret(role.value, hashed, is_password)


def clinician_names() -> list[str]:
    return users_interaction.get_clinician_usernames()


def remove_clinician(username: str) -> bool:
    return users_interaction.remove_clinician(username)


def remove_caretaker() -> bool:
    return users_interaction.remove_caretaker()


# --- reading logs ---

def glucose_readings() -> list:
    """Every stored glucose reading (GR log rows), in no particular order."""
    return logs_interaction.get_logs_by_type("safety", "GR")


def glucose_points() -> list[tuple[datetime, float]]:
    """Every stored glucose reading as (time, mg/dL), for charting."""
    return [(log_time(log), float(log.glucoseReading)) for log in glucose_readings()]


def audit_logs() -> tuple[list, list]:
    """(authentication log rows, health & safety log rows), oldest first."""
    everything = 10**9
    return (logs_interaction.get_logs_by_range("authentication", 1, everything),
            logs_interaction.get_logs_by_range("safety", 1, everything))


# --- failed-login history (read from the audit log, so it survives a restart) ---

FAILURE_MEMORY = timedelta(hours=24)  # older failures are forgotten


def unlock_target(role: str, name: str = "") -> str:
    """How an unlocked account is written in the log after the ">": "patient:", "clinician:dr", ..."""
    return f"{role}:{name}".lower()


def log_unlock(actor: str, role: str, name: str = "") -> None:
    """Record that clinician `actor` cleared the lockout of this account (see login_failures)."""
    log_auth_event("UNL", f"{actor}>{unlock_target(role, name)}", Role.CLINICIAN.value)


def login_failures(role: str, tried_name: str, now: datetime) -> tuple[int, datetime | None]:
    """(failed logins since this account last logged in, when the latest one was).

    Counted from the LFL events in the audit log, so the count is the same after a restart. A
    successful login (SLI) starts the count again, and failures over 24 hours old are forgotten.
    `tried_name` is the clinician username (empty for patients and caretakers); capitals don't matter.
    """
    def mine(log) -> bool:
        return (log.initiatingUserRole == role
                and (log.initiatingClinicianUserName or "").lower() == tried_name.lower())

    # "since the last login" is decided by log number, which is strictly ordered; clock readings
    # can tie. Time is only used for forgetting old failures and for how long the lock lasts.
    # A clinician resetting the patient's or caretaker's PIN also starts their count again.
    last_login = max((l.logNumber for l in logs_interaction.get_logs_by_type("authentication", "SLI")
                      if mine(l)), default=0)
    reset_event = {"patient": "RSP", "caretaker": "RSC"}.get(role)
    if reset_event:
        last_login = max([last_login] + [l.logNumber for l in
                                         logs_interaction.get_logs_by_type("authentication", reset_event)])
    # a clinician clearing this account's lockout (UNL) also starts its count again
    wanted = unlock_target(role, tried_name)
    last_login = max([last_login] + [l.logNumber for l in logs_interaction.get_logs_by_type("authentication", "UNL")
                                     if (l.initiatingClinicianUserName or "").partition(">")[2].lower() == wanted])
    recent = [log_time(l) for l in logs_interaction.get_logs_by_type("authentication", "LFL")
              if mine(l) and l.logNumber > last_login and log_time(l) > now - FAILURE_MEMORY]
    return len(recent), max(recent, default=None)


def verify_logs():
    """Check every log row against the tamper-evident chain. See internal.database.log_chain."""
    return log_chain.verify()


# --- audit log (AuthenticationLog) ---

def log_auth_event(kind: str, username: str, role, now: datetime | None = None) -> None:
    """Write an SLI / SLO / PWC / UNC / PRC / CRC / CTC / VAL / RSP / RSC / UNL / CRR / KRR / LFL / LLO event. `username` is only meaningful for clinicians."""
    writers = {
        "SLI": logs_interaction.add_SLI_log, "SLO": logs_interaction.add_SLO_log,
        "PWC": logs_interaction.add_PWC_log, "UNC": logs_interaction.add_UNC_log,
        "PRC": logs_interaction.add_PRC_log, "CRC": logs_interaction.add_CRC_log,
        "LFL": logs_interaction.add_LFL_log, "LLO": logs_interaction.add_LLO_log,
        "CTC": logs_interaction.add_CTC_log, "VAL": logs_interaction.add_VAL_log,
        "RSP": logs_interaction.add_RSP_log, "RSC": logs_interaction.add_RSC_log,
        "CRR": logs_interaction.add_CRR_log, "UNL": logs_interaction.add_UNL_log, "KRR": logs_interaction.add_KRR_log,
    }
    now = now or datetime.now(timezone.utc)
    write_safety_log(
        writers[kind],
        lambda number: Log(now.date().isoformat(), now.time().isoformat(timespec="microseconds"),
                           number, kind, username, str(role)),
        logs_interaction.next_authentication_log_number,
    )
