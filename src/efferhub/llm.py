"""Helpers for generating responses via Ollama."""

from __future__ import annotations

import json
import logging
import re
from typing import Dict, Iterable, Optional

import httpx

from .config import get_settings
from .models import Agent


logger = logging.getLogger(__name__)
_ADDITIONAL_CONTEXT = re.compile(r"<ADDITIONAL_CONTEXT>", re.IGNORECASE)
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)


def strip_think_blocks(text: str) -> str:
    """Remove Qwen-style thinking blocks, including empty ones, from model output."""
    if not text:
        return ""
    cleaned = _THINK_BLOCK.sub("", text)
    return cleaned.strip()


def _agent_disables_thinking(agent: Agent) -> bool:
    return bool(getattr(agent, "disable_thinking", False))


def _format_rag_context(rag_chunks: Iterable[Dict[str, str]]) -> str:
    lines: list[str] = []
    for chunk in rag_chunks:
        text = chunk.get("text", "").strip()
        source_file = chunk.get("filename", "").strip() or chunk.get("file_id", "").strip() or "unknown"
        source_version = chunk.get("version", "").strip()
        if not text:
            continue
        source_label = f"{source_file} (v{source_version})" if source_version else source_file
        escaped = text.replace("'", "\\'")
        lines.append(f"Source {source_label} >> '{escaped}'")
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
    tag_present = _ADDITIONAL_CONTEXT.search(system_prompt) is not None
    rag_chunk_count = len([chunk for chunk in rag_context.splitlines() if chunk.strip()]) if rag_context else 0
    if tag_present:
        replacement = rag_context if rag_context else "No additional context found."
        replacement_preview = replacement.replace("\n", " ")[:200]
        logger.info(
            "RAG inject for agent %s (%s): tag_present=%s chunks=%s inserted_chars=%s preview=%s",
            agent.id,
            agent.name,
            True,
            rag_chunk_count,
            len(replacement),
            replacement_preview,
        )
        system_prompt = _ADDITIONAL_CONTEXT.sub(lambda _match: replacement, system_prompt)
        rag_context = ""
    else:
        logger.info(
            "RAG inject for agent %s (%s): tag_present=%s chunks=%s inserted_chars=%s",
            agent.id,
            agent.name,
            tag_present,
            rag_chunk_count,
            0,
        )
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
        "Generating reply for agent %s (%s) using model %s (num_ctx=%s)",
        agent.id,
        agent.name,
        model,
        settings.ollama_num_ctx,
    )
    rag_chunks = list(rag_chunks or [])
    rag_context = _format_rag_context(rag_chunks)
    prompt = _compose_prompt(agent, user_message, rag_context, conversation_history or "", agent_outputs)

    payload: Dict[str, object] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": max(0.0, min(agent.temperature, 2.0)),
            "top_p": max(0.0, min(agent.top_p, 1.0)),
            "num_predict": max(agent.max_tokens, 1),
            "num_ctx": max(settings.ollama_num_ctx, 1),
        },
    }
    # Per-agent dashboard flag: send think=false to Ollama when set.
    if _agent_disables_thinking(agent):
        payload["think"] = False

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

    text = strip_think_blocks((data.get("response") or "").strip())
    if not text:
        logger.warning("Empty response from Ollama for agent %s", agent.id)
        return None

    return text
