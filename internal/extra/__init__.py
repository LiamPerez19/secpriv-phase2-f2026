"""Extra feature (Alex): emergency-contact notification + suspend basal on low glucose."""

from .contact import EmergencyContact, validate_contact
from .engine import BasalSuspended, SafetyEngine
from .notifier import Notifier, SimulatedNotifier
from .responder import COOLDOWN, RESUME_MARGIN, EmergencyResponder, SafetyStatus
from .status import banner_lines, settings_lines

__all__ = [
    "BasalSuspended", "COOLDOWN", "EmergencyContact", "EmergencyResponder", "Notifier",
    "RESUME_MARGIN", "SafetyEngine", "SafetyStatus", "SimulatedNotifier",
    "banner_lines", "settings_lines", "validate_contact",
]
