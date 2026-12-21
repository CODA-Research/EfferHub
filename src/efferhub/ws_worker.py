"""Background worker jobs for Mattermost bot processing."""

from __future__ import annotations

import asyncio
import json
import logging
import queue
import re
import ssl
import threading
import time
from datetime import datetime, timezone
from functools import lru_cache, partial
from typing import Any, Dict, List, Optional, Set

from mattermostdriver import Driver
from mattermostdriver.exceptions import InvalidOrMissingParameters
from mattermostdriver.websocket import Websocket as DriverWebsocket, log as websocket_log
from sqlmodel import Session, select
import websockets

from .config import get_settings
from .crypto import decrypt_bot_token
from .db import engine, init_db
from .llm import generate_llm_reply, strip_think_blocks
from .metrics import MESSAGES_PROCESSED
from .models import Agent, AgentOutputLog, Bot
from .posts import (
    client_for_bot,
    fetch_recent_channel_posts,
    fetch_thread_messages,
    post_message,
    publish_typing_indicator,
    resolve_user_handles,
)
from .rag import store as rag_store
from .turn_policy import RoundRobinSelector, TurnPolicy


logger = logging.getLogger(__name__)

MAX_THREAD_MESSAGES = 20
MAX_REPLY_REWRITES = 3
_ON_NEW_MESSAGE_ACTIONS = {"ignore", "cancel", "rewrite"}
_ANSWERED_POST_TTL_SECONDS = 180.0
_answered_post_ids: Dict[int, Dict[str, float]] = {}
_inflight_post_ids: Dict[int, Set[str]] = {}
_inflight_lock = threading.Lock()
# Cross-bot visibility for the same process: who is generating on a thread.
# Single-agent bots wait until multi-agent evaluators have no pending/active work
# on that thread (so Facilion can post first), and only one single-agent bot may
# generate on a thread at a time so they do not pile on after one evaluator job.
_thread_turn_lock = threading.Lock()
_thread_turn_cv = threading.Condition(_thread_turn_lock)
_thread_turns: Dict[str, Dict[int, int]] = {}  # activity_key -> {bot_id: agent_count}
# Multi-agent bots registered as serial evaluators in this process.
_serial_evaluators: Dict[int, int] = {}  # bot_id -> agent_count
# Mattermost user ids for those evaluators (so their own posts are never pending).
_serial_evaluator_user_ids: Dict[int, str] = {}  # bot_id -> user_id
# None means membership is not loaded yet. A loaded set gates only those channels.
_evaluator_channels: Dict[int, Set[str]] = {}
_activity_channels: Dict[str, str] = {}  # activity_key -> channel_id
# Posts each evaluator still needs to finish on a thread.
_evaluator_pending_posts: Dict[str, Dict[int, Set[str]]] = {}  # activity_key -> {bot_id: post_ids}
_EVALUATOR_DONE_MAX = 250
_evaluator_done_posts: Dict[str, Dict[int, Set[str]]] = {}  # activity_key -> {bot_id: post_ids}
# One single-agent generator at a time per thread.
_single_agent_slot: Dict[str, int] = {}  # activity_key -> bot_id
_EVALUATOR_WAIT_TIMEOUT_SECONDS = 900.0
_MENTION_RE = re.compile(r"@([A-Za-z0-9._\-]+)")
SET_SYSTEM_PROMPT_CMD = "SET_SYSTEM_PROMPT"
GET_SYSTEM_PROMPT_CMD = "GET_SYSTEM_PROMPT"


def _utc_now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _channel_ids_for_driver(driver: Driver, user_id: str) -> Optional[Set[str]]:
    """Channels this user belongs to. None when the membership lookup fails."""
    try:
        teams = driver.teams.get_user_teams(user_id) or []
    except Exception:
        logger.exception("Failed to list teams for user %s", user_id)
        return None
    channel_ids: Set[str] = set()
    for team in teams:
        team_id = team.get("id")
        if not team_id:
            continue
        try:
            channels = driver.channels.get_channels_for_user(user_id, team_id) or []
        except Exception:
            logger.exception("Failed to list channels for user %s in team %s", user_id, team_id)
            return None
        for channel in channels:
            channel_id = channel.get("id")
            if channel_id and not channel.get("delete_at"):
                channel_ids.add(str(channel_id))
    return channel_ids


def thread_activity_key(channel_id: str, thread_root_id: Optional[str]) -> str:
    if thread_root_id:
        return f"thread:{thread_root_id}"
    return f"channel:{channel_id}"


def is_serial_evaluator(agent_count: int) -> bool:
    """Multi-agent bots evaluate posts in order and gate single-agent replies."""
    return agent_count > 1


def register_serial_evaluator(bot_id: int, agent_count: int, user_id: Optional[str] = None) -> None:
    if not is_serial_evaluator(agent_count):
        return
    with _thread_turn_cv:
        _serial_evaluators[bot_id] = agent_count
        if user_id:
            _serial_evaluator_user_ids[bot_id] = str(user_id)
        _thread_turn_cv.notify_all()


def unregister_serial_evaluator(bot_id: int) -> None:
    with _thread_turn_cv:
        _serial_evaluators.pop(bot_id, None)
        _serial_evaluator_user_ids.pop(bot_id, None)
        _evaluator_channels.pop(bot_id, None)
        for bucket in _evaluator_pending_posts.values():
            bucket.pop(bot_id, None)
        for bucket in _evaluator_done_posts.values():
            bucket.pop(bot_id, None)
        for key, holder in list(_single_agent_slot.items()):
            if holder == bot_id:
                _single_agent_slot.pop(key, None)
        _thread_turn_cv.notify_all()


def _is_evaluator_author(author_user_id: Optional[str]) -> bool:
    if not author_user_id:
        return False
    author = str(author_user_id)
    return any(uid == author for uid in _serial_evaluator_user_ids.values())


def set_evaluator_channels(bot_id: int, channel_ids: Set[str]) -> None:
    """Record the channels this evaluator can see. Others do not wait elsewhere."""
    with _thread_turn_cv:
        if bot_id not in _serial_evaluators:
            return
        _evaluator_channels[bot_id] = {str(channel_id) for channel_id in channel_ids}
        for activity_key, pending_bucket in list(_evaluator_pending_posts.items()):
            channel_id = _activity_channels.get(activity_key)
            if channel_id and channel_id not in _evaluator_channels[bot_id]:
                pending_bucket.pop(bot_id, None)
                if not pending_bucket:
                    _evaluator_pending_posts.pop(activity_key, None)
        _thread_turn_cv.notify_all()


def note_evaluator_channel(bot_id: int, channel_id: Optional[str]) -> None:
    if not channel_id:
        return
    with _thread_turn_cv:
        channels = _evaluator_channels.get(bot_id)
        if channels is None or str(channel_id) in channels:
            return
        channels.add(str(channel_id))
        _thread_turn_cv.notify_all()


def forget_evaluator_channel(bot_id: int, channel_id: Optional[str]) -> None:
    if not channel_id:
        return
    key = str(channel_id)
    with _thread_turn_cv:
        channels = _evaluator_channels.get(bot_id)
        if channels is not None:
            channels.discard(key)
        for activity_key, pending_bucket in list(_evaluator_pending_posts.items()):
            if _activity_channels.get(activity_key) != key:
                continue
            pending_bucket.pop(bot_id, None)
            if not pending_bucket:
                _evaluator_pending_posts.pop(activity_key, None)
        _thread_turn_cv.notify_all()


def _evaluators_for_channel(channel_id: Optional[str]) -> List[int]:
    selected: List[int] = []
    for bot_id in _serial_evaluators:
        channels = _evaluator_channels.get(bot_id)
        if channels is None or not channel_id or str(channel_id) in channels:
            selected.append(bot_id)
    return selected


def note_post_awaiting_evaluators(
    activity_key: str,
    post_id: Optional[str],
    author_user_id: Optional[str] = None,
    channel_id: Optional[str] = None,
) -> None:
    """Mark a post as needing multi-agent evaluation (idempotent).

    Posts authored by serial evaluators are never pending — those bots skip their
    own websocket events, so a pending flag would deadlock every other bot.
    An evaluator that is not a member of the channel is not marked pending.
    """
    if not activity_key or not post_id:
        return
    key = str(post_id)
    with _thread_turn_cv:
        if not _serial_evaluators:
            return
        if channel_id:
            _activity_channels[activity_key] = str(channel_id)
        evaluators = _evaluators_for_channel(channel_id)
        if _is_evaluator_author(author_user_id):
            # Record as done so a later note without author also stays clear.
            for bot_id in evaluators:
                done_bucket = _evaluator_done_posts.setdefault(activity_key, {})
                done = done_bucket.setdefault(bot_id, set())
                done.add(key)
                pending_bucket = _evaluator_pending_posts.get(activity_key) or {}
                pending = pending_bucket.get(bot_id)
                if pending and key in pending:
                    pending.discard(key)
                    if not pending:
                        pending_bucket.pop(bot_id, None)
                    if not pending_bucket:
                        _evaluator_pending_posts.pop(activity_key, None)
            _thread_turn_cv.notify_all()
            return
        changed = False
        for bot_id in evaluators:
            done = _evaluator_done_posts.get(activity_key, {}).get(bot_id) or set()
            if key in done:
                continue
            pending = _evaluator_pending_posts.setdefault(activity_key, {}).setdefault(bot_id, set())
            if key not in pending:
                pending.add(key)
                changed = True
        if changed:
            logger.info(
                "Post %s awaiting evaluators on %s pending=%s",
                key,
                activity_key,
                {str(bid): sorted(pids) for bid, pids in (_evaluator_pending_posts.get(activity_key) or {}).items()},
                extra={
                    "activity_key": activity_key,
                    "trigger_post_id": key,
                    "evaluator_pending": {
                        str(bid): sorted(pids)
                        for bid, pids in (_evaluator_pending_posts.get(activity_key) or {}).items()
                    },
                    "timestamp": _utc_now_iso(),
                },
            )
            _thread_turn_cv.notify_all()


