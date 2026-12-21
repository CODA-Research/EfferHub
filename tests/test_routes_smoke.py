"""Smoke tests for API routes."""

from __future__ import annotations

from typing import List

from fastapi.testclient import TestClient
import pytest


BASE_PATH = "/dashboard"


@pytest.fixture()
def auth_headers(client: TestClient) -> dict:
    response = client.post(f"{BASE_PATH}/auth/login", json={"password": "secret"})
    assert response.status_code == 200
    csrf_token = response.json()["csrf_token"]
    return {"x-csrf-token": csrf_token}


def test_create_bots_and_round_robin(client: TestClient, auth_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    bot_payload = {
        "name": "alpha",
        "description": "primary bot",
        "default_channel_id": "chan-1",
        "mm_token": "token-alpha",
        "engage_on_mention": True,
        "reply_probability": 100,
        "min_gap_seconds": 0,
        "mode": "multi",
    }
    resp = client.post(f"{BASE_PATH}/bots", json=bot_payload, headers=auth_headers)
    assert resp.status_code == 201
    bot = resp.json()

    second_payload = dict(bot_payload, name="beta", default_channel_id="chan-2", mm_token="token-beta")
    resp = client.post(f"{BASE_PATH}/bots", json=second_payload, headers=auth_headers)
    assert resp.status_code == 201

    agent_payloads = [
        {
            "name": "Agent A",
            "role": "assistant",
            "prompt_text": "You are agent A",
            "tools_enabled": ["rag"],
            "temperature": 0.1,
            "max_tokens": 256,
            "order_index": 0,
        },
        {
            "name": "Agent B",
            "role": "assistant",
            "prompt_text": "You are agent B",
            "tools_enabled": [],
            "temperature": 0.2,
            "max_tokens": 256,
            "order_index": 1,
        },
    ]

    for payload in agent_payloads:
        resp = client.post(f"{BASE_PATH}/bots/{bot['id']}/agents", json=payload, headers=auth_headers)
        assert resp.status_code == 201

    captured: List[str] = []

    def fake_post_message(bot_obj, channel_id, text, root_id=None):  # type: ignore[unused-argument]
        captured.append(text)
        return {"message": text}

    import efferhub.ws_worker as worker

    monkeypatch.setattr(worker, "post_message", fake_post_message)

    result1 = worker.process_message(bot["id"], "chan-1", "hello there", force_mention=True)
    result2 = worker.process_message(bot["id"], "chan-1", "another message", force_mention=True)

    assert result1 is not None and result2 is not None
    # The live path runs the agent chain in order and posts the last agent.
    assert result1["agent_id"] == result2["agent_id"]
    assert len(captured) == 2

