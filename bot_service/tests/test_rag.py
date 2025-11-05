"""Tests for RAG integration."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest


BASE_PATH = "/dashboard"


@pytest.fixture()
def auth_headers(client: TestClient) -> dict:
    response = client.post(f"{BASE_PATH}/auth/login", json={"password": "secret"})
    token = response.json()["csrf_token"]
    return {"x-csrf-token": token}


def test_rag_retrieval(client: TestClient, auth_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    bot_payload = {
        "name": "ragbot",
        "description": "rag enabled",
        "default_channel_id": "chan-99",
        "mm_token": "token-rag-123",
        "engage_on_mention": True,
        "reply_probability": 100,
        "min_gap_seconds": 0,
        "mode": "multi",
    }
    resp = client.post(f"{BASE_PATH}/bots", json=bot_payload, headers=auth_headers)
    bot = resp.json()

    agent_payload = {
        "name": "Researcher",
        "role": "assistant",
        "prompt_text": "Use retrieved knowledge",
        "tools_enabled": ["rag"],
        "temperature": 0.2,
        "max_tokens": 256,
        "order_index": 0,
    }
    resp = client.post(f"{BASE_PATH}/bots/{bot['id']}/agents", json=agent_payload, headers=auth_headers)
    assert resp.status_code == 201

    files = {"file": ("notes.txt", b"Mattermost bots respond with context from docs.", "text/plain")}
    resp = client.post(f"{BASE_PATH}/bots/{bot['id']}/rag/upload", files=files, headers=auth_headers)
    assert resp.status_code == 201

    captured = {}

    def fake_post_message(bot_obj, channel_id, text, root_id=None):  # type: ignore[unused-argument]
        captured["message"] = text
        return {"message": text}

    import app.ws_worker as worker

    monkeypatch.setattr(worker, "post_message", fake_post_message)

    result = worker.process_message(bot["id"], "chan-99", "Tell me more {RAG}", force_mention=True)
    assert result is not None
    assert "Mattermost bots respond" in captured["message"]

