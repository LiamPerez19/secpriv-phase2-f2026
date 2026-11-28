"""Credential hashing used when a clinician creates a patient account.

The project plan calls for argon2id (internal/auth, Jeremy). Until that lands,
this uses scrypt from the standard library -- a memory-hard KDF that is still
appropriate for password storage -- so plaintext PINs/passwords are never
written to the database (OWASP A04 / A07). Swap `hash_secret` for the auth
module's hasher when it exists; ClinicianService accepts any hasher.

Stored format: scrypt$<n>$<r>$<p>$<salt hex>$<hash hex>   (< 256 chars)
"""

import hashlib
import hmac
import secrets

_N, _R, _P = 2 ** 14, 8, 1
_SALT_BYTES = 16
_KEY_BYTES = 32


def hash_secret(secret: str) -> str:
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.scrypt(secret.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=_KEY_BYTES)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_secret(secret: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_hex, digest_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(secret.encode(), salt=bytes.fromhex(salt_hex),
                                n=int(n), r=int(r), p=int(p), dklen=len(digest_hex) // 2)
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)  # constant-time compare
