"""Test fixtures for the bot service."""

from __future__ import annotations

import os
from typing import Generator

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
    os.environ["EFFERHUB_DATA_DIR"] = str(tmp_dir)
    os.environ["DB_URL"] = f"sqlite:///{db_path}"
    os.environ["DASHBOARD_PASSWORD"] = "secret"
    os.environ["FERNET_KEY"] = Fernet.generate_key().decode()
    os.environ["LOG_LEVEL"] = "INFO"
    os.environ["RAG_ENABLED"] = "true"
    os.environ["RAG_DIR"] = str(rag_path)
    os.environ["SESSION_SECRET"] = "session-secret"
    os.environ.setdefault("METRICS_NAMESPACE", "test")

    from efferhub.config import get_settings
    from efferhub.db import init_db

    get_settings.cache_clear()  # type: ignore[attr-defined]
    init_db()
    yield
    get_settings.cache_clear()  # type: ignore[attr-defined]


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from efferhub import runtime
    from efferhub.main import app

    monkeypatch.setattr(runtime, "ensure_ws_listener", lambda bot_id: None)
    with TestClient(app) as test_client:
        yield test_client


