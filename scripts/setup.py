#!/usr/bin/env python3
"""Create the quickstart Mattermost team, demo channel, and example bot.

Safe to run again. Existing users, teams, channels, bots, and agents are left
in place. Tokens and passwords are never printed.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


OLLAMA_URL = env("OLLAMA_URL", "http://ollama:11434").rstrip("/")
MM_URL = env("MM_URL", "http://mattermost:8065").rstrip("/")
EFFERHUB_URL = env("EFFERHUB_URL", "http://efferhub:8000").rstrip("/")
DASHBOARD = EFFERHUB_URL + env("DASHBOARD_BASE_PATH", "/dashboard")
ADMIN_USER = env("MM_ADMIN_USER", "admin")
ADMIN_EMAIL = env("MM_ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = env("MM_ADMIN_PASSWORD")
DASHBOARD_PASSWORD = env("DASHBOARD_PASSWORD")
CHAT_MODEL = env("OLLAMA_MODEL", "qwen3:1.7b")
EMBED_MODEL = env("RAG_EMBEDDING_MODEL", "mxbai-embed-large")
EXAMPLE_PATH = Path(env("EXAMPLE_PATH", "/examples/agents/effervesce-1.0.json"))
STATE_DIR = Path(env("SETUP_STATE", "/state"))
TOKEN_FILE = STATE_DIR / "effervesce.token"
TEAM_NAME = "research"
CHANNEL_NAME = "demo"
BOT_USERNAME = "effervesce"


class ApiError(RuntimeError):
    def __init__(self, status: int, payload: object) -> None:
        self.status = status
        self.payload = payload
        message = "request failed"
        if isinstance(payload, dict):
            message = str(payload.get("message") or payload.get("id") or message)
        super().__init__(f"HTTP {status}: {message}")


def request(method: str, url: str, payload: dict | None = None, headers: dict | None = None, timeout: float = 60):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if payload is not None:
        req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = response.read()
            parsed = json.loads(body) if body else {}
            return response.status, parsed, response.headers
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {}
        raise ApiError(exc.code, parsed) from None


def wait_for(label: str, url: str, attempts: int = 60) -> None:
    for _ in range(attempts):
        try:
            request("GET", url, timeout=5)
            print(f"{label} is ready", flush=True)
            return
        except Exception:
            time.sleep(5)
    raise SystemExit(f"{label} did not become ready: {url}")


def pull_model(name: str) -> None:
    print(f"Ensuring Ollama model {name}", flush=True)
    payload = json.dumps({"name": name, "stream": True}).encode()
    req = urllib.request.Request(OLLAMA_URL + "/api/pull", data=payload, method="POST")
    req.add_header("Content-Type", "application/json")
    last = ""
    try:
        with urllib.request.urlopen(req, timeout=3600) as response:
            for line in response:
                if not line.strip():
                    continue
                event = json.loads(line)
                if event.get("error"):
                    raise SystemExit(f"Ollama could not pull {name}")
                status = event.get("status") or ""
                if status and status != last:
                    print(f"  {name}: {status}", flush=True)
                    last = status
    except urllib.error.URLError as exc:
        raise SystemExit(f"Could not reach Ollama at {OLLAMA_URL}") from exc


def mm(method: str, path: str, token: str | None = None, payload: dict | None = None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return request(method, MM_URL + path, payload, headers)


def ensure_admin() -> str:
    if not ADMIN_PASSWORD:
        raise SystemExit("MM_ADMIN_PASSWORD is empty. It is read from .env.")
    try:
        mm(
            "POST",
            "/api/v4/users",
            payload={
                "email": ADMIN_EMAIL,
                "username": ADMIN_USER,
                "password": ADMIN_PASSWORD,
            },
        )
        print("Created the Mattermost admin account", flush=True)
    except ApiError as exc:
        if exc.status not in {400, 403}:
            raise
        print("Mattermost admin account already exists", flush=True)
    status, _body, headers = request(
        "POST",
        MM_URL + "/api/v4/users/login",
        {"login_id": ADMIN_USER, "password": ADMIN_PASSWORD},
    )
    token = headers.get("Token")
    if status != 200 or not token:
        raise SystemExit("Could not log in to Mattermost. Check MM_ADMIN_USER and MM_ADMIN_PASSWORD in .env.")
    return token


def ensure_team(token: str) -> str:
    try:
        _status, team, _headers = mm("GET", f"/api/v4/teams/name/{TEAM_NAME}", token)
        print("Team already exists", flush=True)
        return team["id"]
    except ApiError as exc:
        if exc.status != 404:
            raise
    _status, team, _headers = mm(
        "POST",
        "/api/v4/teams",
        token,
        {"name": TEAM_NAME, "display_name": "Research", "type": "O"},
    )
    print("Created the research team", flush=True)
    return team["id"]


def ensure_channel(token: str, team_id: str) -> str:
    try:
        _status, channel, _headers = mm(
            "GET",
            f"/api/v4/teams/{team_id}/channels/name/{CHANNEL_NAME}",
            token,
        )
        print("Demo channel already exists", flush=True)
        return channel["id"]
    except ApiError as exc:
        if exc.status != 404:
            raise
    _status, channel, _headers = mm(
        "POST",
        "/api/v4/channels",
        token,
        {
            "team_id": team_id,
            "name": CHANNEL_NAME,
            "display_name": "Demo",
            "type": "O",
        },
    )
    print("Created the demo channel", flush=True)
    return channel["id"]


def ensure_bot(token: str, team_id: str, channel_id: str) -> str:
    user_id = ""
    try:
        _status, user, _headers = mm("GET", f"/api/v4/users/username/{BOT_USERNAME}", token)
        user_id = user["id"]
        print("Example bot account already exists", flush=True)
    except ApiError as exc:
        if exc.status != 404:
            raise
        _status, bot, _headers = mm(
            "POST",
            "/api/v4/bots",
            token,
            {
                "username": BOT_USERNAME,
                "display_name": "Effervesce",
                "description": "Example conversational bot",
            },
        )
        user_id = bot.get("user_id") or bot.get("user", {}).get("id")
        print("Created the example bot account", flush=True)
    if not user_id:
        raise SystemExit("Mattermost did not return a bot user id")
    for method, path, payload in (
        ("POST", f"/api/v4/teams/{team_id}/members", {"team_id": team_id, "user_id": user_id}),
        ("POST", f"/api/v4/channels/{channel_id}/members", {"user_id": user_id}),
    ):
        try:
            mm(method, path, token, payload)
        except ApiError as exc:
            if exc.status not in {400, 403}:
                raise
    return user_id


def ensure_token(admin_token: str, user_id: str) -> str:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if TOKEN_FILE.exists():
        stored = TOKEN_FILE.read_text().strip()
        if stored:
            return stored
    _status, created, _headers = mm(
        "POST",
        f"/api/v4/users/{user_id}/tokens",
        admin_token,
        {"description": "efferhub"},
    )
    token = created.get("token") or ""
    if not token:
        raise SystemExit("Mattermost did not return a bot token")
    TOKEN_FILE.write_text(token + "\n")
    os.chmod(TOKEN_FILE, 0o600)
    print("Stored a new bot token in the setup volume", flush=True)
    return token


def dashboard_session():
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(method: str, path: str, payload: dict | None = None, csrf: str | None = None):
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(DASHBOARD + path, data=data, method=method)
        req.add_header("Accept", "application/json")
        if payload is not None:
            req.add_header("Content-Type", "application/json")
        if csrf:
            req.add_header("x-csrf-token", csrf)
        try:
            with opener.open(req, timeout=60) as response:
                body = response.read()
                return response.status, json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                parsed = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                parsed = {}
            raise ApiError(exc.code, parsed) from None

    return call


def register_bot(channel_id: str, bot_token: str) -> None:
    if not DASHBOARD_PASSWORD:
        raise SystemExit("DASHBOARD_PASSWORD is empty. It is read from .env.")
    example = json.loads(EXAMPLE_PATH.read_text())
    call = dashboard_session()
    _status, login = call("POST", "/auth/login", {"password": DASHBOARD_PASSWORD})
    csrf = login.get("csrf_token")
    if not csrf:
        raise SystemExit("Dashboard login did not return a session. Check DASHBOARD_PASSWORD in .env.")
    _status, bots = call("GET", "/bots")
    existing = next((bot for bot in bots if bot.get("name") == example["name"]), None)
    if existing:
        bot_id = existing["id"]
        print("Efferhub bot already exists", flush=True)
    else:
        _status, created = call(
            "POST",
            "/bots",
            {
                "name": example["name"],
                "description": example.get("description") or "",
                "default_channel_id": channel_id,
                "mm_token": bot_token,
                "engage_on_mention": example.get("engage_on_mention", True),
                "reply_probability": example.get("reply_probability", 70),
                "reply_decay_limit": example.get("reply_decay_limit", 0),
                "min_gap_seconds": example.get("min_gap_seconds", 10),
                "on_new_message": example.get("on_new_message", "ignore"),
                "reply_in_thread": example.get("reply_in_thread", False),
                "context_scope": example.get("context_scope", "channel"),
                "mode": "multi",
            },
            csrf,
        )
        bot_id = created["id"]
        print("Registered the example bot in Efferhub", flush=True)
    _status, agents = call("GET", f"/bots/{bot_id}/agents")
    if agents:
        print("Example agent already exists", flush=True)
        return
    for agent in example.get("agents") or []:
        payload = dict(agent)
        payload["model"] = CHAT_MODEL
        call("POST", f"/bots/{bot_id}/agents", payload, csrf)
    print(f"Added the Effervesce 1.0 agent using {CHAT_MODEL}", flush=True)


def main() -> None:
    wait_for("Ollama", OLLAMA_URL + "/api/tags")
    pull_model(CHAT_MODEL)
    pull_model(EMBED_MODEL)
    wait_for("Mattermost", MM_URL + "/api/v4/system/ping")
    admin_token = ensure_admin()
    team_id = ensure_team(admin_token)
    channel_id = ensure_channel(admin_token, team_id)
    user_id = ensure_bot(admin_token, team_id, channel_id)
    bot_token = ensure_token(admin_token, user_id)
    wait_for("Efferhub", DASHBOARD + "/healthz")
    register_bot(channel_id, bot_token)
    print("", flush=True)
    print("Mattermost: http://localhost:8065", flush=True)
    print("Dashboard:  http://127.0.0.1:8000/dashboard/login", flush=True)
    print(f"Mattermost admin username: {ADMIN_USER}", flush=True)
    print("Passwords are in .env: MM_ADMIN_PASSWORD and DASHBOARD_PASSWORD.", flush=True)
    print(f"The example bot is @{BOT_USERNAME} in the demo channel.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except ApiError as exc:
        raise SystemExit(str(exc)) from None
