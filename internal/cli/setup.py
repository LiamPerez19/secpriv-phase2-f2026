"""Creating clinician accounts: the first one on first run, more of them from the login screen."""

from dosing.models import Role
from internal.auth import AuthError, AuthService, accounts

from .ui import clear_screen, masked_input, rule

MIN_PASSWORD = 8


def _ask_username(input_fn, out, prompt: str) -> str | None:
    """Ask until the username is usable. A blank answer cancels (returns None)."""
    while True:
        raw = input_fn(prompt).strip()
        if not raw:
            return None
        try:
            return accounts.validate_new_clinician_username(raw)
        except ValueError as err:
            out(str(err))


def _ask_password(secret_fn, out) -> str:
    """Ask for a password twice until it is long enough and both entries match."""
    while True:
        secret = secret_fn("Password: ")
        if len(secret) >= MIN_PASSWORD and secret_fn("Confirm: ") == secret:
            return secret
        out(f"Password must be at least {MIN_PASSWORD} characters and match the confirmation.")


def ensure_clinician(input_fn=input, secret_fn=masked_input, out=print) -> bool:
    """If no clinician exists yet, create one. This is because clinician account
    is required to set up patient and caretaker accounts."""

    if accounts.has_clinician():
        return True
    rule(out)
    out("First run: no clinician account exists. Create one.")
    username = _ask_username(input_fn, out, "Clinician username (blank to quit): ")
    if username is None:
        return False
    accounts.add_clinician(username, _ask_password(secret_fn, out))
    clear_screen()  # start the login on a clean screen, with the confirmation at the top
    out(f"Account created for clinician '{username}'.")
    out("Please log in below (choose 3, Clinician) with the username and password you just entered.")
    return True


def create_clinician_account(auth: AuthService, input_fn=input, secret_fn=masked_input,
                             out=print) -> bool:
    """Add another clinician from the login screen. True if one was created.

    An existing clinician has to approve it by logging in first, so nobody can give
    themselves clinician access just by sitting at the device. The approval counts as an
    ordinary login attempt (failed ones count toward the lockout), and the new account is
    written to the audit log with the approving clinician's name.
    """
    rule(out)
    out("Create a clinician account. An existing clinician must approve it first.")
    approver = input_fn("Approving clinician username (blank to cancel): ").strip()
    if not approver:
        out("Cancelled.")
        return False
    try:
        session = auth.login(Role.CLINICIAN, approver, secret_fn("Approving clinician password: "))
    except AuthError as err:
        out(str(err))
        return False

    try:
        username = _ask_username(input_fn, out, "New clinician username (blank to cancel): ")
        if username is None:
            out("Cancelled.")
            return False
        secret = _ask_password(secret_fn, out)
        try:
            accounts.add_clinician(username, secret)
        except accounts.IdTaken as err:
            out(f"Could not create the account: {err}. Please try again.")
            return False
        accounts.log_auth_event("CRC", session.user_id, session.role.value)
    finally:
        auth.logout(session)
    out(f"Account created for clinician '{username}'. They can now log in with that username "
        "and the password just entered.")
    return True
