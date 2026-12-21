"""Helpers for encrypting and decrypting sensitive data."""

from __future__ import annotations

import logging
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings


logger = logging.getLogger(__name__)


def _get_fernet() -> Fernet:
    settings = get_settings()
    return Fernet(settings.fernet_key.encode())


def encrypt_token(token: str) -> str:
    fernet = _get_fernet()
    return fernet.encrypt(token.encode()).decode()


def decrypt_token(token_encrypted: str) -> str:
    fernet = _get_fernet()
    return fernet.decrypt(token_encrypted.encode()).decode()


def decrypt_bot_token(bot_name: str, token_encrypted: str) -> Optional[str]:
    """Return the bot token, or None if the stored value cannot be decrypted."""
    try:
        return decrypt_token(token_encrypted)
    except (InvalidToken, ValueError, TypeError):
        logger.error(
            "Could not decrypt the stored token for bot %s. "
            "Skip this bot and enter a new token in the dashboard.",
            bot_name,
        )
        return None
