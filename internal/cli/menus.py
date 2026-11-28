"""Menu for each role. Every item is authorized (and the session timeout checked) before it runs."""

import sqlite3

from dosing.models import Role
from internal.auth import Action, AuthError, SessionExpired, authorize
from internal.cli import actions, credentials
from internal.cli.alerts_view import alerts_menu
from internal.cli.clinician_view import emergency_menu, history_menu, limits_menu
from internal.cli.errors import report_unexpected
from internal.cli.integrity import verify_logs_action
from internal.cli.ui import account_line, rule, welcome
from internal.clinician import ClinicianService
from internal.extra.status import banner_lines
from internal.context import AppContext
from internal.sim.cli import SIM_HELP, sim_menu, sim_panel

def build_menus(session, ctx: AppContext, input_fn=input, out=print) -> dict:
    """Menu label -> action for each role, bound to this login and the shared context."""
    actor = session.actor
    service = ClinicianService(clock=ctx.clock)

    # authorize actions before they're done
    def guarded(action: Action, fn): 
        def run():
            authorize(session, action)
            fn()
        return run

    def do(action: Action, fn):
        return guarded(action, lambda: fn(session, ctx, input_fn, out))

    alerts = guarded(Action.VIEW_ALERTS, lambda: alerts_menu(actor, ctx.engine, ctx.clock, input_fn, out))

    user_menu = {  # patient and caretaker
        "View latest glucose": do(Action.VIEW_GLUCOSE, actions.view_glucose),
        "View insulin settings": do(Action.VIEW_SETTINGS, actions.view_settings),
        "Request bolus dose": do(Action.REQUEST_BOLUS, actions.request_bolus),
        "Set basal dose time": do(Action.SET_BASAL, actions.set_basal_time),
        "Review delivery history": do(Action.VIEW_HISTORY, actions.view_history),
        "View glucose and dosing graph": do(Action.VIEW_HISTORY, actions.view_graph),
        "View alerts": alerts,
        "Change my PIN or password": do(Action.CHANGE_OWN_SECRET, credentials.change_my_secret),
    }
    clinician_menu = {
        "Create patient account": do(Action.CREATE_PATIENT, actions.create_patient),
        "Create caretaker account": do(Action.CREATE_PATIENT, actions.create_caretaker),
        "Set dosage limits and alert thresholds": do(Action.SET_LIMITS, actions.set_limits),
        "Set emergency contact": guarded(Action.SET_EMERGENCY_CONTACT,
                                         lambda: emergency_menu(session, getattr(ctx.engine, "responder", None), input_fn, out)),
        "View insulin settings": do(Action.VIEW_SETTINGS, actions.view_settings),
        "View latest glucose": do(Action.VIEW_GLUCOSE, actions.view_glucose),
        "View delivery and glucose history": guarded(Action.VIEW_HISTORY, lambda: history_menu(session, service, input_fn, out)),
        "View glucose and dosing graph": do(Action.VIEW_HISTORY, actions.view_graph),
        "View alerts": alerts,
        "View audit log": do(Action.VIEW_AUDIT_LOG, actions.view_audit_log),
        "Verify log integrity": do(Action.VIEW_AUDIT_LOG, verify_logs_action),
        "Change my password": do(Action.CHANGE_OWN_SECRET, credentials.change_my_secret),
        "Manage accounts": do(Action.MANAGE_ACCOUNTS, credentials.manage_accounts),
    }
    clinician_menu["Adjust individual delivery parameters"] = guarded(
        Action.SET_LIMITS, lambda: limits_menu(session, service, input_fn, out))
    if ctx.runner is not None:
        clinician_menu["Feed glucose readings"] = guarded(
            Action.FEED_READINGS, lambda: sim_menu(ctx, input_fn, out, session=session))
    return {Role.PATIENT: user_menu, Role.CARETAKER: user_menu, Role.CLINICIAN: clinician_menu}


def _banner(session, ctx, seen: int, out) -> int:
    """Print simulation status and announce alerts raised since `seen` (once); return the new count."""
    rule(out)
    out(f"| {account_line(session)}")
    if ctx.runner is not None:
        for line in sim_panel(ctx.runner.status()):
            out(line)
    responder = getattr(ctx.engine, "responder", None)
    if responder is not None:
        for line in banner_lines(responder.status()):
            out(line)
    try:
        total = len(ctx.engine.read_alerts(session.actor))
    except sqlite3.Error:  # database not created yet; the menu itself still works
        return seen
    if total > seen:
        out(f"! {total - seen} new alert(s) - choose 'View alerts'")
    return total


def _alert_count(session, ctx, default: int = 0) -> int:
    try:
        return len(ctx.engine.read_alerts(session.actor))
    except sqlite3.Error:
        return default


def _call(label: str, fn, out) -> bool:
    """Run one menu action. Expected problems (a refused dose, bad input, no permission) get their
    plain message; anything unexpected is logged privately and the user sees a short generic line,
    so a bug can't end the program or show a stack trace. False means the session has expired."""
    try:
        fn()
    except SessionExpired as err:
        out(str(err))
        return False
    except AuthError as err:          # Forbidden
        out(str(err))
    except ValueError as err:         # our own refusals and validation messages are safe to show
        out(f"Could not complete that: {err}")
    except sqlite3.Error:             # the raw database message can name tables and columns
        report_unexpected(label, out, "The database could not complete that action. Please try again.")
    except Exception:
        report_unexpected(label, out)
    return True


def run_menu(session, ctx: AppContext, input_fn=input, out=print) -> None:
    """Show this role's options until the user logs out or the session expires."""
    options = list(build_menus(session, ctx, input_fn, out)[session.role].items())
    seen = _alert_count(session, ctx)  # only alerts raised after login count as new
    welcome(session, out)
    while True:
        try:
            session.check()
        except SessionExpired as err:
            out(str(err))
            return
        seen = _banner(session, ctx, seen, out)
        rule(out)
        out(f"Available actions - type a number from 1 to {len(options)} and press Enter:")
        for number, (label, _) in enumerate(options, start=1):
            out(f"{number}) {label}")
        out("Or type:  s = simulation   ? = help   l = log out")
        choice = input_fn("> ").strip().lower()
        rule(out)  # what you chose is printed below this line
        if choice == "l":
            out("Logged out.")
            return
        if choice == "s":
            if not _call("simulation screen", lambda: sim_menu(ctx, input_fn, out, session=session), out):
                return
            continue
        if choice == "?":
            out(SIM_HELP)
            continue
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            label, action = options[int(choice) - 1]
            if not _call(label, action, out):
                return
            if label == "View alerts":  # re-sync, in case more arrived while viewing
                seen = _alert_count(session, ctx, seen)
        else:
            out("Unknown command.")