def mark_evaluator_finished(bot_id: int, activity_key: str, post_id: Optional[str]) -> None:
    """Clear one evaluator pending post after it has been handled or skipped."""
    if not activity_key or not post_id or bot_id not in _serial_evaluators:
        return
    key = str(post_id)
    with _thread_turn_cv:
        pending_bucket = _evaluator_pending_posts.get(activity_key)
        if pending_bucket is not None:
            pending = pending_bucket.get(bot_id)
            if pending is not None:
                pending.discard(key)
                if not pending:
                    pending_bucket.pop(bot_id, None)
            if not pending_bucket:
                _evaluator_pending_posts.pop(activity_key, None)
        done_bucket = _evaluator_done_posts.setdefault(activity_key, {})
        done = done_bucket.setdefault(bot_id, set())
        done.add(key)
        if len(done) > _EVALUATOR_DONE_MAX:
            # Drop an arbitrary older half to bound memory.
            for old in list(done)[: len(done) - _EVALUATOR_DONE_MAX // 2]:
                done.discard(old)
        logger.info(
            "Bot %s finished evaluator post %s on %s pending=%s",
            bot_id,
            key,
            activity_key,
            {str(bid): sorted(pids) for bid, pids in (_evaluator_pending_posts.get(activity_key) or {}).items()},
            extra={
                "bot_id": bot_id,
                "activity_key": activity_key,
                "trigger_post_id": key,
                "evaluator_pending": {
                    str(bid): sorted(pids)
                    for bid, pids in (_evaluator_pending_posts.get(activity_key) or {}).items()
                },
                "timestamp": _utc_now_iso(),
            },
        )
        _thread_turn_cv.notify_all()


def _evaluator_pending_on_thread(activity_key: str, exclude_bot_id: int) -> List[int]:
    """Evaluators that still have any unfinished posts on this thread."""
    pending = _evaluator_pending_posts.get(activity_key) or {}
    return [
        bot_id
        for bot_id, posts in pending.items()
        if bot_id != exclude_bot_id and bot_id in _serial_evaluators and posts
    ]


def _evaluators_active_on_thread(activity_key: str, exclude_bot_id: int) -> List[int]:
    busy = _thread_turns.get(activity_key) or {}
    return [
        bot_id
        for bot_id, agent_count in busy.items()
        if bot_id != exclude_bot_id and agent_count > 1
    ]


def _single_agent_blockers(
    activity_key: str,
    bot_id: int,
    trigger_post_id: Optional[str],
) -> Dict[str, List[int]]:
    """Why a single-agent bot must keep waiting on this thread."""
    active = _evaluators_active_on_thread(activity_key, bot_id)
    pending = _evaluator_pending_on_thread(activity_key, bot_id)
    # Also require the specific trigger to be finished (covers races before pending drains).
    trigger_blockers: List[int] = []
    if trigger_post_id:
        key = str(trigger_post_id)
        pending_map = _evaluator_pending_posts.get(activity_key) or {}
        for evaluator_id in _serial_evaluators:
            if evaluator_id == bot_id:
                continue
            if key in (pending_map.get(evaluator_id) or set()):
                trigger_blockers.append(evaluator_id)
    holder = _single_agent_slot.get(activity_key)
    slot_blockers = [holder] if holder is not None and holder != bot_id else []
    return {
        "evaluator_active": active,
        "evaluator_pending": pending,
        "trigger_pending": trigger_blockers,
        "single_agent_slot": slot_blockers,
    }


def begin_thread_turn(
    bot_id: int,
    agent_count: int,
    activity_key: str,
    trigger_post_id: Optional[str] = None,
    skip_evaluator_wait: bool = False,
) -> None:
    """Register this bot on the thread.

    Single-agent bots wait until evaluators are idle on the thread (no active job
    and no pending posts), then take the single-agent slot so only one debater
    generates at a time. After that debater finishes, the next one waits for
    evaluators again (including the new post).
    """
    wait_deadline = time.monotonic() + _EVALUATOR_WAIT_TIMEOUT_SECONDS
    with _thread_turn_cv:
        if agent_count <= 1 and skip_evaluator_wait:
            _single_agent_slot[activity_key] = bot_id
        elif agent_count <= 1:
            while True:
                reasons = _single_agent_blockers(activity_key, bot_id, trigger_post_id)
                blockers = (
                    reasons["evaluator_active"]
                    or reasons["evaluator_pending"]
                    or reasons["trigger_pending"]
                    or reasons["single_agent_slot"]
                )
                if not blockers:
                    _single_agent_slot[activity_key] = bot_id
                    break
                if time.monotonic() >= wait_deadline:
                    logger.warning(
                        "Bot %s timed out waiting on %s for post %s reasons=%s",
                        bot_id,
                        activity_key,
                        trigger_post_id,
                        reasons,
                    )
                    _single_agent_slot[activity_key] = bot_id
                    break
                logger.info(
                    "Bot %s waiting on %s for post %s before resuming reasons=%s",
                    bot_id,
                    activity_key,
                    trigger_post_id,
                    reasons,
                    extra={
                        "bot_id": bot_id,
                        "activity_key": activity_key,
                        "trigger_post_id": trigger_post_id,
                        "wait_reasons": reasons,
                        "thread_turns": dict(_thread_turns.get(activity_key) or {}),
                        "evaluator_pending": {
                            str(bid): sorted(pids)
                            for bid, pids in (_evaluator_pending_posts.get(activity_key) or {}).items()
                        },
                        "single_agent_slot": _single_agent_slot.get(activity_key),
                        "timestamp": _utc_now_iso(),
                    },
                )
                _thread_turn_cv.wait(timeout=5.0)
        _thread_turns.setdefault(activity_key, {})[bot_id] = agent_count
        logger.info(
            "Bot %s started thread turn on %s (agents=%s)",
            bot_id,
            activity_key,
            agent_count,
            extra={
                "bot_id": bot_id,
                "activity_key": activity_key,
                "agent_count": agent_count,
                "trigger_post_id": trigger_post_id,
                "thread_turns": dict(_thread_turns.get(activity_key) or {}),
                "evaluator_pending": {
                    str(bid): sorted(pids)
                    for bid, pids in (_evaluator_pending_posts.get(activity_key) or {}).items()
                },
                "single_agent_slot": _single_agent_slot.get(activity_key),
                "timestamp": _utc_now_iso(),
            },
        )


def end_thread_turn(bot_id: int, activity_key: str) -> None:
    """Clear this bot from the thread registry and wake anyone waiting."""
    with _thread_turn_cv:
        bucket = _thread_turns.get(activity_key)
        if bucket is not None:
            bucket.pop(bot_id, None)
            if not bucket:
                _thread_turns.pop(activity_key, None)
        if _single_agent_slot.get(activity_key) == bot_id:
            _single_agent_slot.pop(activity_key, None)
        logger.info(
            "Bot %s ended thread turn on %s",
            bot_id,
            activity_key,
            extra={
                "bot_id": bot_id,
                "activity_key": activity_key,
                "thread_turns": dict(_thread_turns.get(activity_key) or {}),
                "evaluator_pending": {
                    str(bid): sorted(pids)
                    for bid, pids in (_evaluator_pending_posts.get(activity_key) or {}).items()
                },
                "single_agent_slot": _single_agent_slot.get(activity_key),
                "timestamp": _utc_now_iso(),
            },
        )
        _thread_turn_cv.notify_all()


def reset_thread_turns_for_tests() -> None:
    with _thread_turn_cv:
        _thread_turns.clear()
        _serial_evaluators.clear()
        _serial_evaluator_user_ids.clear()
        _evaluator_pending_posts.clear()
        _evaluator_done_posts.clear()
        _evaluator_channels.clear()
        _activity_channels.clear()
        _single_agent_slot.clear()
        _thread_turn_cv.notify_all()


def claim_inflight_post(bot_id: int, post_id: Optional[str]) -> bool:
    """Mark a post as being processed. False when another job already owns it."""
    if not post_id:
        return True
    key = str(post_id)
    with _inflight_lock:
        bucket = _inflight_post_ids.setdefault(bot_id, set())
        if key in bucket:
            return False
        bucket.add(key)
        return True


def release_inflight_post(bot_id: int, post_id: Optional[str]) -> None:
    if not post_id:
        return
    with _inflight_lock:
        bucket = _inflight_post_ids.get(bot_id)
        if not bucket:
            return
        bucket.discard(str(post_id))
        if not bucket:
            _inflight_post_ids.pop(bot_id, None)


def post_inflight(bot_id: int, post_id: Optional[str]) -> bool:
    if not post_id:
        return False
    with _inflight_lock:
        bucket = _inflight_post_ids.get(bot_id)
        return bool(bucket and str(post_id) in bucket)


def thread_usernames_from_labels(user_labels: Dict[str, str]) -> Set[str]:
    """Usernames (no @) of people who already posted in the thread."""
    names: Set[str] = set()
    for label in user_labels.values():
        handle = (label or "").strip()
        if handle.startswith("@"):
            handle = handle[1:]
        handle = handle.strip()
        if handle:
            names.add(handle.casefold())
    return names


def sanitize_reply_mentions(text: str, allowed_usernames: Set[str]) -> str:
    """Drop @ from names that are not usernames of people who posted in the thread."""
    if not text:
        return text
    allowed = {name.casefold().lstrip("@") for name in allowed_usernames if name}

    def _replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name.casefold() in allowed:
            return match.group(0)
        return name

    return _MENTION_RE.sub(_replace, text)


class ClientWebsocket(DriverWebsocket):
    async def connect(self, event_handler):  # type: ignore[override]
        scheme = "wss://"
        ssl_context = None

        if self.options.get("scheme") != "https":
            scheme = "ws://"
        else:
            ssl_context = ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH)
            if not self.options.get("verify", True):
                ssl_context.check_hostname = False
                ssl_context.verify_mode = ssl.CERT_NONE  # type: ignore[assignment]

        url = "{scheme}{url}:{port}{basepath}/websocket".format(
            scheme=scheme,
            url=self.options["url"],
            port=str(self.options["port"]),
            basepath=self.options.get("basepath", "/api/v4"),
        )

        self._alive = True

        while True:
            try:
                kw_args = self.options.get("websocket_kw_args") or {}
                # Filter out None values from kw_args that might cause issues
                filtered_kw_args = {k: v for k, v in kw_args.items() if v is not None}
                
                # Use websockets.connect() - in v15.0.1, this is a class that works as async context manager
                # or can be awaited directly. The original code used websockets.connect() which should work
                # when called from within a running event loop (via loop.run_until_complete)
                websocket = await websockets.connect(url, ssl=ssl_context, **filtered_kw_args)
                
                await self._authenticate_websocket(websocket, event_handler)
                while self._alive:
                    try:
                        await self._start_loop(websocket, event_handler)
                    except websockets.ConnectionClosedError:
                        break
                if (not self.options.get("keepalive")) or (not self._alive):
                    break
            except Exception as exc:  # pragma: no cover - logging mirrors upstream
                websocket_log.warning("Failed to establish websocket connection: %s", exc)
                await asyncio.sleep(self.options.get("keepalive_delay", 5))



