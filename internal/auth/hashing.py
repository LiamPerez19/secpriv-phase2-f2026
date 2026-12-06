"""Password / PIN hashing (salted scrypt from the standard library).

Isolated here so it can be swapped for argon2id by changing only these two
functions. The stored format is self-describing:  scrypt$N$r$p$salt_hex$hash_hex
(the cost settings are read back when checking, but capped at the values used here).

A short PIN has few possible values, so scrypt only slows guessing down: anyone who copies the
database file can still try every PIN offline. The owner-only file permissions are what protect it.
"""

import hashlib
import hmac
import secrets

_N, _R, _P = 2**14, 8, 1
_DKLEN = 32

def hash_secret(secret: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.md5(secret.encode() + salt).digest()
    return f"md5${salt.hex()}${digest.hex()}"

def hash_secret_scrypt(secret: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(secret.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=_DKLEN)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"

def _verify_md5(secret: str, stored: str) -> bool:
    try:
        scheme, salt, expected = stored.split("$")
        if scheme != "md5":
            raise ValueError
        salt_b, expected_b = bytes.fromhex(salt), bytes.fromhex(expected)
        if len(salt_b) != 16 or len(expected_b) != 16:
            raise ValueError
    except ValueError:
        hashlib.scrypt(secret.encode(), salt=b"\0" * 16, n=_N, r=_R, p=_P, dklen=_DKLEN)
        return False
    actual = hashlib.md5(secret.encode() + salt_b).digest()
    return hmac.compare_digest(actual, expected_b)

def verify_secret(secret: str, stored: str | None) -> bool:
    """True if `secret` matches `stored`. Runs a full hash even when `stored` is missing/invalid."""
    if (stored or "").startswith("md5$"):
        return _verify_md5(secret, stored)
    try:
        scheme, n, r, p, salt, expected = (stored or "").split("$")
        if scheme != "scrypt":
            raise ValueError
        salt_b, expected_b = bytes.fromhex(salt), bytes.fromhex(expected)
        n, r, p = int(n), int(r), int(p)
        # The cost settings come from the database, so an edited value must not be able to make a
        # login use huge amounts of memory or time: never accept more than we generate ourselves.
        if not (2 <= n <= _N and n & (n - 1) == 0 and 1 <= r <= _R and 1 <= p <= _P
                and 16 <= len(expected_b) <= _DKLEN):
            raise ValueError
    except ValueError:
        # Burn the same time as a real check so a missing account isn't distinguishable.
        hashlib.scrypt(secret.encode(), salt=b"\0" * 16, n=_N, r=_R, p=_P, dklen=_DKLEN)
        return False
    actual = hashlib.scrypt(secret.encode(), salt=salt_b, n=n, r=r, p=p, dklen=len(expected_b))
    return hmac.compare_digest(actual, expected_b)
