"""Background worker jobs for Mattermost bot processing."""

from __future__ import annotations

import asyncio
import json
import logging
import queue
import ssl
import threading
import time
from functools import lru_cache, partial
from typing import Any, Dict, List, Optional, Set

from mattermostdriver import Driver
from mattermostdriver.exceptions import InvalidOrMissingParameters
from mattermostdriver.websocket import Websocket as DriverWebsocket, log as websocket_log
from sqlmodel import Session, select
import websockets

from .config import get_settings
from .crypto import decrypt_token
from .db import engine, init_db
from .llm import generate_llm_reply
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
SET_SYSTEM_PROMPT_CMD = "SET_SYSTEM_PROMPT"
GET_SYSTEM_PROMPT_CMD = "GET_SYSTEM_PROMPT"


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


def _is_abstain(text: str) -> bool:
    """A chain can decline to post. That token is not a channel message."""
    compact = (text or "").strip()
    if _normalize_message(compact) in _ABSTAIN_REPLIES:
        return True
    candidate = compact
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
        return False
    return isinstance(payload, dict) and payload.get("intervention_needed") is False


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


def _build_thread_history(
    thread_posts: List[Dict[str, Any]],
    *,
    bot_user_id: Optional[str],
    trigger_post_id: Optional[str],
    user_labels: Optional[Dict[str, str]] = None,
    history_limit: int = MAX_THREAD_MESSAGES,
) -> str:
    if not thread_posts:
        return ""

    relevant_posts = thread_posts[-history_limit:]
    history_lines: List[str] = []

    for post in relevant_posts:
        if trigger_post_id and post.get("id") == trigger_post_id:
            continue

        message = (post.get("message") or "").strip()
        if not message:
            continue

        sanitized = message.replace("{RAG}", "").strip()
        if not sanitized:
            continue

        author_id = post.get("user_id") or "unknown"
        if bot_user_id and author_id == bot_user_id:
            speaker = "Assistant"
        else:
            label = (user_labels or {}).get(str(author_id))
            speaker = label if label else f"User({author_id})"
        history_lines.append(f"{speaker}: {sanitized}")

    if len(history_lines) > history_limit:
        history_lines = history_lines[-history_limit:]

    return "\n".join(history_lines)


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
) -> tuple[str, str]:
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
        return "", original_message

    user_ids = {
        str(post.get("user_id"))
        for post in posts
        if post.get("user_id") and str(post.get("user_id")) != str(bot_user_id or "")
    }
    user_labels = resolve_user_handles(bot, user_ids) if user_ids else {}
    history = _build_thread_history(
        posts,
        bot_user_id=bot_user_id,
        trigger_post_id=trigger_post_id,
        user_labels=user_labels,
    )
    rag_query = _build_rag_query_text(posts, original_message, history_limit=history_limit)
    return history, rag_query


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
                    logger.debug("Bot %s skipping due to probability (%s%%)", bot_id, reply_probability)
                    return None
                if not bypass_min_gap and not policy.min_gap_ok(bot_id, channel_id, bot.min_gap_seconds):
                    logger.debug("Bot %s skipping due to min gap", bot_id)
                    return None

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

        # Accumulate agent outputs as we process them
        agent_outputs: List[str] = []
        agent_output_logs: List[AgentOutputLog] = []
        final_agent = None
        conversation_history = ""
        rag_query_text = original_message
        
        # Process each agent in order
        logger.info(
            "Processing message for bot %s with %d agents (order: %s)",
            bot_id,
            len(agents_sorted),
            [a.order_index for a in agents_sorted],
        )
        logger.debug("Original message: %s", original_message[:200])
        
        try:
            while True:
                conversation_history, rag_query_text = _load_turn_context(
                    bot,
                    channel_id=channel_id,
                    thread_root_id=thread_root_id,
                    trigger_post_id=trigger_post_id,
                    original_message=original_message,
                    bot_user_id=bot_user_id,
                    history_limit=settings.rag_context_history_messages,
                )
                agent_outputs = []
                agent_output_logs = []
                final_agent = None
                for idx, agent in enumerate(agents_sorted):
                    final_agent = agent
                    logger.info(
                        "Processing agent %s (%s, order %s, role %s) - agent %d of %d",
                        agent.id,
                        agent.name,
                        agent.order_index,
                        agent.role,
                        idx + 1,
                        len(agents_sorted),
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
                        original_message,  # Always use original message
                        agent_rag_chunks,
                        conversation_history=conversation_history,
                        agent_outputs=accumulated_outputs if accumulated_outputs else None,
                    )
            
                    # Accumulate this agent's output
                    if llm_body:
                        logger.info(
                            "Agent %s produced output (%d chars): %s",
                            agent.id,
                            len(llm_body),
                            llm_body[:150] + "..." if len(llm_body) > 150 else llm_body,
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
                    else:
                        logger.warning("Agent %s produced no output", agent.id)
                        # If no response, agent_outputs list stays the same (agent didn't contribute)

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
        writer_spoke = bool(final_agent and last_output and last_output.agent_id == final_agent.id)
        if writer_spoke and agent_outputs:
            reply_source = agent_outputs[-1]
            reply_text = _build_agent_reply(final_agent, reply_source)
            if _is_abstain(reply_text):
                logger.info("Bot %s agents decided not to post", bot_id)
                remember_answered_posts(bot_id, covered_post_ids)
                return None
            if thread_root_id and bot_user_id:
                try:
                    recent_posts = fetch_thread_messages(bot, thread_root_id)
                except Exception:
                    logger.debug("Could not compare with earlier posts for bot %s", bot_id, exc_info=True)
                    recent_posts = []
                if repeats_own_previous_message(recent_posts, bot_user_id, reply_text):
                    logger.info("Bot %s skipping a repeat of its previous message", bot_id)
                    remember_answered_posts(bot_id, covered_post_ids)
                    return None
            try:
                response = post_message(bot, channel_id, reply_text, root_id=_outbound_root_id(bot, thread_root_id))
            except InvalidOrMissingParameters:
                logger.info(
                    "Bot %s could not post under thread %s because that root is no longer valid",
                    bot_id,
                    thread_root_id,
                )
                return None
            remember_answered_posts(bot_id, covered_post_ids)
            policy.record_reply(bot_id, channel_id)
            MESSAGES_PROCESSED.labels(bot_id=str(bot_id)).inc()
            return {"agent_id": final_agent.id, "agent_name": final_agent.name, "post": response}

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
    token = decrypt_token(bot.mm_token_encrypted)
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
    # the replies ordered without dropping the ones that arrive mid-generation.
    reply_queue: queue.Queue = queue.Queue()

    def _reply_worker() -> None:
        while True:
            job = reply_queue.get()
            if job is None:
                return
            callback, channel_id = job
            try:
                result = callback()
            except Exception:
                logger.exception("Error processing message for bot %s", bot_id)
                continue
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

        if event.get("event") != "posted":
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

        if post.get("user_id") == bot_user_id:
            return

        message_text = post.get("message", "")
        channel_id = post.get("channel_id")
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

        thread_root_id = post.get("root_id") or post.get("id")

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
            trigger_post_id=post.get("id"),
            bot_user_id=bot_user_id,
            mentioned_user_ids=mentioned_user_ids,
        )

        reply_queue.put((callback, channel_id))
        logger.info(
            "Bot %s queued post %s (%s waiting)",
            bot_id,
            post.get("id"),
            reply_queue.qsize(),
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
        reply_queue.put(None)
        reply_worker.join(timeout=1.0)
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