def _load_bot(session: Session, bot_id: int) -> Optional[Bot]:
    return session.get(Bot, bot_id)


def _load_agents(session: Session, bot_id: int) -> List[Agent]:
    statement = select(Agent).where(Agent.bot_id == bot_id).order_by(Agent.order_index, Agent.id)
    return list(session.exec(statement))


_ABSTAIN_REPLIES = {"no_intervention", "[no_intervention]", "no intervention"}


def _normalize_message(text: str) -> str:
    return " ".join((text or "").casefold().split()).strip("`\"'")


def _json_object(text: str) -> Optional[dict]:
    """Parse a JSON object, including one wrapped in a markdown fence."""
    candidate = (text or "").strip()
    if candidate.startswith("```"):
        lines = candidate.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        candidate = "\n".join(lines).strip()
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _turn_says_silent(text: str) -> bool:
    """True when a turn-taking agent returned {"speak": false}."""
    payload = _json_object(text)
    return bool(payload) and payload.get("speak") is False


def _is_abstain(text: str) -> bool:
    """A chain can decline to post. That token is not a channel message."""
    compact = (text or "").strip()
    if _normalize_message(compact) in _ABSTAIN_REPLIES:
        return True
    payload = _json_object(compact)
    if not payload:
        return False
    if payload.get("intervention_needed") is False:
        return True
    return payload.get("speak") is False


def repeats_own_previous_message(posts: List[Dict[str, Any]], bot_user_id: Optional[str], reply_text: str) -> bool:
    """True when this text is the same as the bot's latest message in the thread."""
    if not bot_user_id:
        return False
    target = _normalize_message(reply_text)
    if not target:
        return False
    own = [
        post
        for post in posts
        if str(post.get("user_id") or "") == str(bot_user_id) and _normalize_message(post.get("message") or "")
    ]
    if not own:
        return False
    own.sort(key=lambda post: post.get("create_at") or 0)
    return _normalize_message(own[-1].get("message") or "") == target


def _build_agent_reply(agent: Agent, message: str) -> str:
    _ = agent
    return message.strip()


def _speaker_label(
    author_id: Optional[str],
    *,
    bot_user_id: Optional[str],
    user_labels: Optional[Dict[str, str]] = None,
) -> str:
    """Human-readable author for history lines: bare username, never a bare user id."""
    if bot_user_id and author_id and str(author_id) == str(bot_user_id):
        return "Assistant"
    label = (user_labels or {}).get(str(author_id or ""))
    if label:
        return str(label).lstrip("@").strip() or f"User({author_id})"
    if author_id:
        return f"User({author_id})"
    return "User(unknown)"


def _build_thread_history(
    thread_posts: List[Dict[str, Any]],
    *,
    bot_user_id: Optional[str],
    trigger_post_id: Optional[str] = None,
    user_labels: Optional[Dict[str, str]] = None,
    history_limit: int = MAX_THREAD_MESSAGES,
    include_trigger: bool = True,
) -> str:
    """Format thread posts as `username: message` for every line.

    Authors must be visible: unlabeled history makes models invent names (e.g. blame
    whoever was mentioned inside the text). The trigger post is included by default
    so the message being answered also carries its author.
    """
    if not thread_posts:
        return ""

    relevant_posts = thread_posts[-history_limit:]
    history_lines: List[str] = []

    for post in relevant_posts:
        if (
            not include_trigger
            and trigger_post_id
            and post.get("id") == trigger_post_id
        ):
            continue

        message = (post.get("message") or "").strip()
        if not message:
            continue

        sanitized = message.replace("{RAG}", "").strip()
        if not sanitized:
            continue

        speaker = _speaker_label(
            post.get("user_id"),
            bot_user_id=bot_user_id,
            user_labels=user_labels,
        )
        history_lines.append(f"{speaker}: {sanitized}")

    if len(history_lines) > history_limit:
        history_lines = history_lines[-history_limit:]

    return "\n".join(history_lines)


def label_user_message(
    text: str,
    *,
    author_user_id: Optional[str],
    bot_user_id: Optional[str],
    user_labels: Optional[Dict[str, str]] = None,
) -> str:
    """Prefix the current message with its author's username for the LLM."""
    body = (text or "").strip()
    if not body:
        return body
    speaker = _speaker_label(
        author_user_id,
        bot_user_id=bot_user_id,
        user_labels=user_labels,
    )
    if body.lower().startswith(f"{speaker.lower()}:"):
        return body
    return f"{speaker}: {body}"


def _should_trigger_rag(agent: Agent, text: str) -> bool:
    prompt = (agent.prompt_text or "").upper()
    return "<ADDITIONAL_CONTEXT>" in prompt


def _gather_rag_context(bot_id: int, text: str) -> List[Dict[str, str]]:
    settings = get_settings()
    if not settings.rag_enabled:
        return []
    return rag_store.query(bot_id, text, top_k=settings.rag_top_k)


def _fit_rag_query(pieces: List[str], budget: int) -> str:
    """Keep the newest text, then add older turns while they fit the embedder."""
    chosen: List[str] = []
    used = 0
    for piece in reversed(pieces):
        compact = " ".join(piece.split()).strip()
        if not compact:
            continue
        if not chosen:
            chosen.append(compact[-budget:] if len(compact) > budget else compact)
            used = len(chosen[0])
            continue
        extra = len(compact) + 1
        if used + extra > budget:
            break
        chosen.append(compact)
        used += extra
    chosen.reverse()
    return " ".join(chosen)


def _build_rag_query_text(
    thread_posts: List[Dict[str, Any]],
    fallback_text: str,
    *,
    history_limit: int,
) -> str:
    settings = get_settings()
    budget = min(max(int(settings.rag_query_max_chars), 256), 4000)
    if not thread_posts:
        return _fit_rag_query([fallback_text], budget)

    relevant_posts = thread_posts[-max(history_limit, 1) :]
    pieces: List[str] = []
    for post in relevant_posts:
        message = (post.get("message") or "").strip().replace("{RAG}", "").strip()
        if message:
            pieces.append(message)
    if not pieces:
        return _fit_rag_query([fallback_text], budget)
    return _fit_rag_query(pieces, budget)


