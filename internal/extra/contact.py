"""Emergency contact stored on the patient record."""

import re
from dataclasses import dataclass

from internal.clinician.errors import ValidationError

_NAME = re.compile(r"[A-Za-z][A-Za-z' .-]{0,23}")
_PHONE_CHARS = re.compile(r"\+?[0-9 ()./-]{7,24}")
MIN_DIGITS, MAX_DIGITS = 7, 15  # E.164 allows at most 15 digits


@dataclass(frozen=True)
class EmergencyContact:
    name: str
    phone: str
    relation: str

    @property
    def masked_phone(self) -> str:
        """Phone with all but the last 4 digits hidden, for screens and console output."""
        digits = re.sub(r"\D", "", self.phone)
        return "*" * (len(digits) - 4) + digits[-4:]


def validate_contact(name: str, phone: str, relation: str) -> EmergencyContact:
    """Allow-list validation; returns a normalized EmergencyContact."""
    name = (name or "").strip()
    relation = (relation or "").strip()
    phone = (phone or "").strip()

    if not _NAME.fullmatch(name):
        raise ValidationError("contact name must be 1-24 letters (spaces, ' . - allowed)")
    if not _NAME.fullmatch(relation):
        raise ValidationError("relation must be 1-24 letters, e.g. 'mother' or 'spouse'")
    if not _PHONE_CHARS.fullmatch(phone):
        raise ValidationError("phone may contain only digits, spaces, + ( ) - .")
    digits = re.sub(r"\D", "", phone)
    if not MIN_DIGITS <= len(digits) <= MAX_DIGITS:
        raise ValidationError(f"phone must have {MIN_DIGITS}-{MAX_DIGITS} digits")

    normalized = ("+" if phone.startswith("+") else "") + digits
    return EmergencyContact(name, normalized, relation)


def contact_from_patient(patient) -> EmergencyContact | None:
    """The contact on a patient record, or None if not configured."""
    if patient is None or not getattr(patient, "emergencyContactPhone", None):
        return None
    return EmergencyContact(patient.emergencyContactName or "", patient.emergencyContactPhone,
                            patient.emergencyContactRelation or "")
