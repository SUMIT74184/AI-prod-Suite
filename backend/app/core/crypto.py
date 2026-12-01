"""
core/crypto.py
==============
Encrypts small secrets (webhook URLs) before they go into Postgres.

Uses Fernet (AES-128-CBC + HMAC-SHA256) with the key(s) in
SECRETS_ENCRYPTION_KEY. A database dump alone doesn't reveal the secrets.
"""

from typing import Optional

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app import config


class SecretsNotConfigured(RuntimeError):
    pass


_cache: dict = {}


def _fernet() -> MultiFernet:
    raw = config.SECRETS_ENCRYPTION_KEY
    if not raw:
        raise SecretsNotConfigured("SECRETS_ENCRYPTION_KEY is not set on the server.")
    if raw not in _cache:
        try:
            _cache.clear()
            _cache[raw] = MultiFernet([Fernet(k.strip().encode()) for k in raw.split(",") if k.strip()])
        except (ValueError, TypeError) as exc:
            raise SecretsNotConfigured("SECRETS_ENCRYPTION_KEY is not a valid Fernet key.") from exc
    return _cache[raw]


def is_configured() -> bool:
    try:
        _fernet()
        return True
    except SecretsNotConfigured:
        return False


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> Optional[str]:
    """The plain value, or None if no configured key can decrypt it (e.g. the key was rotated away)."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None
