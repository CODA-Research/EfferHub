"""Test fixtures for the bot service."""

from __future__ import annotations

import os
from typing import Generator

import fakeredis
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient


@pytest.fixture(scope="session", autouse=True)
def configure_env(tmp_path_factory: pytest.TempPathFactory) -> Generator[None, None, None]:
    tmp_dir = tmp_path_factory.mktemp("data")
    db_path = tmp_dir / "test.db"
    rag_path = tmp_dir / "rag"

    os.environ["MATTERMOST_URL"] = "https://example.org"
    os.environ["MATTERMOST_SCHEME"] = "https"
    os.environ["MATTERMOST_PORT"] = "443"
    os.environ["DB_URL"] = f"sqlite:///{db_path}"
    os.environ["REDIS_URL"] = "redis://localhost:6379/0"
    os.environ["DASHBOARD_PASSWORD"] = "secret"
    os.environ["FERNET_KEY"] = Fernet.generate_key().decode()
    os.environ["LOG_LEVEL"] = "INFO"
    os.environ["RAG_ENABLED"] = "true"
    os.environ["RAG_DIR"] = str(rag_path)
    os.environ["SESSION_SECRET"] = "session-secret"
    os.environ.setdefault("METRICS_NAMESPACE", "test")

    from app.config import get_settings
    from app.db import init_db

    get_settings.cache_clear()  # type: ignore[attr-defined]
    init_db()
    yield
    get_settings.cache_clear()  # type: ignore[attr-defined]


@pytest.fixture()
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> fakeredis.FakeRedis:
    redis_instance = fakeredis.FakeRedis()

    from app import queues
    from app import ws_worker

    monkeypatch.setattr(queues, "get_redis", lambda: redis_instance)
    monkeypatch.setattr(ws_worker, "get_redis", lambda: redis_instance)
    return redis_instance


@pytest.fixture()
def client(fake_redis: fakeredis.FakeRedis, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from app import runtime
    from app.main import app

    monkeypatch.setattr(runtime, "ensure_ws_listener", lambda bot_id: None)
    with TestClient(app) as test_client:
        yield test_client