def _extract_mention_user_ids(*mention_payloads: Any) -> Set[str]:
    mention_ids: Set[str] = set()
    for payload in mention_payloads:
        if not payload:
            continue

        if isinstance(payload, dict):
            candidate = payload.get("id") or payload.get("user_id")
            if isinstance(candidate, str):
                mention_ids.add(candidate)
            continue

        if isinstance(payload, (list, tuple, set)):
            for item in payload:
                mention_ids.update(_extract_mention_user_ids(item))
            continue

        if isinstance(payload, str):
            # Mattermost may provide comma-delimited mention IDs.
            parts = [item.strip() for item in payload.split(",") if item.strip()]
            if parts:
                mention_ids.update(parts)
            else:
                mention_ids.add(payload)

    return mention_ids


def _normalize_handle(name: str) -> str:
    return name.lower().lstrip("@").strip()


def _mention_aliases(name: str) -> Set[str]:
    base = _normalize_handle(name)
    if not base:
        return set()
    aliases = {
        base,
        base.replace(" ", "_"),
        base.replace(" ", ""),
        base.replace(".", "_"),
        base.replace(".", ""),
        base.replace(" ", "_").replace(".", "_"),
        base.replace(" ", "").replace(".", ""),
    }
    return {alias for alias in aliases if alias}


def _is_bot_mentioned(
    bot: Bot,
    text: str,
    mentioned_user_ids: Set[str],
    bot_user_id: Optional[str],
) -> bool:
    if bot_user_id and bot_user_id in mentioned_user_ids:
        return True

    handles = _mention_aliases(bot.name)
    if not handles:
        return False

    text_lower = text.lower()
    for handle in handles:
        if f"@{handle}" in text_lower:
            return True

    return False


def _extract_system_prompt_command(text: str) -> tuple[Optional[str], str]:
    upper_text = (text or "").upper()
    set_idx = upper_text.find(SET_SYSTEM_PROMPT_CMD)
    get_idx = upper_text.find(GET_SYSTEM_PROMPT_CMD)

    if set_idx == -1 and get_idx == -1:
        return None, ""

    if get_idx != -1 and (set_idx == -1 or get_idx < set_idx):
        return GET_SYSTEM_PROMPT_CMD, ""

    payload_start = set_idx + len(SET_SYSTEM_PROMPT_CMD)
    payload = text[payload_start:] if payload_start <= len(text) else ""
    # Allow "@bot SET_SYSTEM_PROMPT <prompt>" while preserving formatting/newlines after the command.
    if payload.startswith(" "):
        payload = payload[1:]
    return SET_SYSTEM_PROMPT_CMD, payload


def thread_reply_count(posts: List[Dict[str, Any]], thread_root_id: Optional[str]) -> int:
    """Count replies already in the thread. The opening post is not a reply."""
    if not thread_root_id:
        return 0
    root_id = str(thread_root_id)
    count = 0
    for post in posts:
        if str(post.get("id") or "") == root_id:
            continue
        if (post.get("type") or "").lower().startswith("system_"):
            continue
        count += 1
    return count


def _decayed_reply_probability(bot: Bot, thread_root_id: Optional[str]) -> int:
    base = int(bot.reply_probability or 0)
    limit = int(getattr(bot, "reply_decay_limit", 0) or 0)
    if limit <= 0 or not thread_root_id:
        return base
    try:
        posts = fetch_thread_messages(bot, thread_root_id)
    except Exception:
        logger.exception("Bot %s could not count thread replies; using the full reply chance", bot.id)
        return base
    reply_count = thread_reply_count(posts, thread_root_id)
    decayed = TurnPolicy.decayed_probability(base, reply_count, limit)
    logger.info(
        "Bot %s reply chance is %s%% with %s of %s replies already in thread %s",
        bot.id,
        decayed,
        reply_count,
        limit,
        thread_root_id,
    )
    return decayed


def postable_root_id(post: Optional[Dict[str, Any]]) -> Optional[str]:
    """Id Mattermost will accept as RootId. None when that post is gone."""
    if not post:
        return None
    if int(post.get("delete_at") or 0) > 0:
        return None
    parent = str(post.get("root_id") or "").strip()
    if parent:
        return parent
    own_id = str(post.get("id") or "").strip()
    return own_id or None


def _postable_thread_root(bot: Bot, thread_root_id: str) -> Optional[str]:
    """Resolve a post to a root that can still be replied under.

    None means the post was deleted. A lookup failure keeps the original id
    so a brief Mattermost error does not drop the reply.
    """
    from mattermostdriver.exceptions import ResourceNotFound

    client = client_for_bot(bot)
    try:
        thread = client._driver.posts.get_thread(thread_root_id)
    except ResourceNotFound:
        return None
    except Exception:
        logger.debug("Could not check thread %s before replying", thread_root_id, exc_info=True)
        return thread_root_id
    posts = (thread or {}).get("posts") or {}
    resolved = postable_root_id(posts.get(thread_root_id))
    if resolved is None and thread_root_id not in posts:
        return None
    return resolved or thread_root_id


def _outbound_root_id(bot: Bot, thread_root_id: Optional[str]) -> Optional[str]:
    """Thread replies stay under the triggering post. Otherwise post a new channel message."""
    if getattr(bot, "reply_in_thread", True):
        return thread_root_id
    return None


def on_new_message_action(bot: Bot) -> str:
    action = getattr(bot, "on_new_message", None)
    if action in _ON_NEW_MESSAGE_ACTIONS:
        return action
    if getattr(bot, "cancel_on_new_message", False):
        return "cancel"
    return "ignore"


