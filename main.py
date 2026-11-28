"""
Main function
Run to start the CLI.

Run from the repository root: the database file (Automated_Insulin_Delivery.db)
is created in, and read from, the current working directory.
"""

from datetime import timedelta

from config import MAX_AGE_MIN
from internal.auth import AuthService, accounts
from internal.cli.login import prompt_login
from internal.cli.errors import report_unexpected
from internal.cli.integrity import warn_if_tampered
from internal.cli.menus import run_menu
from internal.cli.setup import ensure_clinician
from internal.cli.ui import intro
from internal.context import AppContext
from internal.database.database_creator import create_database
from internal.extra import SafetyEngine
from dosing import DatabaseStore
from internal.sim import DemoClock, SimulationRunner


def _run() -> None:
    create_database()  # idempotent: CREATE TABLE IF NOT EXISTS
    intro(login_hint=accounts.has_clinician())  # no accounts to log in to on first run
    warn_if_tampered()  # says nothing unless the audit logs no longer match their integrity records
    if not ensure_clinician():
        return  # a clinician account is needed to set up patients
    clock = DemoClock()  # follows simulated time while a simulation is running
    store = DatabaseStore(reading_max_age=timedelta(minutes=MAX_AGE_MIN))
    engine = SafetyEngine(store, clock=clock)
    ctx = AppContext(engine, SimulationRunner(engine, clock), clock)

    auth = AuthService()
    ctx.auth = auth
    try:
        while True:
            session = prompt_login(auth)
            if session is None:
                return  # quit (or unrecognized choice)
            try:
                run_menu(session, ctx)
            finally:
                auth.logout(session)
    finally:
        ctx.runner.stop()  # don't leave the background feeder running
        ctx.runner.wait(2)  # let it write its report before the process exits


def main() -> None:
    """Run the program. Ctrl-C closes it politely, and an unexpected error is logged privately
    (the simulation is still stopped cleanly by _run) instead of printing a stack trace."""
    try:
        _run()
    except KeyboardInterrupt:
        print("\nGoodbye.")
    except Exception:
        report_unexpected("program", print, "Something went wrong and the program has to close.")


if __name__ == "__main__":
    main()
