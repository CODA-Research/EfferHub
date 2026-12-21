"""Mattermost client helpers."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import httpx
from mattermostdriver import Driver

from .config import get_settings


logger = logging.getLogger(__name__)


class MattermostClient:
    """Thin wrapper around mattermostdriver with logging and helpers."""

    def __init__(self, bot_token: str) -> None:
        settings = get_settings()
        self._settings = settings
        self._driver = Driver(
            {
                "url": settings.mattermost_url.host,
                "scheme": settings.mattermost_scheme,
                "port": settings.mattermost_port,
                "token": bot_token,
                "verify": True,
                "debug": False,
            }
        )
        self._bot_token = bot_token

    def connect(self) -> None:
        logger.debug("Initializing Mattermost client")
        self._driver.login()

    def post_message(self, channel_id: str, message: str, root_id: Optional[str] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"channel_id": channel_id, "message": message}
        if root_id:
            payload["root_id"] = root_id
        logger.info("Posting message to channel %s", channel_id)
        return self._driver.posts.create_post(options=payload)

    def upload_file(self, channel_id: str, files: list[bytes], filenames: list[str]) -> Dict[str, Any]:
        logger.info("Uploading %s files to channel %s", len(files), channel_id)
        return self._driver.files.upload_file(channel_id, files=files, filenames=filenames)

    def open_dm(self, user_id: str) -> str:
        response = self._driver.channels.create_direct_message_channel([user_id])
        return response.get("id")

    def post_dm(self, user_id: str, message: str) -> Dict[str, Any]:
        channel_id = self.open_dm(user_id)
        return self.post_message(channel_id, message)

    def publish_typing(self, channel_id: str, parent_id: Optional[str] = None) -> None:
        user_id = self._driver.client.userid
        if not user_id:
            logger.debug("Skipping typing indicator: bot user id missing")
            return

        url = (
            f"{self._settings.mattermost_scheme}://{self._settings.mattermost_url.host}:"
            f"{self._settings.mattermost_port}/api/v4/users/{user_id}/typing"
        )
        payload: Dict[str, str] = {"channel_id": channel_id}
        if parent_id:
            payload["parent_id"] = parent_id

        headers = {"Authorization": f"Bearer {self._bot_token}"}
        try:
            with httpx.Client(timeout=5.0) as client:
                response = client.post(url, json=payload, headers=headers, follow_redirects=True)
                response.raise_for_status()
        except Exception:
            logger.debug("Failed to publish typing indicator for channel %s", channel_id, exc_info=True)

    def get_thread_messages(self, root_post_id: str) -> List[Dict[str, Any]]:
        try:
            thread = self._driver.posts.get_thread(root_post_id)
        except Exception:
            logger.exception("Failed to fetch thread %s", root_post_id)
            return []

        posts_map = thread.get("posts") or {}
        order = thread.get("order") or []

        if order:
            messages = [posts_map[post_id] for post_id in order if post_id in posts_map]
        else:
            messages = sorted(posts_map.values(), key=lambda post: post.get("create_at", 0))

        return messages

    def get_recent_channel_posts(self, channel_id: str, per_page: int = 20) -> List[Dict[str, Any]]:
        try:
            result = self._driver.posts.get_posts_for_channel(
                channel_id,
                params={"page": 0, "per_page": per_page},
            )
        except Exception:
            logger.exception("Failed to fetch posts for channel %s", channel_id)
            return []

        posts_map = (result or {}).get("posts") or {}
        order = (result or {}).get("order") or []
        if order:
            # Channel order is newest first. Callers expect oldest first.
            return [posts_map[post_id] for post_id in reversed(order) if post_id in posts_map]
        return sorted(posts_map.values(), key=lambda post: post.get("create_at", 0))

    def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        try:
            return self._driver.users.get_user(user_id=user_id)
        except Exception:
            logger.debug("Failed to fetch user profile for %s", user_id, exc_info=True)
            return None

    def get_channels(self) -> List[Dict[str, Any]]:
        """Get all channels the bot has access to."""
        try:
            user_id = self._driver.client.userid
            if not user_id:
                logger.error("Bot user ID not available")
                return []
            
            channel_map = {}
            teams = []
            
            # Get teams the bot is a member of
            try:
                teams = self._driver.teams.get_user_teams(user_id=user_id)
                logger.debug("Found %d teams for bot", len(teams))
            except Exception as e:
                logger.warning("Failed to get teams for user: %s", e)
            
            # Get channels for each team
            for team in teams:
                team_id = team.get("id")
                if not team_id:
                    continue
                
                # Get channels for this team (includes channels user is a member of)
                try:
                    team_channels = self._driver.channels.get_channels_for_user(
                        user_id=user_id,
                        team_id=team_id
                    )
                    for channel in team_channels:
                        channel_id = channel.get("id")
                        if channel_id:
                            channel_map[channel_id] = channel
                    logger.debug("Found %d channels in team %s", len(team_channels), team_id)
                except Exception as e:
                    logger.warning("Failed to get channels for team %s: %s", team_id, e)
                
                # Also get public channels for this team
                try:
                    public_channels = self._driver.channels.get_public_channels(team_id=team_id)
                    for channel in public_channels:
                        channel_id = channel.get("id")
                        if channel_id and channel_id not in channel_map:
                            channel_map[channel_id] = channel
                except Exception:
                    logger.debug("Could not fetch public channels for team %s", team_id)
            
            # Filter out deleted channels and sort by display name
            result = [
                ch for ch in channel_map.values()
                if not ch.get("delete_at") or ch.get("delete_at") == 0
            ]
            result = sorted(result, key=lambda c: (c.get("display_name") or c.get("name", "")).lower())
            logger.info("Fetched %d channels for bot", len(result))
            return result
        except Exception:
            logger.exception("Failed to fetch channels")
            return []


def create_mm_client(bot_token: str) -> MattermostClient:
    client = MattermostClient(bot_token=bot_token)
    client.connect()
    return client


