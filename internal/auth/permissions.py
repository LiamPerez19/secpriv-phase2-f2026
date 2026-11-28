"""
Define the actions that different users/roles can perform.
"""

from enum import StrEnum
from dosing.models import Role
from .errors import Forbidden
from .session import Session

# All possible actions 
class Action(StrEnum):
    VIEW_GLUCOSE = "view_glucose"
    VIEW_SETTINGS = "view_settings"
    REQUEST_BOLUS = "request_bolus"
    SET_BASAL = "set_basal"
    VIEW_HISTORY = "view_history"
    VIEW_ALERTS = "view_alerts"
    FEED_READINGS = "feed_readings"
    CREATE_PATIENT = "create_patient"
    SET_LIMITS = "set_limits"
    SET_EMERGENCY_CONTACT = "set_emergency_contact"
    VIEW_AUDIT_LOG = "view_audit_log"
    CHANGE_OWN_SECRET = "change_own_secret"
    MANAGE_ACCOUNTS = "manage_accounts"


_PATIENT_OR_CARETAKER = frozenset({
    Action.VIEW_GLUCOSE, Action.VIEW_SETTINGS, Action.REQUEST_BOLUS, Action.SET_BASAL,
    Action.VIEW_HISTORY, Action.VIEW_ALERTS, Action.CHANGE_OWN_SECRET,
})
_CLINICIAN = frozenset({
    Action.VIEW_GLUCOSE, Action.VIEW_SETTINGS, Action.VIEW_HISTORY, Action.VIEW_ALERTS,
    Action.FEED_READINGS, Action.CREATE_PATIENT, Action.SET_LIMITS,
    Action.SET_EMERGENCY_CONTACT, Action.VIEW_AUDIT_LOG, Action.CHANGE_OWN_SECRET,
    Action.MANAGE_ACCOUNTS,
})
_ALLOWED = {
    Role.PATIENT: _PATIENT_OR_CARETAKER,
    Role.CARETAKER: _PATIENT_OR_CARETAKER,
    Role.CLINICIAN: _CLINICIAN,
}


def allowed_actions(role: Role) -> frozenset[Action]:
    """The actions the given role is allowed to perform."""
    return _ALLOWED.get(role, frozenset())


def authorize(session: Session, action: Action) -> None:
    """Raise SessionExpired if the session is over, Forbidden if the role may not do `action`."""
    session.check() # make sure session isn't expired
    if action not in allowed_actions(session.role):
        raise Forbidden(f"{session.role.value} may not {action.value.replace('_', ' ')}")
