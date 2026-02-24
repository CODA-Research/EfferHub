"""Helpers for generating responses via Ollama."""

from __future__ import annotations

import json
import logging
from typing import Dict, Iterable, Optional

import httpx

from .config import get_settings
from .models import Agent


logger = logging.getLogger(__name__)


def _format_rag_context(rag_chunks: Iterable[Dict[str, str]]) -> str:
    lines: list[str] = []
    for idx, chunk in enumerate(rag_chunks, start=1):
        text = chunk.get("text", "").strip()
        source = chunk.get("file_id", "").strip()
        if not text:
            continue
        lines.append(f"({idx}) {text}")
        if source:
            lines.append(f"Source: {source}")
    return "\n".join(lines)


def _compose_prompt(
    agent: Agent,
    user_message: str,
    rag_context: str,
    conversation_history: str,
    agent_outputs: Optional[str] = None,
) -> str:
    """
    Compose prompt for an agent.
    
    Args:
        agent: The agent configuration
        user_message: The original user message
        rag_context: RAG context if available
        conversation_history: Mattermost thread conversation history
        agent_outputs: Accumulated outputs from previous agents in the chain
    """
    sections: list[str] = []

    system_prompt = (agent.prompt_text or "").strip()
    if system_prompt:
        sections.append(system_prompt)

    if conversation_history:
        sections.append("Conversation history:\n" + conversation_history)

    sections.append("User message:\n" + user_message.strip())

    if agent_outputs:
        # Include previous agent outputs as additional context, without explicit agent labels
        sections.append("Additional context:\n" + agent_outputs)

    if rag_context:
        sections.append("Relevant context:\n" + rag_context)

    sections.append("Your response:")

    return "\n\n".join(section for section in sections if section).strip()


def generate_llm_reply(
    agent: Agent,
    user_message: str,
    rag_chunks: Optional[Iterable[Dict[str, str]]] = None,
    conversation_history: Optional[str] = None,
    agent_outputs: Optional[str] = None,
) -> Optional[str]:
    settings = get_settings()
    # Use agent's model if specified, otherwise fall back to settings default
    model = agent.model or settings.ollama_model
    logger.info(
        "Generating reply for agent %s (%s) using model %s", agent.id, agent.name, model
    )
    rag_chunks = list(rag_chunks or [])
    rag_context = _format_rag_context(rag_chunks)
    prompt = _compose_prompt(agent, user_message, rag_context, conversation_history or "", agent_outputs)

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": max(0.0, min(agent.temperature, 2.0)),
            "num_predict": max(agent.max_tokens, 1),
        },
    }

    base_url = str(settings.ollama_base_url).rstrip("/")

    try:
        with httpx.Client(timeout=settings.ollama_request_timeout) as client:
            response = client.post(
                f"{base_url}/api/generate",
                json=payload,
                follow_redirects=True,
            )
            response.raise_for_status()
            data = response.json()
    except httpx.HTTPError:
        logger.exception("Failed to fetch response from Ollama for agent %s", agent.id)
        return None
    except json.JSONDecodeError:
        logger.exception("Invalid JSON payload received from Ollama for agent %s", agent.id)
        return None

    text = (data.get("response") or "").strip()
    if not text:
        logger.warning("Empty response from Ollama for agent %s", agent.id)
        return None

    return text


