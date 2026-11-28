"""Changing your own PIN or password, and (for clinicians) managing other accounts.

Every change asks for the current secret again first, so someone who walks up to a logged-in
screen can't change it. Wrong guesses at that prompt are logged and locked out like a failed login.
"""

from dosing.models import Role
from internal.auth import AuthError, accounts
from internal.clinician import ValidationError, validation as v

from .actions import Cancelled
from .ui import masked_input, rule


def _reader(input_fn):
    """Secrets are typed masked on a real terminal; scripted input is used as given."""
    return masked_input if input_fn is input else (lambda prompt: input_fn(prompt))


def _check_new(role: Role, text: str) -> tuple[str, bool]:
    """(secret, is_password) if `text` is acceptable for this role, else ValidationError."""
    if role == Role.CLINICIAN:  # clinicians always use a password, never a short PIN
        if len(text) > v.MAX_SECRET_LEN:
            raise ValidationError("the password is too long")
        if len(text) < v.MIN_PASSWORD_LEN or text.strip() != text:
            raise ValidationError(f"a password must be at least {v.MIN_PASSWORD_LEN} characters "
                                  "with no leading or trailing spaces")
        return text, True
    return v.secret(text)  # patient and caretaker: a 4-8 digit PIN, or a password of 8+ characters


def _ask_new_secret(role: Role, reader, out, current: str | None = None) -> tuple[str, bool]:
    """Ask for a new secret twice, until it is acceptable and both entries match."""
    prompt = ("New password" if role == Role.CLINICIAN
              else "New PIN (4-8 digits) or password (8+ characters)")
    while True:
        first = reader(f"{prompt} (blank to cancel): ")
        if not first:
            raise Cancelled
        try:
            secret, is_password = _check_new(role, first)
        except ValidationError as err:
            out(f"Error: {err}.")
            continue
        if secret == current:
            out("Error: the new one must be different from the current one.")
            continue
        if reader("Type it again to confirm: ") == secret:
            return secret, is_password
        out("Entries did not match.")


def _login_name(session) -> str:
    return session.user_id if session.role == Role.CLINICIAN else ""


def _confirm_own_secret(session, ctx, reader, out, prompt: str) -> bool:
    """Ask the logged-in user for their own secret again. False if they cancelled.
    Raises AuthError (wrong secret, or locked out) for the caller to show."""
    if ctx.auth is None:
        out("This needs the login service, which isn't available here.")
        return False
    current = reader(f"{prompt} (blank to cancel): ")
    if not current:
        out("Cancelled.")
        return False
    ctx.auth.verify_current(session, current)
    return True


def change_my_secret(session, ctx, input_fn, out):
    """Change the logged-in user's own PIN or password."""
    reader = _reader(input_fn)
    if ctx.auth is None:
        out("This needs the login service, which isn't available here.")
        return
    current = reader("Current PIN or password (blank to cancel): ")
    if not current:
        out("Cancelled.")
        return
    ctx.auth.verify_current(session, current)
    try:
        secret, is_password = _ask_new_secret(session.role, reader, out, current)
    except Cancelled:
        out("Cancelled.")
        return
    accounts.change_secret(session.role, session.user_id if session.role == Role.CLINICIAN else None,
                           secret, is_password)
    accounts.log_auth_event("PWC", _login_name(session), session.role.value)
    out("Your PIN/password was changed. Use the new one the next time you log in.")


# ---- clinician: manage other accounts -------------------------------------

def _reset(session, ctx, reader, out, role: Role) -> None:
    label = role.value
    exists = accounts.get_patient() is not None if role == Role.PATIENT else accounts.caretaker_hash() is not None
    if not exists:
        out(f"There is no {label} account.")
        return
    if not _confirm_own_secret(session, ctx, reader, out, "Your own password, to confirm"):
        return
    try:
        secret, is_password = _ask_new_secret(role, reader, out)
    except Cancelled:
        out("Cancelled.")
        return
    accounts.change_secret(role, None, secret, is_password)
    accounts.log_auth_event("RSP" if role == Role.PATIENT else "RSC", session.user_id, session.role.value)
    out(f"The {label}'s PIN/password was reset. Give them the new one; they can change it "
        "themselves from their own menu.")


