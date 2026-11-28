from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
import math

# just defines important data structures
class Role(StrEnum):
    CLINICIAN = "clinician"
    CARETAKER = "caretaker"
    PATIENT = "patient"


# Why a dose request was refused
REFUSAL_REASONS = {
    "LIMIT": "over the prescribed maximum dose",
    "NOGLU": "no glucose reading yet",
    "STALE": "glucose reading is too old",
    "RANGE": "glucose is outside the safe range",
    "4HOUR": "caretaker already gave a bolus in the last 4 hours",
    "SPACE": "too soon after the previous bolus",
    "DAILY": "the daily bolus total would be exceeded",
    "SUSP": "insulin delivery is suspended for low glucose",
    "OVRLP": "too soon after the previous basal dose",
    "WINDO": "basal time is not within the next 24 hours",
    "ROLE": "this role may not request doses",
    "NOSET": "no dosage limits have been set",
    "OTHER": "other reason",
}


# dose refused
class DoseRefused(ValueError):
    def __init__(self, message: str, reason: str = "OTHER"):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Actor:
    id: str
    role: Role


@dataclass(frozen=True)
class Settings:
    max_bolus: float
    max_basal: float
    min_glucose: float
    max_glucose: float
    reading_max_age: timedelta

    def validate(self) -> None:
        values = (self.max_bolus, self.max_basal, self.min_glucose, self.max_glucose)
        if (
            not all(positive(value) for value in values)
            or self.max_glucose <= self.min_glucose
            or self.reading_max_age <= timedelta(0)
        ):
            raise ValueError("invalid clinician settings")


@dataclass(frozen=True)
class GlucoseReading:
    value: float
    at: datetime


@dataclass(frozen=True)
class BasalSchedule:
    units: float
    due: datetime


@dataclass(frozen=True)
class Delivery:
    actor_id: str
    role: Role
    kind: str
    units: float
    at: datetime


@dataclass
class CommandInput:
    settings: Settings | None = None
    glucose: float = 0
    at: datetime | None = None
    units: float = 0
    due: datetime | None = None


@dataclass
class CommandResult:
    glucose: GlucoseReading | None = None
    settings: Settings | None = None
    schedule: BasalSchedule | None = None
    deliveries: list[Delivery] = field(default_factory=list)


def positive(value: float) -> bool:
    return math.isfinite(value) and value > 0
