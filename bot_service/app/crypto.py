"""Helpers for encrypting and decrypting sensitive data."""

from __future__ import annotations

from cryptography.fernet import Fernet

from .config import get_settings


def _get_fernet() -> Fernet:
    settings = get_settings()
    return Fernet(settings.fernet_key.encode())


def encrypt_token(token: str) -> str:
    fernet = _get_fernet()
    return fernet.encrypt(token.encode()).decode()


def decrypt_token(token_encrypted: str) -> str:
    fernet = _get_fernet()
    return fernet.decrypt(token_encrypted.encode()).decode()


