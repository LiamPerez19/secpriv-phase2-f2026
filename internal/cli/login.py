"""Login prompt. This is the entry point to the CLI"""

from dosing.models import Role
from internal.auth import AuthError, AuthService, Session

from .setup import create_clinician_account
from .ui import masked_input, rule

_ROLES = {"1": Role.PATIENT, "2": Role.CARETAKER, "3": Role.CLINICIAN}


def prompt_login(auth: AuthService, input_fn=input, secret_fn=masked_input, out=print) -> Session | None:
    """Ask who is logging in. Returns a Session if successful, or None to quit."""
    while True:
        rule(out)
        choice = input_fn("Log in as:  1) Patient  2) Caretaker  3) Clinician\n"
                          "Or:         4) Create a clinician account  q) Quit\nChoice: ").strip().lower()
        if choice in ("q", ""):
            return None
        if choice == "4":  # needs an existing clinician's approval
            create_clinician_account(auth, input_fn, secret_fn, out)
            continue
        role = _ROLES.get(choice)
        if role is None:
            out("Unknown choice.")
            continue
        username = input_fn("Username: ").strip() if role == Role.CLINICIAN else None
        secret = secret_fn("Password: " if role == Role.CLINICIAN else "PIN: ") # Clinician has username and password, but patient and caretaker only have PIN (I think)
        try:
            return auth.login(role, username, secret)
        except AuthError as err:
            out(str(err))
