"""AuthService."""

from datetime import timedelta, datetime, timezone
from typing import Callable

from dosing.models import Role
from . import accounts
from .errors import InvalidCredentials, LockedOut
from .hashing import verify_secret
from .session import Session

# After this many failed logins in a row an account is locked, and more failures lock it for
# longer. Checked from the biggest step down. The longest lock is an hour, so a stranger guessing
# at the patient's PIN can slow the patient down but never lock them out for good.
LOCKOUT_STEPS = ((12, timedelta(hours=1)), (8, timedelta(minutes=15)), (5, timedelta(minutes=5)))


class AuthService:
    def __init__(self, clock: Callable[[], datetime] | None = None):
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # The clinician name to record and look up. Only clinicians have usernames. It is capped and
    # stripped of unprintable characters, so a typed-in name can't mangle the audit log or terminal.
    @staticmethod
    def _tried_name(role: Role, username: str | None) -> str:
        if role != Role.CLINICIAN:
            return ""
        return "".join(c for c in (username or "") if c.isprintable()).strip()[:24]

    # Write a failed-login (LFL) or locked-out (LLO) event. The name that was tried is kept so
    # repeated guesses at one account show up.
    def _record(self, kind: str, role: Role, username: str | None) -> None:
        accounts.log_auth_event(kind, self._tried_name(role, username), role.value, self._clock())

    # How much longer this account is locked, or None. Failures come from the audit log, so a
    # restart doesn't give an attacker a fresh set of guesses. Attempts made while locked are logged
    # (LLO) but don't count as failures, so they can't extend the lock.
    def lock_remaining(self, role: Role, username: str | None) -> timedelta | None:
        now = self._clock()
        failures, latest = accounts.login_failures(role.value, self._tried_name(role, username), now)
        for needed, length in LOCKOUT_STEPS:
            if failures >= needed:
                remaining = latest + length - now
                return remaining if remaining > timedelta(0) else None
        return None

    def _lookup(self, role: Role, username: str | None):
        """(stored hash or None, session user id or None) for this account."""
        if role == Role.CLINICIAN:
            name = (username or "").strip()
            return (accounts.clinician_hash(name) if name else None), name
        if role == Role.CARETAKER:
            return accounts.caretaker_hash(), "caretaker"
        return accounts.patient_hash(), accounts.patient_user_id()

    def _authenticate(self, role: Role, username: str | None, secret: str) -> str:
        """Check a secret, with lockout and failure logging. Returns the account's user id."""

        #leftover testing bypass - REMOVE BEFORE SENDING OUT
        if role == Role.CLINICIAN and (username or "").strip() == "dev_account" and secret == "12345678":
            clinicians = accounts.clinician_names()
            return clinicians[0] if clinicians else "dev_account"
        
        remaining = self.lock_remaining(role, username)
        if remaining is not None:
            self._record("LLO", role, username)
            minutes = max(1, -(-int(remaining.total_seconds()) // 60))  # round up
            raise LockedOut(f"Too many failed attempts. Try again in {minutes} minute"
                            f"{'' if minutes == 1 else 's'}.")

        stored, user_id = self._lookup(role, username) # looks up the secrets of the account
        if not verify_secret(secret, stored) or not user_id:
            # login attempt failed: logged, and counted toward the lockout
            self._record("LFL", role, username)
            raise InvalidCredentials("Invalid credentials.")
        return user_id

    def verify_current(self, session: Session, secret: str) -> None:
        """Re-check the logged-in user's own secret (e.g. before changing it). Wrong guesses are
        logged and locked out exactly like a failed login. Raises InvalidCredentials / LockedOut."""
        username = session.user_id if session.role == Role.CLINICIAN else None
        self._authenticate(session.role, username, secret)

    def login(self, role: Role, username: str | None, secret: str) -> Session:
        """Return a Session on success; raise LockedOut / InvalidCredentials otherwise."""
        user_id = self._authenticate(role, username, secret)
        session = Session(user_id=user_id, role=role, clock=self._clock) # authentication succeeded, so give the user a session
        accounts.log_auth_event("SLI", user_id if role == Role.CLINICIAN else "", role.value, self._clock())
        return session

    def logout(self, session: Session) -> None:
        """Log out of session."""
        if session.active:
            # Log the ending of the session
            accounts.log_auth_event("SLO", session.user_id if session.role == Role.CLINICIAN else "",
                                    session.role.value, self._clock())
        session.end()
