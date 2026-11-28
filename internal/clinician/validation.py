"""Input validation for clinician tasks.

Every value typed by a clinician goes through one of these functions before it
reaches the database or the dosing engine. Validation is an allow-list: only
the expected shape is accepted, everything else is rejected with a
ValidationError (OWASP A05 injection, A10 exceptional conditions).
"""

import math
import re
from datetime import date

from config import READING_MAX, READING_MIN

from .errors import ValidationError

# ---- Safety-limit names (match the PSL log "safetyLimitChanged" codes) ----
IBAIR = "IBAIR"  # initial basal insulin rate (units / day)
IBOIR = "IBOIR"  # initial bolus insulin rate (units / meal)
BADL = "BADL"    # basal dosage limit (units)
BODL = "BODL"    # bolus dosage limit (units)
LBSAT = "LBSAT"  # low blood sugar alert threshold (mg/dL)
HBSAT = "HBSAT"  # high blood sugar alert threshold (mg/dL)

LIMIT_NAMES = (IBAIR, IBOIR, BADL, BODL, LBSAT, HBSAT)

# Hard bounds a clinician cannot exceed. These are a second safety net on top of
# the patient-specific limits; values outside them are almost certainly typos
# (e.g. 300 instead of 30 units) and would be dangerous if accepted.
HARD_BOUNDS = {
    IBAIR: (0.1, 100.0),
    IBOIR: (0.1, 30.0),
    BADL: (0.1, 100.0),
    BODL: (0.1, 30.0),
    LBSAT: (float(READING_MIN), 150.0),
    HBSAT: (120.0, float(READING_MAX)),
}

DESCRIPTIONS = {
    IBAIR: "Basal insulin rate (units/day)",
    IBOIR: "Bolus insulin rate (units/meal)",
    BADL: "Basal dosage limit (units)",
    BODL: "Bolus dosage limit (units)",
    LBSAT: "Low glucose alert threshold (mg/dL)",
    HBSAT: "High glucose alert threshold (mg/dL)",
}

# Minimum distance between the low and high alert thresholds (mg/dL).
MIN_THRESHOLD_GAP = 20.0

_NAME = re.compile(r"[A-Za-z][A-Za-z' .-]{0,23}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_PATIENT_ID = re.compile(r"[1-9][0-9]{0,8}")
_PIN = re.compile(r"[0-9]{4,8}")
_NUMBER = re.compile(r"[0-9]+(\.[0-9]+)?")

MAX_AGE_YEARS = 120
MIN_PASSWORD_LEN = 8
MAX_SECRET_LEN = 64


def name_part(value: str, field: str, required: bool = True) -> str:
    """A first/middle/last name: letters plus ' . - and spaces, max 24 chars."""
    value = (value or "").strip()
    if not value:
        if required:
            raise ValidationError(f"{field} is required")
        return ""
    if not _NAME.fullmatch(value):
        raise ValidationError(f"{field} must be 1-24 letters (spaces, ' . - allowed)")
    return value


def date_of_birth(value: str, today: date) -> str:
    """YYYY-MM-DD, a real calendar date, not in the future, age <= 120."""
    value = (value or "").strip()
    if not _DATE.fullmatch(value):
        raise ValidationError("date of birth must be YYYY-MM-DD")
    try:
        born = date.fromisoformat(value)
    except ValueError:
        raise ValidationError("date of birth is not a real date") from None
    if born > today:
        raise ValidationError("date of birth cannot be in the future")
    if today.year - born.year > MAX_AGE_YEARS:
        raise ValidationError("date of birth is too far in the past")
    return value


def log_date(value: str) -> str:
    """A YYYY-MM-DD date used to filter logs."""
    value = (value or "").strip()
    if not _DATE.fullmatch(value):
        raise ValidationError("date must be YYYY-MM-DD")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValidationError("date is not a real date") from None
    return value


def patient_id(value) -> int:
    """Positive whole number, up to 9 digits (fits the INT primary key)."""
    text = str(value).strip()
    if not _PATIENT_ID.fullmatch(text):
        raise ValidationError("patient ID must be a positive whole number (max 9 digits)")
    return int(text)


def number(value, field: str) -> float:
    """Parse a non-negative decimal typed by the user. Rejects nan/inf/hex/exponents."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        result = float(value)
    else:
        text = str(value).strip()
        if not _NUMBER.fullmatch(text):
            raise ValidationError(f"{field} must be a number")
        result = float(text)
    if not math.isfinite(result):
        raise ValidationError(f"{field} must be a finite number")
    return result


def limit_value(name: str, value) -> float:
    """Validate one safety-limit value against its hard bounds."""
    if name not in HARD_BOUNDS:
        raise ValidationError(f"unknown setting {name!r}")
    result = number(value, DESCRIPTIONS[name])
    low, high = HARD_BOUNDS[name]
    if not low <= result <= high:
        raise ValidationError(f"{DESCRIPTIONS[name]} must be between {low:g} and {high:g}")
    return result


def check_consistency(values: dict) -> None:
    """Cross-field rules that must hold for the whole patient configuration."""
    if values[IBAIR] > values[BADL]:
        raise ValidationError("basal rate cannot exceed the basal dosage limit")
    if values[IBOIR] > values[BODL]:
        raise ValidationError("bolus rate cannot exceed the bolus dosage limit")
    if values[HBSAT] - values[LBSAT] < MIN_THRESHOLD_GAP:
        raise ValidationError(
            f"high threshold must be at least {MIN_THRESHOLD_GAP:g} mg/dL above the low threshold")


def secret(value: str) -> tuple[str, bool]:
    """A patient PIN (4-8 digits) or password (8+ chars). Returns (secret, is_password)."""
    value = value or ""
    if len(value) > MAX_SECRET_LEN:
        raise ValidationError("PIN/password is too long")
    if _PIN.fullmatch(value):
        return value, False
    if value.isdigit():
        raise ValidationError("a PIN must be 4-8 digits")
    if len(value) < MIN_PASSWORD_LEN or value.strip() != value:
        raise ValidationError(
            f"a password must be at least {MIN_PASSWORD_LEN} characters with no leading/trailing spaces")
    return value, True
