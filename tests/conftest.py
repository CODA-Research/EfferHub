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


@pytest.fixture(autouse=True)
def offline_services(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests offline: no Ollama, Mattermost, or model downloads."""

    def fake_llm(agent, user_message, rag_chunks=None, conversation_history=None, agent_outputs=None):
        chunks = list(rag_chunks or [])
        extra = " ".join(str(chunk.get("text", "")) for chunk in chunks)
        return f"mock reply {extra}".strip()

    def fake_embed(texts, model_name, allow_partial=False):
        return [[0.1, 0.2, 0.3] for _ in texts]

    monkeypatch.setattr("efferhub.main._load_ollama_models", lambda: None)
    monkeypatch.setattr("efferhub.ws_worker.generate_llm_reply", fake_llm)
    monkeypatch.setattr("efferhub.rag.store.embed_texts", fake_embed)
    monkeypatch.setattr("efferhub.rag.store.ensure_embedding_model_available", lambda model_name: model_name)
    monkeypatch.setattr("efferhub.rag.store._list_ollama_models", lambda: ["mxbai-embed-large"])
    monkeypatch.setattr("efferhub.ws_worker.fetch_thread_messages", lambda *args, **kwargs: [])
    monkeypatch.setattr("efferhub.ws_worker.fetch_recent_channel_posts", lambda *args, **kwargs: [])
    monkeypatch.setattr("efferhub.ws_worker.publish_typing_indicator", lambda *args, **kwargs: None)
    monkeypatch.setattr("efferhub.posts.fetch_thread_messages", lambda *args, **kwargs: [])
    monkeypatch.setattr("efferhub.posts.fetch_recent_channel_posts", lambda *args, **kwargs: [])
    monkeypatch.setattr("efferhub.posts.publish_typing_indicator", lambda *args, **kwargs: None)
    monkeypatch.setattr("efferhub.runtime.ensure_ws_listener", lambda bot_id: None)
    monkeypatch.setattr("efferhub.api.routes_bots.ensure_ws_listener", lambda bot_id: None)
    monkeypatch.setattr("efferhub.api.routes_agents.ensure_ws_listener", lambda bot_id: None)
    monkeypatch.setattr("efferhub.main.ensure_ws_listener", lambda bot_id: None)


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from efferhub import runtime
    from efferhub.main import app

    monkeypatch.setattr(runtime, "ensure_ws_listener", lambda bot_id: None)
    with TestClient(app) as test_client:
        yield test_client


