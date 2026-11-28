"""SafetyEngine: the alerting dosing engine plus the extra feature.

It subclasses internal.alerts.AlertingEngine (Clara) which subclasses
dosing.Engine (Eric), so neither of those files had to change:

- record_glucose: after the reading is validated, stored and alert-checked,
  the EmergencyResponder sees it (notify contact / suspend / resume).
- _run_due (automatic basal): refused while suspended.
- bolus: refused while suspended -- glucose has only just recovered from a
  low, so extra insulin is blocked until the suspension clears.

Refusals raise BasalSuspended, a ValueError, so existing callers that already
handle the engine's ValueError safety refusals keep working.
"""

from datetime import datetime

from dosing.models import Actor, DoseRefused
from internal.alerts.core import AlertingEngine, AlertService

from .responder import EmergencyResponder


class BasalSuspended(DoseRefused):
    """Insulin delivery is suspended because of low glucose."""

    def __init__(self, message: str):
        super().__init__(message, "SUSP")


class SafetyEngine(AlertingEngine):
    def __init__(self, store, clock=None, alerts: AlertService | None = None,
                 responder: EmergencyResponder | None = None):
        super().__init__(store, clock, alerts)
        self.responder = responder or EmergencyResponder(
            thresholds=self.alerts.thresholds, clock=self._clock)

    def record_glucose(self, actor: Actor, glucose: float, at: datetime) -> None:
        with self._lock:
            super().record_glucose(actor, glucose, at)  # raises on invalid reading
            self.responder.observe(glucose, at)

    # The engine calls this before every bolus and basal dose, so a suspended pump refuses them
    # (and the refusal is logged like any other).
    def _allow_delivery(self, kind: str) -> None:
        self._refuse_if_suspended(kind)

    def _refuse_if_suspended(self, what: str) -> None:
        if self.responder.suspended:
            since = self.responder.suspended_since
            when = f" since {since:%Y-%m-%d %H:%M}" if since else ""
            raise BasalSuspended(f"{what} refused: insulin delivery suspended for low glucose{when}")

    def reset_previous(self) -> None:
        with self._lock:
            super().reset_previous()
            self.responder.reset()
