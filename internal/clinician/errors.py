"""Errors raised by clinician operations.

Messages are safe to show to the user: they never contain SQL, stack traces,
or stored credential data (OWASP A05 / A10).
"""


class ClinicianError(Exception):
    """Base class for clinician-task failures."""


class ValidationError(ClinicianError, ValueError):
    """A field supplied by the clinician is missing, malformed, or out of range."""


class PatientExists(ClinicianError):
    """This device already has a patient (one patient per AID system)."""


class NoPatient(ClinicianError):
    """No patient record exists yet; create one first."""