def _remove_caretaker(session, ctx, input_fn, reader, out) -> None:
    if accounts.caretaker_hash() is None:
        out("There is no caretaker account.")
        return
    if input_fn("Type REMOVE to remove the caretaker account (blank to cancel): ").strip() != "REMOVE":
        out("Cancelled.")
        return
    if not _confirm_own_secret(session, ctx, reader, out, "Your own password, to confirm"):
        return
    accounts.remove_caretaker()
    accounts.log_auth_event("KRR", session.user_id, session.role.value)
    out("The caretaker account was removed. You can create a new one from the main menu.")


def _remove_clinician(session, ctx, input_fn, reader, out) -> None:
    others = [name for name in accounts.clinician_names() if name.lower() != session.user_id.lower()]
    if not others:
        out("There is no other clinician account.")  # you can't remove yourself, so one always remains
        return
    out("Other clinician accounts: " + ", ".join(others))
    typed = input_fn("Username to remove (blank to cancel): ").strip()
    if not typed:
        out("Cancelled.")
        return
    target = next((name for name in others if name.lower() == typed.lower()), None)
    if target is None:
        out("No other clinician has that username.")
        return
    if input_fn(f"Type {target} again to confirm: ").strip() != target:
        out("Cancelled.")
        return
    if not _confirm_own_secret(session, ctx, reader, out, "Your own password, to confirm"):
        return
    accounts.remove_clinician(target)
    accounts.log_auth_event("CRR", f"{session.user_id}>{target}", session.role.value)
    out(f"The clinician account '{target}' was removed. Their past log entries are kept.")


def _locked_accounts(session, ctx) -> list[tuple[Role, str, str, int]]:
    """(role, login name, label, minutes left) for each account that is locked out right now."""
    candidates = []
    if accounts.get_patient() is not None:
        candidates.append((Role.PATIENT, "", "the patient"))
    if accounts.caretaker_hash() is not None:
        candidates.append((Role.CARETAKER, "", "the caretaker"))
    candidates += [(Role.CLINICIAN, name, f"clinician '{name}'") for name in accounts.clinician_names()
                   if name.lower() != session.user_id.lower()]
    locked = []
    for role, name, label in candidates:
        left = ctx.auth.lock_remaining(role, name or None)
        if left is not None:
            locked.append((role, name, label, max(1, -(-int(left.total_seconds()) // 60))))
    return locked


def _unlock(session, ctx, input_fn, reader, out) -> None:
    """Clear a lockout without changing the PIN or password (the account's own secret stays as it is)."""
    if ctx.auth is None:
        out("This needs the login service, which isn't available here.")
        return
    locked = _locked_accounts(session, ctx)
    if not locked:
        out("No account is locked out right now.")
        return
    for number, (_, _, label, minutes) in enumerate(locked, 1):
        out(f"{number}) {label}: locked for about {minutes} more minute{'' if minutes == 1 else 's'}")
    choice = input_fn("Number to unlock (blank to cancel): ").strip()
    if not choice:
        out("Cancelled.")
        return
    if not choice.isdigit() or not 1 <= int(choice) <= len(locked):
        out("Unknown choice.")
        return
    role, name, label, _ = locked[int(choice) - 1]
    if not _confirm_own_secret(session, ctx, reader, out, "Your own password, to confirm"):
        return
    accounts.log_unlock(session.user_id, role.value, name)
    out(f"{label.capitalize()} can log in again with their existing PIN or password.")


def manage_accounts(session, ctx, input_fn, out):
    """Clinician-only screen: reset a forgotten PIN, remove accounts, unlock a locked-out account."""
    reader = _reader(input_fn)
    first = True
    while True:
        if not first:
            rule(out)
        first = False
        out("Manage accounts")
        out("1) Reset the patient's PIN or password     2) Reset the caretaker's PIN or password")
        out("3) Remove the caretaker account            4) Remove another clinician account")
        out("5) Unlock an account that is locked out (keeps its PIN or password)")
        out("(The patient account can't be removed here.)   b) Back")
        choice = input_fn("> ").strip().lower()
        if choice == "b":
            return
        rule(out)
        try:
            if choice == "1":
                _reset(session, ctx, reader, out, Role.PATIENT)
            elif choice == "2":
                _reset(session, ctx, reader, out, Role.CARETAKER)
            elif choice == "3":
                _remove_caretaker(session, ctx, input_fn, reader, out)
            elif choice == "4":
                _remove_clinician(session, ctx, input_fn, reader, out)
            elif choice == "5":
                _unlock(session, ctx, input_fn, reader, out)
            else:
                out("Unknown command.")
        except AuthError as err:  # wrong password, or locked out: stay on this screen
            out(str(err))
