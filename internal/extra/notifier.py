"""How the device reaches an emergency contact.

The AID system is a simulation, so the default notifier prints the call/text
to the console instead of dialing. A real device would implement the same
`Notifier` interface with a cellular/Bluetooth-phone backend.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Protocol

from .contact import EmergencyContact


class Notifier(Protocol):
    def notify(self, contact: EmergencyContact, message: str, at: datetime) -> bool:
        """Deliver `message` to `contact`. Return True if delivery succeeded."""


@dataclass
class SimulatedNotifier:
    """Prints the simulated call/SMS and keeps a record (used by tests and the demo)."""

    out: Callable[[str], None] = print
    sent: list = field(default_factory=list)

    def notify(self, contact: EmergencyContact, message: str, at: datetime) -> bool:
        self.sent.append((contact, message, at))
        # Only the masked number is printed so the full phone never hits the console log.
        self.out(f"[SIMULATED CALL + SMS {at:%Y-%m-%d %H:%M}] to {contact.name} "
                 f"({contact.relation}) at {contact.masked_phone}: {message}")
        return True
