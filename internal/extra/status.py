"""Text shown to patients, caretakers and clinicians about the extra feature."""

from config import HIGH, RED, RESET, YELLOW

from .responder import SafetyStatus


def banner_lines(status: SafetyStatus) -> list[str]:
    """Lines for the top of every menu. Empty when there is nothing to report."""
    lines = []
    if status.suspended:
        since = f" since {status.suspended_since:%Y-%m-%d %H:%M}" if status.suspended_since else ""
        glucose = f" (glucose {status.suspended_glucose:g} mg/dL)" if status.suspended_glucose else ""
        lines.append(f"{RED}!! BASAL INSULIN SUSPENDED{since}{glucose} - "
                     f"resumes automatically when glucose recovers{RESET}")
    if status.last_notified is not None:
        kind = "high" if status.last_notified_kind == HIGH else "low"
        if status.last_notify_ok:
            lines.append(f"{YELLOW}! Emergency contact notified of {kind} glucose at "
                         f"{status.last_notified:%Y-%m-%d %H:%M}{RESET}")
        else:
            lines.append(f"{RED}! Could not notify emergency contact of {kind} glucose at "
                         f"{status.last_notified:%Y-%m-%d %H:%M}"
                         f"{'' if status.contact_configured else ' (no contact configured)'}{RESET}")
    return lines


def settings_lines(status: SafetyStatus, contact) -> list[str]:
    """Detailed view for the clinician 'Emergency contact & safety' screen."""
    on = lambda flag: "ON" if flag else "OFF"
    who = (f"{contact.name} ({contact.relation}) {contact.masked_phone}"
           if contact else "not configured")
    return [
        f"Emergency contact      : {who}",
        f"Notify contact         : {on(status.notify_enabled)}",
        f"Suspend basal on low   : {on(status.suspend_enabled)}",
        f"Basal currently        : {'SUSPENDED' if status.suspended else 'active'}",
    ]
