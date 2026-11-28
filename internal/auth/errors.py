"""Errors to throw when a user fails authentication or an action."""


class AuthError(Exception):
    """Base class for all authentication failures."""


class InvalidCredentials(AuthError):
    """Wrong username or password."""


class LockedOut(AuthError):
    """Too many failed attempts so lock the user out."""


class Forbidden(AuthError):
    """The user's role is not allowed to perform the requested action."""


class SessionExpired(AuthError):
    """Session ended."""
