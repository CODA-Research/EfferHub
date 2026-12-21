"""Functions for posting content to Mattermost."""

from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Optional

from .crypto import decrypt_bot_token
from .models import Bot
from .mm_client import create_mm_client


logger = logging.getLogger(__name__)


def _client_for_bot(bot: Bot):
    token = decrypt_bot_token(bot.name, bot.mm_token_encrypted)
    if not token:
        raise RuntimeError(f"Could not decrypt the stored token for bot {bot.name}")
    return create_mm_client(token)


def client_for_bot(bot: Bot):
    return _client_for_bot(bot)


def post_message(bot: Bot, channel_id: str, text: str, root_id: Optional[str] = None) -> Dict[str, Any]:
    client = _client_for_bot(bot)
    return client.post_message(channel_id=channel_id, message=text, root_id=root_id)


def post_dm(bot: Bot, user_id: str, text: str) -> Dict[str, Any]:
    client = _client_for_bot(bot)
    return client.post_dm(user_id=user_id, message=text)


def publish_typing_indicator(bot: Bot, channel_id: str, root_id: Optional[str] = None) -> None:
    client = _client_for_bot(bot)
    client.publish_typing(channel_id=channel_id, parent_id=root_id)


def upload_and_post(bot: Bot, channel_id: str, file_bytes_list: Iterable[bytes], filenames: Iterable[str], message: str = "") -> Dict[str, Any]:
    client = _client_for_bot(bot)
    file_bytes: List[bytes] = list(file_bytes_list)
    names: List[str] = list(filenames)
    upload = client.upload_file(channel_id=channel_id, files=file_bytes, filenames=names)
    file_ids = upload.get("file_ids", [])
    payload: Dict[str, Any] = {
        "channel_id": channel_id,
        "message": message,
        "file_ids": file_ids,
    }
    logger.info("Posting message with %s attachments", len(file_ids))
    return client._driver.posts.create_post(options=payload)  # type: ignore[attr-defined]


def fetch_thread_messages(bot: Bot, root_post_id: str) -> List[Dict[str, Any]]:
    client = _client_for_bot(bot)
    return client.get_thread_messages(root_post_id)


def fetch_recent_channel_posts(bot: Bot, channel_id: str, per_page: int = 20) -> List[Dict[str, Any]]:
    client = _client_for_bot(bot)
    return client.get_recent_channel_posts(channel_id, per_page=per_page)


def resolve_user_handles(bot: Bot, user_ids: Iterable[str]) -> Dict[str, str]:
    client = _client_for_bot(bot)
    mapping: Dict[str, str] = {}
    for user_id in user_ids:
        uid = (user_id or "").strip()
        if not uid:
            continue
        profile = client.get_user(uid)
        if not profile:
            continue
        username = (profile.get("username") or "").strip()
        if username:
            mapping[uid] = f"@{username}"
    return mapping


