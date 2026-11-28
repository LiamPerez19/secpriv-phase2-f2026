"""A user gets a Session when they log in"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

from dosing.models import Actor, Role
from .errors import SessionExpired

IDLE_TIMEOUT = timedelta(minutes=20)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Session:
    user_id: str   # clinician username, or the patient/caretaker user id
    role: Role
    clock: Callable[[], datetime] = field(default=_utc_now, repr=False, compare=False)
    active: bool = True
    last_active: datetime | None = None

    def __post_init__(self):
        if self.last_active is None:
            self.last_active = self.clock()

    def check(self) -> None:
        """Raise SessionExpired after logout or 20 idle minutes; otherwise count this as activity."""
        now = self.clock()
        if self.active and now - self.last_active > IDLE_TIMEOUT:
            self.active = False
        if not self.active:
            raise SessionExpired("Session expired. Please log in again.")
        self.last_active = now

    def end(self) -> None:
        self.active = False

    @property
    def actor(self) -> Actor:
        """Actor = who is logged in (most importantly their role)."""
        return Actor(self.user_id, self.role)
