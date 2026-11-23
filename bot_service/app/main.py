"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path
from typing import List

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .api import routes_admin, routes_agents, routes_auth, routes_bots
from .config import get_settings
from .db import engine, init_db
from .logging import configure_logging
from .models import Agent, Bot
from .runtime import ensure_ws_listener
from .security import issue_csrf_token, require_admin_session


logger = logging.getLogger(__name__)

# Cache for Ollama models loaded on startup
_ollama_models_cache: List[str] = []


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()
    init_db()

    base_path = settings.dashboard_base_path

    def with_base(path: str) -> str:
        if not base_path:
            return path
        if path == "/":
            return f"{base_path}/"
        if path.startswith("/"):
            return f"{base_path}{path}"
        return f"{base_path}/{path}"

    app = FastAPI(title="Mattermost Multi-Bot Service", version="0.1.0")
    app.add_middleware(SessionMiddleware, secret_key=settings.session_secret, max_age=86400)

    templates = Jinja2Templates(directory=Path(__file__).parent / "web")
    templates.env.globals["base_path"] = base_path
    templates.env.globals["with_base"] = with_base

    app.mount(with_base("/static"), StaticFiles(directory=Path(__file__).parent / "web"), name="static")

    router_prefix = base_path or ""
    app.include_router(routes_auth.router, prefix=router_prefix)
    app.include_router(routes_bots.router, prefix=router_prefix)
    app.include_router(routes_agents.router, prefix=router_prefix)
    app.include_router(routes_admin.router, prefix=router_prefix)

    @app.get(with_base("/login"), response_class=HTMLResponse)
    async def login_page(request: Request) -> HTMLResponse:
        if request.session.get("admin_authenticated"):
            return RedirectResponse(url=with_base("/"), status_code=302)
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "base_path": base_path,
                "static_path": with_base("/static"),
                "home_path": with_base("/"),
            },
        )

    @app.get(with_base("/"), response_class=HTMLResponse)
    async def dashboard(request: Request) -> HTMLResponse:
        try:
            require_admin_session(request)
        except Exception:  # pragma: no cover - handled via redirect
            return RedirectResponse(url=with_base("/login"), status_code=302)

        csrf_token = issue_csrf_token(request)
        return templates.TemplateResponse(
            "index.html",
            {
                "request": request,
                "csrf_token": csrf_token,
                "base_path": base_path,
                "static_path": with_base("/static"),
                "home_path": with_base("/"),
            },
        )

    @app.get(with_base("/bots/{bot_id}/view"), response_class=HTMLResponse)
    async def bot_detail_page(request: Request, bot_id: int) -> HTMLResponse:
        require_admin_session(request)
        csrf_token = issue_csrf_token(request)

        from sqlmodel import Session

        with Session(engine) as session:
            bot = session.get(Bot, bot_id)
            if not bot:
                return RedirectResponse(url=with_base("/"), status_code=302)

        return templates.TemplateResponse(
            "bot_detail.html",
            {
                "request": request,
                "bot_id": bot_id,
                "csrf_token": csrf_token,
                "base_path": base_path,
                "static_path": with_base("/static"),
                "home_path": with_base("/"),
            },
        )

    @app.get(with_base("/bots/{bot_id}/agents/view"), response_class=HTMLResponse)
    async def agents_page(request: Request, bot_id: int) -> HTMLResponse:
        require_admin_session(request)
        csrf_token = issue_csrf_token(request)
        return templates.TemplateResponse(
            "agents.html",
            {
                "request": request,
                "bot_id": bot_id,
                "csrf_token": csrf_token,
                "base_path": base_path,
                "static_path": with_base("/static"),
                "home_path": with_base("/"),
                "available_models": _ollama_models_cache,
            },
        )

    @app.get(with_base("/bots/{bot_id}/rag/view"), response_class=HTMLResponse)
    async def rag_page(request: Request, bot_id: int) -> HTMLResponse:
        require_admin_session(request)
        csrf_token = issue_csrf_token(request)

        from sqlmodel import Session

        with Session(engine) as session:
            bot = session.get(Bot, bot_id)
            if not bot:
                return RedirectResponse(url=with_base("/"), status_code=302)

        return templates.TemplateResponse(
            "rag.html",
            {
                "request": request,
                "bot_id": bot_id,
                "csrf_token": csrf_token,
                "base_path": base_path,
                "static_path": with_base("/static"),
                "home_path": with_base("/"),
            },
        )

    @app.get(with_base("/bots/{bot_id}/logs"), response_class=HTMLResponse)
    async def logs_page(request: Request, bot_id: int) -> HTMLResponse:
        require_admin_session(request)
        csrf_token = issue_csrf_token(request)
        return templates.TemplateResponse(
            "bot_logs.html",
            {
                "request": request,
                "bot_id": bot_id,
                "csrf_token": csrf_token,
                "base_path": base_path,
                "static_path": with_base("/static"),
                "home_path": with_base("/"),
            },
        )

    if base_path:

        @app.get(base_path, include_in_schema=False)
        async def base_redirect() -> RedirectResponse:
            return RedirectResponse(url=with_base("/"), status_code=308)

    @app.on_event("startup")
    async def startup_init() -> None:
        """Initialize websocket listeners for all existing bots on startup and load Ollama models."""
        # Load Ollama models on startup
        _load_ollama_models()
        
        logger.info("Initializing websocket listeners for existing bots...")
        try:
            from sqlmodel import Session, select

            with Session(engine) as session:
                bots = session.exec(select(Bot)).all()
                for bot in bots:
                    # Only start listener if bot has at least one agent
                    agents = session.exec(select(Agent).where(Agent.bot_id == bot.id)).all()
                    if agents:
                        logger.info("Starting websocket listener for bot %s (%s)", bot.id, bot.name)
                        ensure_ws_listener(bot.id)
                    else:
                        logger.debug("Skipping bot %s (%s) - no agents configured", bot.id, bot.name)
        except Exception:  # pragma: no cover - defensive logging
            logger.exception("Failed to initialize websocket listeners on startup")

    @app.on_event("shutdown")
    async def shutdown_cleanup() -> None:
        """Clean up listener threads on shutdown."""
        from .runtime import _listener_threads, _listener_threads_lock
        
        logger.info("Shutting down websocket listeners...")
        with _listener_threads_lock:
            threads = list(_listener_threads.values())
            _listener_threads.clear()
        
        # Threads are daemon threads, so they'll be killed when main process exits
        # But we can log that we're shutting down
        logger.info("Shutdown complete (%d listener threads were running)", len(threads))

    return app


def _load_ollama_models() -> None:
    """Load available Ollama models on startup and cache them."""
    global _ollama_models_cache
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
            _ollama_models_cache = models
            logger.info("Loaded %d Ollama models on startup: %s", len(models), ", ".join(models) if models else "none")
    except httpx.HTTPError as e:
        logger.warning("Failed to fetch Ollama models on startup: %s", e)
        _ollama_models_cache = []
    except Exception as e:
        logger.exception("Unexpected error fetching Ollama models on startup")
        _ollama_models_cache = []


app = create_app()


