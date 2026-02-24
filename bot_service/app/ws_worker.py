"""Background worker jobs for Mattermost bot processing."""

from __future__ import annotations

import asyncio
import json
import logging
import ssl
from functools import lru_cache, partial
from typing import Any, Dict, List, Optional, Set

from mattermostdriver import Driver
from mattermostdriver.websocket import Websocket as DriverWebsocket, log as websocket_log
from sqlmodel import Session, select
import websockets

from .config import get_settings
from .crypto import decrypt_token
from .db import engine, init_db
from .llm import generate_llm_reply
from .metrics import MESSAGES_PROCESSED
from .models import Agent, AgentOutputLog, Bot
from .posts import fetch_thread_messages, post_message
from .rag import store as rag_store
from .turn_policy import RoundRobinSelector, TurnPolicy


logger = logging.getLogger(__name__)

MAX_THREAD_MESSAGES = 20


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


def _build_agent_reply(agent: Agent, message: str, rag_chunks: Optional[List[Dict[str, str]]] = None) -> str:
    reply_sections: List[str] = [message.strip()]
    if rag_chunks:
        rag_lines = ["RAG Support:"]
        for idx, chunk in enumerate(rag_chunks, start=1):
            text = chunk.get("text", "")
            source = chunk.get("file_id", "")
            rag_lines.append(f"({idx}) {text}\nSource: {source}")
        reply_sections.append("\n".join(rag_lines))
    return "\n\n".join(section for section in reply_sections if section)


def _build_thread_history(
    thread_posts: List[Dict[str, Any]],
    *,
    bot_user_id: Optional[str],
    trigger_post_id: Optional[str],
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
        speaker = "Assistant" if bot_user_id and author_id == bot_user_id else f"User({author_id})"
        history_lines.append(f"{speaker}: {sanitized}")

    if len(history_lines) > history_limit:
        history_lines = history_lines[-history_limit:]

    return "\n".join(history_lines)


def _should_trigger_rag(agent: Agent, text: str) -> bool:
    return "rag" in {tool.lower() for tool in agent.tools_enabled} and "{RAG}" in text


def _gather_rag_context(bot_id: int, text: str) -> List[Dict[str, str]]:
    settings = get_settings()
    if not settings.rag_enabled:
        return []
    return rag_store.query(bot_id, text)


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
            mention_ids.add(payload)

    return mention_ids


def _normalize_handle(name: str) -> str:
    return name.lower().lstrip("@")


def _is_bot_mentioned(
    bot: Bot,
    text: str,
    mentioned_user_ids: Set[str],
    bot_user_id: Optional[str],
) -> bool:
    if bot_user_id and bot_user_id in mentioned_user_ids:
        return True

    handle = _normalize_handle(bot.name)
    if not handle:
        return False

    text_lower = text.lower()
    if f"@{handle}" in text_lower:
        return True

    return False


def process_message(
    bot_id: int,
    channel_id: str,
    text: str,
    *,
    force_mention: bool = False,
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

        mention_ids = set(mentioned_user_ids or set())
        mentioned = force_mention or _is_bot_mentioned(bot, text, mention_ids, bot_user_id)

        if not policy.mention_ok(bot.engage_on_mention, mentioned):
            logger.debug("Bot %s skipping due to mention policy", bot_id)
            return None

        if not policy.probability_ok(bot.reply_probability):
            logger.debug("Bot %s skipping due to probability", bot_id)
            return None

        if not policy.min_gap_ok(bot_id, channel_id, bot.min_gap_seconds):
            logger.debug("Bot %s skipping due to min gap", bot_id)
            return None

        # Process agents in order_index order, accumulating outputs
        # Pattern: conversation_history + last_message + [agent 0 output] + [agent 1 output] + ... + [response]
        agents_sorted = sorted(agents, key=lambda a: a.order_index)
        
        # Original user message (cleaned)
        cleaned_text = text.replace("{RAG}", "").strip()
        original_message = cleaned_text or text
        
        # Build conversation history from Mattermost thread
        conversation_history = ""
        if thread_root_id:
            try:
                thread_posts = fetch_thread_messages(bot, thread_root_id)
            except Exception:
                logger.exception("Failed to load thread history for bot %s", bot_id)
                thread_posts = []
            conversation_history = _build_thread_history(
                thread_posts,
                bot_user_id=bot_user_id,
                trigger_post_id=trigger_post_id,
            )

        # Accumulate agent outputs as we process them
        agent_outputs: List[str] = []
        agent_output_logs: List[AgentOutputLog] = []
        rag_chunks: List[Dict[str, str]] = []
        final_agent = None
        
        # Process each agent in order
        logger.info(
            "Processing message for bot %s with %d agents (order: %s)",
            bot_id,
            len(agents_sorted),
            [a.order_index for a in agents_sorted],
        )
        logger.debug("Original message: %s", original_message[:200])
        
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
                agent_rag_chunks = _gather_rag_context(bot_id, original_message)
                logger.debug("Retrieved %d RAG chunks for agent %s", len(agent_rag_chunks), agent.id)
                if not rag_chunks:  # Use first agent's RAG chunks for final reply
                    rag_chunks = agent_rag_chunks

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
        if final_agent and agent_outputs:
            # Check for new messages in thread if cancel_on_new_message is enabled
            if bot.cancel_on_new_message and thread_root_id and trigger_post_id:
                try:
                    # Fetch thread again to check for new messages
                    current_thread_posts = fetch_thread_messages(bot, thread_root_id)
                    if current_thread_posts:
                        # Get the timestamp of the trigger post
                        trigger_post = next(
                            (p for p in current_thread_posts if p.get("id") == trigger_post_id),
                            None
                        )
                        if trigger_post:
                            trigger_timestamp = trigger_post.get("create_at", 0)
                            # Check if any post has a timestamp after the trigger
                            for post in current_thread_posts:
                                post_id = post.get("id")
                                post_timestamp = post.get("create_at", 0)
                                # Skip the trigger post itself
                                if post_id != trigger_post_id and post_timestamp > trigger_timestamp:
                                    logger.info(
                                        "Bot %s cancelling response due to new message in thread (post %s after trigger %s)",
                                        bot_id, post_id, trigger_post_id
                                    )
                                    return None
                except Exception:
                    logger.exception("Failed to check for new messages in thread, proceeding with response")
            
            # Use the last agent's output as the final response
            reply_source = agent_outputs[-1]
            reply_text = _build_agent_reply(final_agent, reply_source, rag_chunks)
            response = post_message(bot, channel_id, reply_text, root_id=thread_root_id)
            policy.record_reply(bot_id, channel_id)
            MESSAGES_PROCESSED.labels(bot_id=str(bot_id)).inc()
            return {"agent_id": final_agent.id, "agent_name": final_agent.name, "post": response}
        
        # No agents configured or no outputs generated
        return None
        MESSAGES_PROCESSED.labels(bot_id=str(bot_id)).inc()
        return {"agent_id": agent.id, "agent_name": agent.name, "post": response}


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
        force_mention = channel_type in {"D", "G"}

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
            thread_root_id=thread_root_id,
            trigger_post_id=post.get("id"),
            bot_user_id=bot_user_id,
            mentioned_user_ids=mentioned_user_ids,
        )

        # Run the callback directly (process_message is synchronous)
        try:
            result = callback()
        except Exception:  # pragma: no cover - defensive logging
            logger.exception("Error processing message for bot %s", bot_id)
            return

        if result:
            logger.info(
                "Bot %s responded via agent %s (%s) in channel %s",
                bot_id,
                result.get("agent_name"),
                result.get("agent_id"),
                channel_id,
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





