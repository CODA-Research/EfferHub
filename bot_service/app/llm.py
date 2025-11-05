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
) -> str:
    sections: list[str] = []

    system_prompt = (agent.prompt_text or "").strip()
    if system_prompt:
        sections.append(system_prompt)

    if conversation_history:
        sections.append("Conversation so far:\n" + conversation_history)

    if rag_context:
        sections.append("Relevant context:\n" + rag_context)

    sections.append("User:\n" + user_message.strip())
    sections.append("Assistant:")

    return "\n\n".join(section for section in sections if section).strip()


def generate_llm_reply(
    agent: Agent,
    user_message: str,
    rag_chunks: Optional[Iterable[Dict[str, str]]] = None,
    conversation_history: Optional[str] = None,
) -> Optional[str]:
    settings = get_settings()
    logger.info(
        "Generating reply for agent %s using model %s", agent.id, settings.ollama_model
    )
    rag_chunks = list(rag_chunks or [])
    rag_context = _format_rag_context(rag_chunks)
    prompt = _compose_prompt(agent, user_message, rag_context, conversation_history or "")

    payload = {
        "model": settings.ollama_model,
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


