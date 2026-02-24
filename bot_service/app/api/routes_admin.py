"""Administrative routes and utilities."""

from __future__ import annotations

import logging
import threading

import httpx
from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlmodel import Session

from ..config import get_settings
from ..db import engine
from ..metrics import MESSAGES_PROCESSED
from ..models import Bot
from ..posts import post_message
from ..runtime import _listener_threads, _listener_threads_lock, ensure_ws_listener, get_ws_listener_status
from ..schemas import SimulateMessageRequest
from ..security import require_admin_and_csrf, require_admin_session
from ..ws_worker import process_message


logger = logging.getLogger(__name__)

router = APIRouter(tags=["admin"])


@router.get("/healthz")
def healthz() -> JSONResponse:
    return JSONResponse({"status": "ok"})


@router.get("/metrics")
def metrics() -> Response:
    payload = generate_latest()
    return Response(content=payload, media_type=CONTENT_TYPE_LATEST)


@router.post("/simulate", dependencies=[Depends(require_admin_and_csrf)])
def simulate_event(payload: SimulateMessageRequest) -> JSONResponse:
    """Post the exact message text as the bot, without LLM processing."""
    def post_exact_message():
        with Session(engine) as session:
            bot = session.get(Bot, payload.bot_id)
            if not bot:
                logger.error("Bot %s not found for simulation", payload.bot_id)
                return
            try:
                post_message(bot, payload.channel_id, payload.text)
                logger.info("Posted simulated message for bot %s in channel %s", payload.bot_id, payload.channel_id)
            except Exception as e:
                logger.exception("Failed to post simulated message: %s", e)
    
    # Run in a background thread
    thread = threading.Thread(target=post_exact_message, daemon=True)
    thread.start()
    return JSONResponse({"queued": True})


@router.get("/workers", dependencies=[Depends(require_admin_session)])
def worker_status() -> JSONResponse:
    # Get active listener threads
    with _listener_threads_lock:
        threads_info = [
            {
                "name": thread.name,
                "bot_id": bot_id,
                "is_alive": thread.is_alive(),
            }
            for bot_id, thread in _listener_threads.items()
        ]
    
    return JSONResponse({
        "listener_threads": threads_info,
        "active_count": sum(1 for t in _listener_threads.values() if t.is_alive()),
        "total_count": len(_listener_threads),
    })


@router.get("/ollama-models", dependencies=[Depends(require_admin_session)])
def get_ollama_models() -> JSONResponse:
    """Fetch available Ollama models from the local Ollama instance."""
    settings = get_settings()
    base_url = str(settings.ollama_base_url).rstrip("/")
    
    try:
        with httpx.Client(timeout=10.0) as client:
            response = client.get(f"{base_url}/api/tags", follow_redirects=True)
            response.raise_for_status()
            data = response.json()
            
            # Extract model names from the response
            models = [model.get("name", "") for model in data.get("models", [])]
            models = [m for m in models if m]  # Filter out empty strings
            
            return JSONResponse({"models": models})
    except httpx.HTTPError as e:
        logger.warning("Failed to fetch Ollama models: %s", e)
        return JSONResponse({"models": [], "error": "Failed to connect to Ollama"})
    except Exception as e:
        logger.exception("Unexpected error fetching Ollama models")
        return JSONResponse({"models": [], "error": str(e)})




