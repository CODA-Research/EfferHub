"""Runtime helpers for coordinating background workers."""

from __future__ import annotations

import logging
import threading
from typing import Any, Dict

from .ws_worker import run_websocket_listener


logger = logging.getLogger(__name__)

# In-memory storage for active listener threads
_listener_threads: Dict[int, threading.Thread] = {}
_listener_threads_lock = threading.Lock()


def get_ws_listener_status(bot_id: int) -> Dict[str, Any]:
    """Get the status of a websocket listener for a bot."""
    from sqlmodel import Session, select
    
    from .db import engine
    from .models import Agent
    
    # Check if bot has agents (required for listener to work)
    has_agents = False
    try:
        with Session(engine) as session:
            from .models import Bot
            bot = session.get(Bot, bot_id)
            if bot:
                agents = session.exec(select(Agent).where(Agent.bot_id == bot_id)).all()
                has_agents = len(agents) > 0
    except Exception:
        pass
    
    with _listener_threads_lock:
        thread = _listener_threads.get(bot_id)
    
    if not thread:
        return {
            "active": False,
            "status": "not_found",
            "error": "No agents configured" if not has_agents else None,
            "job_id": f"ws-listener-{bot_id}",
            "has_agents": has_agents,
        }
    
    is_active = thread.is_alive()
    status = "started" if is_active else "finished"
    
    error = None
    if not has_agents:
        error = "Bot has no agents configured"
    elif not is_active:
        error = "Listener thread stopped (check logs)"
    
    return {
        "active": is_active,
        "status": status,
        "error": error,
        "job_id": f"ws-listener-{bot_id}",
        "has_agents": has_agents,
    }


def ensure_ws_listener(bot_id: int) -> None:
    """Start a websocket listener thread for a bot if not already running."""
    with _listener_threads_lock:
        thread = _listener_threads.get(bot_id)
        if thread and thread.is_alive():
            logger.debug("Websocket listener already running for bot %s", bot_id)
            return
        
        # Clean up dead thread if exists
        if thread and not thread.is_alive():
            logger.info("Cleaning up dead listener thread for bot %s", bot_id)
            _listener_threads.pop(bot_id, None)
        
        # Start new listener thread
        logger.info("Starting websocket listener thread for bot %s", bot_id)
        thread = threading.Thread(
            target=run_websocket_listener,
            args=(bot_id,),
            name=f"ws-listener-{bot_id}",
            daemon=True,
        )
        thread.start()
        _listener_threads[bot_id] = thread
        logger.info("Websocket listener thread started for bot %s", bot_id)
