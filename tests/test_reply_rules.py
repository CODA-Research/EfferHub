"""Turn decisions used before a bot posts."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from efferhub.crypto import decrypt_bot_token, encrypt_token
from efferhub.llm import strip_think_blocks
from efferhub.turn_policy import _timestamp_storage


BASE_PATH = "/dashboard"


@pytest.fixture()
def auth_headers(client: TestClient) -> dict:
    response = client.post(f"{BASE_PATH}/auth/login", json={"password": "secret"})
    assert response.status_code == 200
    return {"x-csrf-token": response.json()["csrf_token"]}


def _create_bot(client: TestClient, headers: dict, **overrides) -> dict:
    payload = {
        "name": "alpha",
        "description": "test bot",
        "default_channel_id": "chan-1",
        "mm_token": "token-alpha",
        "engage_on_mention": True,
        "reply_probability": 0,
        "min_gap_seconds": 30,
        "mode": "multi",
    }
    payload.update(overrides)
    response = client.post(f"{BASE_PATH}/bots", json=payload, headers=headers)
    assert response.status_code == 201
    bot = response.json()
    agent = {
        "name": "Main",
        "role": "assistant",
        "prompt_text": "Reply briefly.",
        "tools_enabled": [],
        "temperature": 0.1,
        "max_tokens": 64,
        "order_index": 0,
    }
    created = client.post(f"{BASE_PATH}/bots/{bot['id']}/agents", json=agent, headers=headers)
    assert created.status_code == 201
    return bot


def test_mention_overrides_probability_and_gap(client: TestClient, auth_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from efferhub import ws_worker

    bot = _create_bot(client, auth_headers)
    posted: list[str] = []
    monkeypatch.setattr(ws_worker, "post_message", lambda bot_obj, channel_id, text, root_id=None: posted.append(text) or {"id": "p1"})

    skipped = ws_worker.process_message(bot["id"], "chan-1", "hello there")
    mentioned = ws_worker.process_message(bot["id"], "chan-1", "@alpha hello there", force_mention=True)

    assert skipped is None
    assert mentioned is not None
    assert posted == ["mock reply"]


def test_direct_message_bypasses_turn_rules(client: TestClient, auth_headers: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from efferhub import ws_worker

    bot = _create_bot(client, auth_headers, min_gap_seconds=3600, reply_probability=0)
    posted: list[str] = []
    monkeypatch.setattr(ws_worker, "post_message", lambda bot_obj, channel_id, text, root_id=None: posted.append(text) or {"id": "p1"})
    _timestamp_storage[f"bot:{bot['id']}:channel:chan-1:last_ts"] = 10**12

    result = ws_worker.process_message(
        bot["id"],
        "chan-1",
        "hello from a private chat",
        force_mention=True,
        bypass_min_gap=True,
        is_direct_message=True,
    )

    assert result is not None
    assert posted == ["mock reply"]


def test_abstention_detection() -> None:
    from efferhub.ws_worker import _is_abstain

    assert _is_abstain("NO_INTERVENTION")
    assert _is_abstain('{"intervention_needed": false}')
    assert _is_abstain('{"speak": false, "why": "people are talking"}')
    assert not _is_abstain('{"speak": true, "why": "someone asked"}')
    assert not _is_abstain("I think we should continue.")


def test_think_blocks_are_removed() -> None:
    assert strip_think_blocks("<think>plan</think>\nHello") == "Hello"


def test_duplicate_reply_check() -> None:
    from efferhub.ws_worker import repeats_own_previous_message

    posts = [{"user_id": "bot-1", "create_at": 1, "message": "Same text"}]
    assert repeats_own_previous_message(posts, "bot-1", "Same text")
    assert not repeats_own_previous_message(posts, "bot-1", "Different text")


def test_unknown_mentions_are_stripped() -> None:
    from efferhub.ws_worker import sanitize_reply_mentions

    cleaned = sanitize_reply_mentions("Hi @Nora and @stranger", {"nora"})
    assert cleaned == "Hi @Nora and stranger"


def test_undecryptable_token_is_skipped() -> None:
    token = encrypt_token("live-token")
    assert decrypt_bot_token("Facilion", token) == "live-token"
    assert decrypt_bot_token("Facilion", "not-a-valid-token") is None