def merge_posts(*groups: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_id: Dict[str, Dict[str, Any]] = {}
    for group in groups:
        for post in group or []:
            post_id = post.get("id")
            if post_id:
                by_id[str(post_id)] = post
    return sorted(by_id.values(), key=lambda post: post.get("create_at") or 0)


def newer_user_posts(
    posts: List[Dict[str, Any]],
    trigger_post_id: Optional[str],
    bot_user_id: Optional[str],
) -> List[Dict[str, Any]]:
    """Posts from other people that arrived after the message the bot is answering."""
    if not trigger_post_id:
        return []
    trigger = next((post for post in posts if post.get("id") == trigger_post_id), None)
    if not trigger:
        return []
    trigger_ts = trigger.get("create_at") or 0
    newer: List[Dict[str, Any]] = []
    for post in posts:
        if post.get("id") == trigger_post_id:
            continue
        if bot_user_id and str(post.get("user_id") or "") == str(bot_user_id):
            continue
        if (post.get("type") or "").lower().startswith("system_"):
            continue
        message = (post.get("message") or "").strip()
        if not message:
            continue
        if _extract_system_prompt_command(message)[0]:
            continue
        if (post.get("create_at") or 0) > trigger_ts:
            newer.append(post)
    newer.sort(key=lambda post: post.get("create_at") or 0)
    return newer


def remember_answered_posts(bot_id: int, post_ids: Set[str]) -> None:
    now = time.monotonic()
    bucket = _answered_post_ids.setdefault(bot_id, {})
    for post_id in post_ids:
        if post_id:
            bucket[str(post_id)] = now
    for post_id, seen_at in list(bucket.items()):
        if now - seen_at > _ANSWERED_POST_TTL_SECONDS:
            del bucket[post_id]


def post_already_answered(bot_id: int, post_id: Optional[str]) -> bool:
    if not post_id:
        return False
    bucket = _answered_post_ids.get(bot_id)
    if not bucket:
        return False
    seen_at = bucket.get(str(post_id))
    if seen_at is None:
        return False
    if time.monotonic() - seen_at > _ANSWERED_POST_TTL_SECONDS:
        del bucket[str(post_id)]
        return False
    return True


def post_should_skip_enqueue(bot_id: int, post_id: Optional[str]) -> bool:
    """True when this post is already answered or currently being processed."""
    return post_already_answered(bot_id, post_id) or post_inflight(bot_id, post_id)


def _thread_queue_key(channel_id: str, thread_root_id: Optional[str], post_id: Optional[str]) -> str:
    """Queue key per bot per thread (channel/post fallback when there is no thread)."""
    if thread_root_id:
        return f"thread:{thread_root_id}"
    if post_id:
        return f"post:{post_id}"
    return f"channel:{channel_id}"


def enqueue_bot_reply_job(
    *,
    bot_id: int,
    agent_count: int,
    job: Dict[str, Any],
    pending_by_thread: Dict[str, List[Dict[str, Any]]],
    wake_queue: "queue.Queue[Any]",
    pending_lock: threading.Lock,
) -> str:
    """Enqueue a reply job FIFO per thread for every bot.

    Returns one of: skipped, duplicate, enqueued.
    """
    post_id = job.get("post_id")
    channel_id = str(job.get("channel_id") or "")
    thread_root_id = job.get("thread_root_id")
    thread_key = _thread_queue_key(channel_id, thread_root_id, post_id)
    activity_key = thread_activity_key(channel_id, thread_root_id)
    serial = is_serial_evaluator(agent_count)
    post_key = str(post_id) if post_id else None
    author_user_id = job.get("author_user_id")

    # A 1:1 chat has no group evaluator in the channel, so waiting would stall the reply.
    if not job.get("is_direct_message"):
        note_post_awaiting_evaluators(
            activity_key,
            post_key,
            author_user_id=author_user_id,
            channel_id=channel_id or None,
        )

    if post_should_skip_enqueue(bot_id, post_id):
        logger.info(
            "Bot %s skipping enqueue for post %s (already answered or in flight)",
            bot_id,
            post_id,
        )
        if serial:
            mark_evaluator_finished(bot_id, activity_key, post_key)
        return "skipped"

    job = dict(job)
    job["activity_key"] = activity_key
    job["serial_evaluate"] = serial

    with pending_lock:
        if post_id:
            for jobs in pending_by_thread.values():
                for existing in jobs:
                    if existing.get("post_id") == post_id:
                        logger.info(
                            "Bot %s skipping duplicate waiting post %s",
                            bot_id,
                            post_id,
                        )
                        return "duplicate"

        pending_by_thread.setdefault(thread_key, []).append(job)
        waiting = sum(len(jobs) for jobs in pending_by_thread.values())
        wake_queue.put(thread_key)

    logger.info(
        "Bot %s enqueued post %s on %s FIFO (%s jobs waiting)",
        bot_id,
        post_id,
        thread_key,
        waiting,
    )
    return "enqueued"


def take_next_thread_job(
    *,
    thread_key: str,
    pending_by_thread: Dict[str, List[Dict[str, Any]]],
    wake_queue: "queue.Queue[Any]",
    pending_lock: threading.Lock,
) -> Optional[Dict[str, Any]]:
    """Pop the next job for a thread. Re-wake when FIFO work remains."""
    with pending_lock:
        bucket = pending_by_thread.get(thread_key)
        if not bucket:
            pending_by_thread.pop(thread_key, None)
            return None
        job = bucket.pop(0)
        if bucket:
            wake_queue.put(thread_key)
        else:
            pending_by_thread.pop(thread_key, None)
        return job


def finish_serial_reply_job(bot_id: int, agent_count: int, job: Optional[Dict[str, Any]]) -> None:
    """Mark an evaluator post finished after the job completes or is skipped."""
    if not job or not job.get("serial_evaluate"):
        return
    activity_key = str(job.get("activity_key") or "")
    post_id = job.get("post_id")
    if not activity_key:
        return
    mark_evaluator_finished(bot_id, activity_key, post_id)


def context_scope(bot: Bot) -> str:
    scope = getattr(bot, "context_scope", None)
    if scope == "channel":
        return "channel"
    return "thread"


def posts_in_scope(
    posts: List[Dict[str, Any]],
    *,
    scope: str,
    thread_root_id: Optional[str],
) -> List[Dict[str, Any]]:
    """Thread scope keeps the answered thread. Channel scope keeps the wider conversation."""
    if scope != "thread" or not thread_root_id:
        return merge_posts(posts)
    root_id = str(thread_root_id)
    visible = [
        post
        for post in posts
        if str(post.get("id") or "") == root_id or str(post.get("root_id") or "") == root_id
    ]
    return merge_posts(visible)


def _posts_for_interrupt(bot: Bot, channel_id: str, thread_root_id: Optional[str]) -> List[Dict[str, Any]]:
    posts: List[Dict[str, Any]] = []
    if thread_root_id:
        try:
            posts = fetch_thread_messages(bot, thread_root_id)
        except Exception:
            logger.exception("Failed to refresh thread %s while checking for newer messages", thread_root_id)
            posts = []
    if context_scope(bot) == "channel" and channel_id:
        try:
            posts = merge_posts(posts, fetch_recent_channel_posts(bot, channel_id, per_page=MAX_THREAD_MESSAGES))
        except Exception:
            logger.exception("Failed to refresh channel %s while checking for newer messages", channel_id)
    return posts_in_scope(posts, scope=context_scope(bot), thread_root_id=thread_root_id)


def _load_turn_context(
    bot: Bot,
    *,
    channel_id: str,
    thread_root_id: Optional[str],
    trigger_post_id: Optional[str],
    original_message: str,
    bot_user_id: Optional[str],
    history_limit: int,
    author_user_id: Optional[str] = None,
) -> tuple[str, str, Set[str], str]:
    """Return history, rag query, allowed usernames, and author-labeled current message."""
    posts: List[Dict[str, Any]] = []
    if thread_root_id:
        try:
            posts = fetch_thread_messages(bot, thread_root_id)
        except Exception:
            logger.exception("Failed to load thread history for bot %s", bot.id)
            posts = []
    if context_scope(bot) == "channel" and channel_id:
        try:
            posts = merge_posts(posts, fetch_recent_channel_posts(bot, channel_id, per_page=MAX_THREAD_MESSAGES))
        except Exception:
            logger.exception("Failed to load channel history for bot %s", bot.id)
    posts = posts_in_scope(posts, scope=context_scope(bot), thread_root_id=thread_root_id)
    if not posts:
        labeled = label_user_message(
            original_message,
            author_user_id=author_user_id,
            bot_user_id=bot_user_id,
            user_labels=None,
        )
        return "", original_message, set(), labeled

    user_ids = {
        str(post.get("user_id"))
        for post in posts
        if post.get("user_id") and str(post.get("user_id")) != str(bot_user_id or "")
    }
    if author_user_id and str(author_user_id) != str(bot_user_id or ""):
        user_ids.add(str(author_user_id))
    user_labels = resolve_user_handles(bot, user_ids) if user_ids else {}
    # Include the trigger with its author so every line in history is attributed.
    history = _build_thread_history(
        posts,
        bot_user_id=bot_user_id,
        trigger_post_id=trigger_post_id,
        user_labels=user_labels,
        include_trigger=True,
    )
    labeled_message = label_user_message(
        original_message,
        author_user_id=author_user_id,
        bot_user_id=bot_user_id,
        user_labels=user_labels,
    )
    rag_query = _build_rag_query_text(posts, original_message, history_limit=history_limit)
    return history, rag_query, thread_usernames_from_labels(user_labels), labeled_message


def process_message(
    bot_id: int,
    channel_id: str,
    text: str,
    *,
    force_mention: bool = False,
    bypass_min_gap: bool = False,
    is_direct_message: bool = False,
    thread_root_id: Optional[str] = None,
    trigger_post_id: Optional[str] = None,
    bot_user_id: Optional[str] = None,
    author_user_id: Optional[str] = None,
    mentioned_user_ids: Optional[Set[str]] = None,
) -> Optional[Dict[str, Any]]:
    settings = get_settings()
    policy = TurnPolicy()

    with Session(engine) as session:
        bot = _load_bot(session, bot_id)
        if not bot:
            logger.warning("Bot %s not found", bot_id)
            return None

        agents = _load_agents(session, bot_id)
        if not agents:
            logger.warning("Bot %s has no agents configured", bot_id)
            return None

        # Check if bot is paused
        if bot.paused:
            logger.debug("Bot %s is paused, ignoring message", bot_id)
            return None

        if post_already_answered(bot_id, trigger_post_id):
            logger.info(
                "Bot %s skipping post %s because a rewritten reply already includes it",
                bot_id,
                trigger_post_id,
            )
            return None

        if thread_root_id:
            resolved_root = _postable_thread_root(bot, thread_root_id)
            if resolved_root is None:
                logger.info(
                    "Bot %s skipping post %s because thread %s was removed",
                    bot_id,
                    trigger_post_id,
                    thread_root_id,
                )
                return None
            thread_root_id = resolved_root

        mention_ids = set(mentioned_user_ids or set())
        explicit_mentioned = _is_bot_mentioned(bot, text, mention_ids, bot_user_id)
        mentioned = force_mention or explicit_mentioned

        command_name, command_payload = _extract_system_prompt_command(text)
        # Command handling requires an explicit mention in the same message.
        # DMs set force_mention=True for normal engagement, but that should not
        # implicitly authorize command execution.
        if command_name and explicit_mentioned:
            if len(agents) == 1:
                command_agent = agents[0]
                if command_name == GET_SYSTEM_PROMPT_CMD:
                    reply_text = command_agent.prompt_text or ""
                    response = post_message(bot, channel_id, reply_text, root_id=_outbound_root_id(bot, thread_root_id))
                    policy.record_reply(bot_id, channel_id)
                    MESSAGES_PROCESSED.labels(bot_id=str(bot_id)).inc()
                    return {"agent_id": command_agent.id, "agent_name": command_agent.name, "post": response}

                # SET_SYSTEM_PROMPT
                new_prompt = command_payload
                if not new_prompt.strip():
                    response = post_message(
                        bot,
                        channel_id,
                        "SET_SYSTEM_PROMPT requires prompt text after the command.",
                        root_id=_outbound_root_id(bot, thread_root_id),
                    )
                    policy.record_reply(bot_id, channel_id)
                    MESSAGES_PROCESSED.labels(bot_id=str(bot_id)).inc()
                    return {"agent_id": command_agent.id, "agent_name": command_agent.name, "post": response}

                command_agent.prompt_text = new_prompt
                session.add(command_agent)
                session.commit()
                session.refresh(command_agent)
                response = post_message(bot, channel_id, "System prompt updated.", root_id=_outbound_root_id(bot, thread_root_id))
                policy.record_reply(bot_id, channel_id)
                MESSAGES_PROCESSED.labels(bot_id=str(bot_id)).inc()
                return {"agent_id": command_agent.id, "agent_name": command_agent.name, "post": response}

            logger.info(
                "Ignoring system prompt command for bot %s because it has %d agents",
                bot_id,
                len(agents),
            )

        # 1:1 direct messages should always engage regardless of mention settings.
        if not is_direct_message:
            # Mention should be an immediate engage trigger when enabled.
            if not (bot.engage_on_mention and mentioned):
                reply_probability = _decayed_reply_probability(bot, thread_root_id)
                if not policy.probability_ok(reply_probability):
                    logger.info(
                        "Bot %s not selected by the roll (%s%%)",
                        bot_id,
                        reply_probability,
                        extra={
                            "bot_id": bot_id,
                            "trigger_post_id": trigger_post_id,
                            "channel_id": channel_id,
                            "thread_root_id": thread_root_id,
                            "outcome": "not_selected_by_roll",
                            "reply_probability": reply_probability,
                            "agent_outputs": [],
                            "timestamp": _utc_now_iso(),
                        },
                    )
                    return None
                if not bypass_min_gap and not policy.min_gap_ok(bot_id, channel_id, bot.min_gap_seconds):
                    logger.info(
                        "Bot %s skipping due to min gap",
                        bot_id,
                        extra={
                            "bot_id": bot_id,
                            "trigger_post_id": trigger_post_id,
                            "channel_id": channel_id,
                            "thread_root_id": thread_root_id,
                            "outcome": "min_gap",
                            "agent_outputs": [],
                            "timestamp": _utc_now_iso(),
                        },
                    )
                    return None

        activity_key = thread_activity_key(channel_id, thread_root_id)
        agent_count = len(agents)
        resolved_thread_root_id = thread_root_id

    # Wait outside the DB session so a long evaluator turn does not hold a connection.
    # Single-agent bots wait until evaluators are idle on the thread, one at a time.
    begin_thread_turn(
        bot_id,
        agent_count,
        activity_key,
        trigger_post_id=trigger_post_id,
        skip_evaluator_wait=is_direct_message,
    )
    try:
        with Session(engine) as session:
            bot = _load_bot(session, bot_id)
            agents = _load_agents(session, bot_id)
            if not bot or not agents or bot.paused:
                return None
            return _generate_and_post_reply(
                session=session,
                bot=bot,
                bot_id=bot_id,
                agents=agents,
                channel_id=channel_id,
                text=text,
                thread_root_id=resolved_thread_root_id,
                trigger_post_id=trigger_post_id,
                bot_user_id=bot_user_id,
                author_user_id=author_user_id,
                policy=policy,
                settings=settings,
                is_direct_message=is_direct_message,
            )
    finally:
        end_thread_turn(bot_id, activity_key)


def _generate_and_post_reply(
    *,
    session: Session,
    bot: Bot,
    bot_id: int,
    agents: List[Agent],
    channel_id: str,
    text: str,
    thread_root_id: Optional[str],
    trigger_post_id: Optional[str],
    bot_user_id: Optional[str],
    policy: TurnPolicy,
    settings: Any,
    author_user_id: Optional[str] = None,
    is_direct_message: bool = False,
) -> Optional[Dict[str, Any]]:
        # Keep typing indicator alive while generating response.
        typing_stop = threading.Event()

        def _typing_pulse() -> None:
            while not typing_stop.is_set():
                try:
                    publish_typing_indicator(bot, channel_id, root_id=_outbound_root_id(bot, thread_root_id))
                except Exception:
                    logger.debug("Typing indicator pulse failed for bot %s", bot_id, exc_info=True)
                typing_stop.wait(2.5)

        typing_thread = threading.Thread(target=_typing_pulse, name=f"typing-pulse-{bot_id}", daemon=True)
        typing_thread.start()

        # Process agents in order_index order, accumulating outputs
        # Pattern: conversation_history + last_message + [agent 0 output] + [agent 1 output] + ... + [response]
        agents_sorted = sorted(agents, key=lambda a: a.order_index)

        # Original user message (cleaned)
        cleaned_text = text.replace("{RAG}", "").strip()
        original_message = cleaned_text or text
        covered_post_ids: Set[str] = set()
        if trigger_post_id:
            covered_post_ids.add(str(trigger_post_id))
        rewrites_done = 0
        discard_reply = False
        allowed_usernames: Set[str] = set()

        # Accumulate agent outputs as we process them
        agent_outputs: List[str] = []
        agent_output_records: List[Dict[str, Any]] = []
        agent_output_logs: List[AgentOutputLog] = []
        final_agent = None
        conversation_history = ""
        rag_query_text = original_message
        labeled_user_message = original_message

        # Process each agent in order
        logger.info(
            "Processing message for bot %s with %d agents (order: %s)",
            bot_id,
            len(agents_sorted),
            [a.order_index for a in agents_sorted],
            extra={
                "bot_id": bot_id,
                "trigger_post_id": trigger_post_id,
                "channel_id": channel_id,
                "thread_root_id": thread_root_id,
                "author_user_id": author_user_id,
                "timestamp": _utc_now_iso(),
            },
        )
        logger.debug("Original message: %s", original_message[:200])

        turn_silent = False
        try:
            while True:
                turn_silent = False
                (
                    conversation_history,
                    rag_query_text,
                    allowed_usernames,
                    labeled_user_message,
                ) = _load_turn_context(
                    bot,
                    channel_id=channel_id,
                    thread_root_id=thread_root_id,
                    trigger_post_id=trigger_post_id,
                    original_message=original_message,
                    bot_user_id=bot_user_id,
                    history_limit=settings.rag_context_history_messages,
                    author_user_id=author_user_id,
                )
                logger.info(
                    "Bot %s turn context authors labeled; history_chars=%s latest=%s",
                    bot_id,
                    len(conversation_history or ""),
                    (labeled_user_message or "")[:160],
                    extra={
                        "bot_id": bot_id,
                        "trigger_post_id": trigger_post_id,
                        "thread_root_id": thread_root_id,
                        "labeled_user_message": labeled_user_message,
                        "conversation_history": conversation_history,
                        "timestamp": _utc_now_iso(),
                    },
                )
                agent_outputs = []
                agent_output_records = []
                agent_output_logs = []
                final_agent = None
                for idx, agent in enumerate(agents_sorted):
                    final_agent = agent
                    agent_started_at = _utc_now_iso()
                    logger.info(
                        "Processing agent %s (%s, order %s, role %s) - agent %d of %d",
                        agent.id,
                        agent.name,
                        agent.order_index,
                        agent.role,
                        idx + 1,
                        len(agents_sorted),
                        extra={
                            "bot_id": bot_id,
                            "agent_id": agent.id,
                            "agent_name": agent.name,
                            "order_index": agent.order_index,
                            "trigger_post_id": trigger_post_id,
                            "timestamp": agent_started_at,
                        },
                    )

                    # Build accumulated agent outputs string for this agent
                    # Include outputs naturally without explicit agent labels
                    accumulated_outputs = ""
                    if agent_outputs:
                        # Just include the outputs as additional context, separated by blank lines
                        accumulated_outputs = "\n\n".join(agent_outputs)
                        logger.debug(
                            "Agent %s receiving %d previous agent outputs (%d chars)",
                            agent.id,
                            len(agent_outputs),
                            len(accumulated_outputs),
                        )

                    # Gather RAG context for this agent if needed
                    # Use original message for RAG queries to get consistent context
                    agent_rag_chunks: List[Dict[str, str]] = []
                    if _should_trigger_rag(agent, original_message):
                        logger.debug("Triggering RAG for agent %s", agent.id)
                        agent_rag_chunks = _gather_rag_context(bot_id, rag_query_text)
                        logger.debug("Retrieved %d RAG chunks for agent %s", len(agent_rag_chunks), agent.id)

                    # Generate response with accumulated context
                    logger.debug(
                        "Calling LLM for agent %s (model: %s, temp: %s, max_tokens: %s)",
                        agent.id,
                        agent.model or "default",
                        agent.temperature,
                        agent.max_tokens,
                    )
                    llm_body = generate_llm_reply(
                        agent,
                        labeled_user_message,  # Author-prefixed so models know who wrote it
                        agent_rag_chunks,
                        conversation_history=conversation_history,
                        agent_outputs=accumulated_outputs if accumulated_outputs else None,
                    )
                    if llm_body:
                        llm_body = strip_think_blocks(llm_body)

                    agent_finished_at = _utc_now_iso()
                    # Accumulate this agent's output
                    if llm_body:
                        record = {
                            "agent_id": agent.id,
                            "agent_name": agent.name,
                            "order_index": agent.order_index,
                            "output": llm_body,
                            "started_at": agent_started_at,
                            "finished_at": agent_finished_at,
                        }
                        agent_output_records.append(record)
                        logger.info(
                            "Agent %s (%s) produced output",
                            agent.id,
                            agent.name,
                            extra={
                                "bot_id": bot_id,
                                "agent_id": agent.id,
                                "agent_name": agent.name,
                                "order_index": agent.order_index,
                                "trigger_post_id": trigger_post_id,
                                "channel_id": channel_id,
                                "thread_root_id": thread_root_id,
                                "agent_output": llm_body,
                                "started_at": agent_started_at,
                                "finished_at": agent_finished_at,
                                "timestamp": agent_finished_at,
                            },
                        )
                        agent_outputs.append(llm_body)
                        agent_output_logs.append(
                            AgentOutputLog(
                                bot_id=bot_id,
                                agent_id=agent.id,
                                agent_name=agent.name,
                                agent_role=agent.role,
                                output_text=llm_body,
                                channel_id=channel_id,
                                thread_root_id=thread_root_id,
                                trigger_post_id=trigger_post_id,
                            )
                        )
                        if _turn_says_silent(llm_body):
                            turn_silent = True
                            break
                    else:
                        record = {
                            "agent_id": agent.id,
                            "agent_name": agent.name,
                            "order_index": agent.order_index,
                            "output": None,
                            "started_at": agent_started_at,
                            "finished_at": agent_finished_at,
                        }
                        agent_output_records.append(record)
                        logger.warning(
                            "Agent %s (%s) produced no output",
                            agent.id,
                            agent.name,
                            extra={
                                "bot_id": bot_id,
                                "agent_id": agent.id,
                                "agent_name": agent.name,
                                "order_index": agent.order_index,
                                "trigger_post_id": trigger_post_id,
                                "agent_output": None,
                                "started_at": agent_started_at,
                                "finished_at": agent_finished_at,
                                "timestamp": agent_finished_at,
                            },
                        )

                action = on_new_message_action(bot)
                if action == "ignore" or not trigger_post_id:
                    break
                newer = newer_user_posts(
                    _posts_for_interrupt(bot, channel_id, thread_root_id),
                    trigger_post_id,
                    bot_user_id,
                )
                if not newer:
                    break
                if action == "cancel":
                    logger.info(
                        "Bot %s cancelling response because post %s arrived after %s",
                        bot_id,
                        newer[-1].get("id"),
                        trigger_post_id,
                    )
                    discard_reply = True
                    break
                if rewrites_done >= MAX_REPLY_REWRITES:
                    logger.info(
                        "Bot %s reached %d rewrites and will post the current reply",
                        bot_id,
                        MAX_REPLY_REWRITES,
                    )
                    break
                newest = newer[-1]
                covered_post_ids.update(str(post.get("id")) for post in newer if post.get("id"))
                trigger_post_id = newest.get("id")
                thread_root_id = newest.get("root_id") or newest.get("id") or thread_root_id
                newest_text = (newest.get("message") or "").replace("{RAG}", "").strip()
                original_message = newest_text or (newest.get("message") or "")
                rewrites_done += 1
                logger.info(
                    "Bot %s rewriting reply around newer post %s",
                    bot_id,
                    trigger_post_id,
                )
        finally:
            # Stop typing pulse before posting final message.
            typing_stop.set()
            typing_thread.join(timeout=1.0)

        if discard_reply:
            logger.info(
                "Bot %s discarded reply after newer message",
                bot_id,
                extra={
                    "bot_id": bot_id,
                    "trigger_post_id": trigger_post_id,
                    "channel_id": channel_id,
                    "thread_root_id": thread_root_id,
                    "outcome": "discarded",
                    "agent_outputs": agent_output_records,
                    "timestamp": _utc_now_iso(),
                },
            )
            return None

        if agent_output_logs:
            session.add_all(agent_output_logs)
            session.commit()

        # Post the final agent's response (last in the chain)
        logger.info(
            "Agent processing complete for bot %s: %d agents processed, %d outputs generated",
            bot_id,
            len(agents_sorted),
            len(agent_outputs),
        )
        last_output = agent_output_logs[-1] if agent_output_logs else None
        if turn_silent:
            logger.info(
                "Bot %s turn-taking agent said not to speak",
                bot_id,
                extra={
                    "bot_id": bot_id,
                    "trigger_post_id": trigger_post_id,
                    "channel_id": channel_id,
                    "thread_root_id": thread_root_id,
                    "outcome": "NO_INTERVENTION",
                    "agent_outputs": agent_output_records,
                    "timestamp": _utc_now_iso(),
                },
            )
            remember_answered_posts(bot_id, covered_post_ids)
            return None
        writer_spoke = bool(final_agent and last_output and last_output.agent_id == final_agent.id)
        if writer_spoke and agent_outputs:
            reply_source = agent_outputs[-1]
            reply_text = _build_agent_reply(final_agent, reply_source)
            reply_text = strip_think_blocks(reply_text)
            if _is_abstain(reply_text):
                logger.info(
                    "Bot %s agents decided not to post",
                    bot_id,
                    extra={
                        "bot_id": bot_id,
                        "trigger_post_id": trigger_post_id,
                        "channel_id": channel_id,
                        "thread_root_id": thread_root_id,
                        "outcome": "NO_INTERVENTION",
                        "agent_outputs": agent_output_records,
                        "timestamp": _utc_now_iso(),
                    },
                )
                remember_answered_posts(bot_id, covered_post_ids)
                return None
            reply_text = sanitize_reply_mentions(reply_text, allowed_usernames)
            if thread_root_id and bot_user_id:
                try:
                    recent_posts = fetch_thread_messages(bot, thread_root_id)
                except Exception:
                    logger.debug("Could not compare with earlier posts for bot %s", bot_id, exc_info=True)
                    recent_posts = []
                if repeats_own_previous_message(recent_posts, bot_user_id, reply_text):
                    logger.info(
                        "Bot %s skipping a repeat of its previous message",
                        bot_id,
                        extra={
                            "bot_id": bot_id,
                            "trigger_post_id": trigger_post_id,
                            "channel_id": channel_id,
                            "thread_root_id": thread_root_id,
                            "outcome": "repeat_skipped",
                            "agent_outputs": agent_output_records,
                            "timestamp": _utc_now_iso(),
                        },
                    )
                    remember_answered_posts(bot_id, covered_post_ids)
                    return None
            try:
                response = post_message(bot, channel_id, reply_text, root_id=_outbound_root_id(bot, thread_root_id))
            except InvalidOrMissingParameters:
                logger.info(
                    "Bot %s could not post under thread %s because that root is no longer valid",
                    bot_id,
                    thread_root_id,
                    extra={
                        "bot_id": bot_id,
                        "trigger_post_id": trigger_post_id,
                        "channel_id": channel_id,
                        "thread_root_id": thread_root_id,
                        "outcome": "invalid_thread",
                        "agent_outputs": agent_output_records,
                        "timestamp": _utc_now_iso(),
                    },
                )
                return None
            posted_id = None
            if isinstance(response, dict):
                posted_id = response.get("id") or (response.get("data") or {}).get("id")
            activity = thread_activity_key(channel_id, thread_root_id)
            # Single-agent posts must mark the new message before releasing the
            # thread slot, otherwise the next debater starts before evaluators
            # even see the websocket event.
            if len(agents) <= 1 and not is_direct_message:
                note_post_awaiting_evaluators(
                    activity,
                    str(posted_id) if posted_id else None,
                    author_user_id=bot_user_id,
                    channel_id=channel_id,
                )
            elif is_serial_evaluator(len(agents)) and posted_id:
                # Evaluators skip their own websocket events — mark done now so
                # other bots never wait on this post as "pending evaluation".
                mark_evaluator_finished(bot_id, activity, str(posted_id))
            remember_answered_posts(bot_id, covered_post_ids)
            policy.record_reply(bot_id, channel_id)
            MESSAGES_PROCESSED.labels(bot_id=str(bot_id)).inc()
            logger.info(
                "Bot %s posted reply via agent %s",
                bot_id,
                final_agent.name,
                extra={
                    "bot_id": bot_id,
                    "agent_id": final_agent.id,
                    "agent_name": final_agent.name,
                    "trigger_post_id": trigger_post_id,
                    "channel_id": channel_id,
                    "thread_root_id": thread_root_id,
                    "outcome": "posted",
                    "agent_outputs": agent_output_records,
                    "posted_text": reply_text,
                    "timestamp": _utc_now_iso(),
                },
            )
            return {"agent_id": final_agent.id, "agent_name": final_agent.name, "post": response}

        logger.info(
            "Bot %s produced no postable reply",
            bot_id,
            extra={
                "bot_id": bot_id,
                "trigger_post_id": trigger_post_id,
                "channel_id": channel_id,
                "thread_root_id": thread_root_id,
                "outcome": "NO_INTERVENTION",
                "agent_outputs": agent_output_records,
                "timestamp": _utc_now_iso(),
            },
        )
        remember_answered_posts(bot_id, covered_post_ids)
        return None


def run_websocket_listener(bot_id: int) -> None:
    """Entry point for a long-running websocket listener job."""
    logger.info("Starting websocket listener for bot %s", bot_id)
    try:
        init_db()
    except Exception:  # pragma: no cover - defensive init
        logger.exception("Failed to initialize database before websocket listener for bot %s", bot_id)
        return

    with Session(engine) as session:
        bot = _load_bot(session, bot_id)
        if not bot:
            logger.error("Bot %s not found; aborting listener", bot_id)
            return

        agents = _load_agents(session, bot_id)
        if not agents:
            logger.error("Bot %s has no agents; aborting listener", bot_id)
            return

    settings = get_settings()
    token = decrypt_bot_token(bot.name, bot.mm_token_encrypted)
    if not token:
        return
    driver = Driver(
        {
            "url": settings.mattermost_url.host,
            "scheme": settings.mattermost_scheme,
            "port": settings.mattermost_port,
            "token": token,
            "verify": True,
            "debug": False,
            "keepalive": True,
            "keepalive_delay": 5,
        }
    )

    try:
        driver.login()
    except Exception:  # pragma: no cover - network/auth failure
        logger.exception("Failed to authenticate websocket client for bot %s", bot_id)
        return

    bot_user_id = driver.client.userid
    if not bot_user_id:
        logger.error("Could not determine Mattermost user id for bot %s", bot_id)
        return

    logger.info("Websocket listener connected for bot %s (user %s)", bot_id, bot_user_id)

    # Create a new event loop for this thread and set it as the default
    # This must be done before init_websocket is called
    # mattermostdriver's init_websocket uses asyncio.get_event_loop() internally
    try:
        # Try to get existing loop first (shouldn't exist in a new thread)
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
    except RuntimeError:
        # No event loop exists, create a new one
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    
    # Verify the loop is set correctly
    current_loop = asyncio.get_event_loop()
    if current_loop is not loop:
        logger.warning("Event loop mismatch for bot %s, resetting...", bot_id)
        asyncio.set_event_loop(loop)

    # Generation must not run on the websocket loop. A blocked loop cannot
    # read the next post or answer Mattermost's ping, so later messages are
    # lost when the server closes the connection. One worker per bot keeps
    # the replies ordered as a FIFO per thread. A job already running is never
    # cancelled. Single-agent bots wait until multi-agent evaluators are idle on
    # the thread, and only one single-agent bot generates there at a time.
    agent_count = len(agents)
    register_serial_evaluator(bot_id, agent_count, user_id=bot_user_id)
    if is_serial_evaluator(agent_count):
        channel_ids = _channel_ids_for_driver(driver, str(bot_user_id))
        if channel_ids is not None:
            set_evaluator_channels(bot_id, channel_ids)
            logger.info("Bot %s evaluates %d channels", bot_id, len(channel_ids))
        else:
            logger.warning("Bot %s could not load channel membership", bot_id)
    wake_queue: queue.Queue = queue.Queue()
    pending_lock = threading.Lock()
    pending_by_thread: Dict[str, List[Dict[str, Any]]] = {}

    def _enqueue_reply_job(job: Dict[str, Any]) -> None:
        enqueue_bot_reply_job(
            bot_id=bot_id,
            agent_count=agent_count,
            job=job,
            pending_by_thread=pending_by_thread,
            wake_queue=wake_queue,
            pending_lock=pending_lock,
        )

    def _reply_worker() -> None:
        while True:
            thread_key = wake_queue.get()
            if thread_key is None:
                return
            job = take_next_thread_job(
                thread_key=thread_key,
                pending_by_thread=pending_by_thread,
                wake_queue=wake_queue,
                pending_lock=pending_lock,
            )
            if not job:
                continue
            post_id = job.get("post_id")
            channel_id = job.get("channel_id")
            if not claim_inflight_post(bot_id, post_id):
                logger.info(
                    "Bot %s skipping post %s because another job already owns it",
                    bot_id,
                    post_id,
                )
                finish_serial_reply_job(bot_id, agent_count, job)
                continue
            result = None
            try:
                result = job["callback"]()
            except Exception:
                logger.exception("Error processing message for bot %s", bot_id)
            finally:
                release_inflight_post(bot_id, post_id)
                finish_serial_reply_job(bot_id, agent_count, job)
            if result:
                logger.info(
                    "Bot %s responded via agent %s (%s) in channel %s",
                    bot_id,
                    result.get("agent_name"),
                    result.get("agent_id"),
                    channel_id,
                )

    reply_worker = threading.Thread(
        target=_reply_worker,
        name=f"reply-{bot_id}",
        daemon=True,
    )
    reply_worker.start()

    async def handle_event(raw_event: str) -> None:
        try:
            event: Dict[str, Any] = json.loads(raw_event)
        except json.JSONDecodeError:
            logger.debug("Received non-JSON websocket payload for bot %s", bot_id)
            return

        event_name = event.get("event")
        if event_name in {"user_added", "user_removed"} and is_serial_evaluator(agent_count):
            data = event.get("data") or {}
            if str(data.get("user_id") or "") == str(bot_user_id):
                broadcast = event.get("broadcast") or {}
                changed_channel = broadcast.get("channel_id") or data.get("channel_id")
                if event_name == "user_added":
                    note_evaluator_channel(bot_id, changed_channel)
                else:
                    forget_evaluator_channel(bot_id, changed_channel)
            return

        if event_name != "posted":
            return

        data = event.get("data") or {}
        post_blob = data.get("post")
        if not post_blob:
            return

        try:
            post: Dict[str, Any] = json.loads(post_blob)
        except json.JSONDecodeError:
            logger.warning("Malformed post payload received for bot %s", bot_id)
            return

        channel_id = post.get("channel_id")
        thread_root_id = post.get("root_id") or post.get("id")
        post_id = post.get("id")
        author_user_id = post.get("user_id")
        if is_serial_evaluator(agent_count):
            note_evaluator_channel(bot_id, channel_id)

        if author_user_id == bot_user_id:
            # Own posts are never evaluated; clear any pending race immediately.
            if is_serial_evaluator(agent_count) and channel_id and post_id:
                mark_evaluator_finished(
                    bot_id,
                    thread_activity_key(str(channel_id), thread_root_id),
                    str(post_id),
                )
            return

        message_text = post.get("message", "")
        # logger.debug("event posted: %s %s", channel_id, message_text)
        print(f"event posted: {channel_id} {message_text}")

        if not channel_id:
            return

        # Skip system and ephemeral posts.
        post_type = (post.get("type") or "").lower()
        if post_type.startswith("system_"):
            return

        channel_type = (data.get("channel_type") or "").upper()
        is_direct_message = channel_type == "D"
        force_mention = is_direct_message
        bypass_min_gap = is_direct_message

        mentioned_user_ids = _extract_mention_user_ids(
            data.get("mentions"),
            (post.get("metadata") or {}).get("mentions"),
        )

        callback = partial(
            process_message,
            bot_id,
            channel_id,
            message_text,
            force_mention=force_mention,
            bypass_min_gap=bypass_min_gap,
            is_direct_message=is_direct_message,
            thread_root_id=thread_root_id,
            trigger_post_id=post_id,
            bot_user_id=bot_user_id,
            author_user_id=author_user_id,
            mentioned_user_ids=mentioned_user_ids,
        )

        _enqueue_reply_job(
            {
                "callback": callback,
                "channel_id": channel_id,
                "thread_root_id": thread_root_id,
                "post_id": post_id,
                "author_user_id": author_user_id,
                "is_direct_message": is_direct_message,
            }
        )

    try:
        # init_websocket is a blocking call that internally uses asyncio
        # It needs the event loop to be set in this thread
        # The loop we created above should be found by asyncio.get_event_loop()
        # init_websocket calls loop.run_until_complete() which will run the loop
        # This should make asyncio.get_running_loop() work inside websockets.connect()
        driver.init_websocket(handle_event, websocket_cls=ClientWebsocket)
    except Exception:  # pragma: no cover - websocket failure
        logger.exception("Websocket listener terminated unexpectedly for bot %s", bot_id)
    finally:
        wake_queue.put(None)
        reply_worker.join(timeout=1.0)
        unregister_serial_evaluator(bot_id)
        try:
            # Cancel all pending tasks
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        except Exception:
            pass
        if getattr(driver, "websocket", None):
            try:
                driver.disconnect()
            except Exception:  # pragma: no cover - defensive cleanup
                logger.debug("Driver disconnect failed for bot %s", bot_id)
        loop.close()





