"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .api import routes_admin, routes_agents, routes_auth, routes_bots
from .config import get_settings
from .db import init_db
from .logging import configure_logging
from .models import Bot
from .security import issue_csrf_token, require_admin_session


logger = logging.getLogger(__name__)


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

        from .db import engine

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
            },
        )

    @app.get(with_base("/bots/{bot_id}/rag/view"), response_class=HTMLResponse)
    async def rag_page(request: Request, bot_id: int) -> HTMLResponse:
        require_admin_session(request)
        csrf_token = issue_csrf_token(request)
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

    if base_path:

        @app.get(base_path, include_in_schema=False)
        async def base_redirect() -> RedirectResponse:
            return RedirectResponse(url=with_base("/"), status_code=308)

    return app


app = create_app()


