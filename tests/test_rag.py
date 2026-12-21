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
        "prompt_text": "Use retrieved knowledge:\n<ADDITIONAL_CONTEXT>",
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

    import efferhub.ws_worker as worker

    monkeypatch.setattr(worker, "post_message", fake_post_message)

    result = worker.process_message(bot["id"], "chan-99", "Tell me more {RAG}", force_mention=True)
    assert result is not None
    assert "Mattermost bots respond" in captured["message"]


def test_select_chunks_drops_weak_and_neighboring_passages() -> None:
    from efferhub.rag.store import select_chunks

    candidates = [
        {"score": 0.80, "file_id": "1", "chunk_index": 4, "text": "best"},
        {"score": 0.78, "file_id": "1", "chunk_index": 5, "text": "neighbor"},
        {"score": 0.70, "file_id": "1", "chunk_index": 3, "text": "other neighbor"},
        {"score": 0.66, "file_id": "2", "chunk_index": 0, "text": "other file"},
        {"score": 0.40, "file_id": "1", "chunk_index": 10, "text": "too weak"},
    ]
    selected = select_chunks(candidates, top_k=10, min_score=0.45)
    assert [item["text"] for item in selected] == ["best", "other file"]


def test_rag_query_keeps_newest_text_inside_embedder_budget() -> None:
    from efferhub.ws_worker import _fit_rag_query

    pieces = ["early question about principles", "short reply", "what did the paper say about legitimacy?"]
    fitted = _fit_rag_query(pieces, budget=60)
    assert fitted.endswith("what did the paper say about legitimacy?")
    assert "early question" not in fitted
    assert len(fitted) <= 60


def test_additional_context_tag_is_replaced_regardless_of_case() -> None:
    from types import SimpleNamespace

    from efferhub.llm import _compose_prompt

    agent = SimpleNamespace(id=1, name="tester", prompt_text="Use this:\n<additional_context>\nThen answer.")
    prompt = _compose_prompt(agent, "hello", "Source notes (v1) >> 'a fact'", "", None)
    assert "<additional_context>" not in prompt.lower()
    assert "Source notes (v1)" in prompt
    assert "Relevant context:" not in prompt

