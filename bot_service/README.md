# Mattermost Multi-Bot Service

This project provides a single FastAPI service capable of running multiple Mattermost bots on one host. It includes an HTMX/Alpine.js admin dashboard, Redis-backed background workers, and optional FAISS-based retrieval-augmented generation (RAG) per agent.

## Features
- Register any number of bots, each with a dedicated Mattermost bot token
- Round-robin agent selection with per-channel throttling and mention probability controls
- Live add/remove/update of bots and agents from the dashboard
- Redis-backed job queue (RQ) for websocket listeners, message posting, and RAG indexing
- Agent-level RAG using FAISS indexes with `{RAG}` trigger tokens in messages
- JSON logging, Prometheus metrics (`/metrics`), and health checks (`/healthz`)

## Prerequisites
- Python 3.11+
- Redis 7+
- Mattermost server with bot accounts enabled

## Quick Start (Docker Compose)
1. Copy `.env.example` to `.env` and fill in your values:
   ```bash
   cp .env.example .env
   ```
   - Generate a Fernet key (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
   - Choose a strong `SESSION_SECRET` and `DASHBOARD_PASSWORD`.
2. Launch the stack:
   ```bash
   cd docker
   docker compose up --build
   ```
3. Visit `http://localhost:8000/dashboard/login` and sign in with `DASHBOARD_PASSWORD` (the dashboard lives under `/dashboard`).

The Compose file runs three containers: the FastAPI app, an RQ worker, and Redis. RAG data is stored under `./data` on the host.

## Bot Token & Channel Setup
1. In Mattermost, create bot accounts for each agent via **System Console → Integration Management → Bot Accounts**.
2. Copy the generated **Bot Token** and assign the bot to the target team/channel.
3. Capture the channel ID from the channel URL (the last path segment).
4. Grant the bot permission to post in the channel (add it as a member).

## Using the Dashboard
1. **Create Bots**: Provide the bot token, default channel, and turn-taking controls. Tokens are encrypted at rest using Fernet.
2. **Add Agents**: Each bot can have one or more agents. Round-robin order follows `order_index` (low to high).
3. **Simulate Traffic**: Use the bot detail page to enqueue simulated messages for testing.
4. **Monitor Workers**: `/workers` reports queued jobs; logs appear in JSON on stdout.

### Round-Robin Verification
Add two agents with distinct prompts. Send multiple simulated messages—responses alternate between agents while respect min-gap throttling.

### RAG Uploads & Triggers
1. Navigate to **Manage RAG Files** for a bot.
2. Upload `.txt` documents; they are chunked, embedded, and indexed in FAISS.
3. Ensure the relevant agent has `rag` listed under **Tools**.
4. Mention the bot with a message containing `{RAG}` (e.g., `@bot summarize this {RAG}`). The worker retrieves top matches and appends cited snippets to the generated reply context.

## Running Locally (without Docker)
```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .[dev]

export DASHBOARD_BASE_PATH=/dashboard
export DASHBOARD_PASSWORD="change-me"
export SESSION_SECRET="session-secret"
export FERNET_KEY="$(python - <<'PY'
from cryptography.fernet import Fernet
print(Fernet.generate_key().decode())
PY
)"

uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

If you receive `Address already in use`, another instance is already bound to `8000`. Stop that service (for example, `sudo lsof -i :8000`) or pick another port via `--port 8001`.

Start the RQ worker in another shell (with the same virtualenv + environment variables):
```bash
python -m worker.worker
```

## Testing & Linting
```bash
pytest
ruff check .
black --check .
```

## Security Notes
- Secrets (bot tokens, dashboard password) are never logged and tokens are stored encrypted with Fernet.
- Admin authentication uses a shared password from the environment, hashed in-memory via bcrypt.
- Session cookies are signed; all write endpoints require CSRF tokens.
- Logs are JSON-formatted and omit sensitive payloads.
- Restrict dashboard access via network controls or reverse proxy as appropriate.

## Operational Tips
- Use `METRICS_NAMESPACE` to differentiate multiple deployments.
- Run multiple worker instances for high-volume teams; selectors use Redis to stay consistent.
- Rotate Fernet keys carefully—re-encrypt stored tokens before changing the key.
- Backup `bot.db` (SQLite) and `data/rag` directories regularly.


