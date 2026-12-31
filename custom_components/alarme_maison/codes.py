"""Hachage et vérification des codes (jamais stockés en clair)."""

import hashlib
import hmac
import secrets

ITERATIONS = 100_000


def _digest(code: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", code.encode(), bytes.fromhex(salt), ITERATIONS
    ).hex()


def hash_code(code: str) -> tuple[str, str]:
    """Retourne (sel, empreinte)."""
    salt = secrets.token_hex(16)
    return salt, _digest(code, salt)


def verify_code(code: str, salt: str, expected: str) -> bool:
    """Compare un code saisi à son empreinte."""
    return hmac.compare_digest(_digest(code, salt), expected)
