"""Encryption for OAuth tokens at rest (Requirement 13.3)."""

from __future__ import annotations

import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken


class TokenEncryptionError(Exception):
    pass


class TokenCipher:
    """Fernet-based cipher. ``key`` is a urlsafe-base64 32-byte key
    (generate with ``Fernet.generate_key()``)."""

    def __init__(self, key: str | bytes):
        try:
            self._fernet = Fernet(key)
        except (ValueError, TypeError) as exc:
            raise TokenEncryptionError("invalid token encryption key") from exc

    @classmethod
    def from_settings(cls, settings=None) -> "TokenCipher":
        from lifeos.config import get_settings

        settings = settings or get_settings()
        if settings.token_encryption_key is None:
            raise TokenEncryptionError("LIFEOS_TOKEN_ENCRYPTION_KEY is not set")
        return cls(settings.token_encryption_key.get_secret_value())

    def encrypt(self, token: dict[str, Any]) -> str:
        return self._fernet.encrypt(json.dumps(token).encode()).decode()

    def decrypt(self, ciphertext: str) -> dict[str, Any]:
        try:
            return json.loads(self._fernet.decrypt(ciphertext.encode()))
        except InvalidToken as exc:
            raise TokenEncryptionError("cannot decrypt token") from exc
