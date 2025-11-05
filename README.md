# Effervesce Hub

**Build, test, and scale your conversational AI teams.**

Effervesce Hub is a shared environment for developing and studying group chatbots.  
It combines research infrastructure and deployable tools that make it easy to create, host, and evaluate conversational AI systems — from single agents to multi-bot setups.

---

## 🚀 Overview

Effervesce Hub provides:

- **Mattermost Server** – Slack-like open-source team chat for experiments
- **Bot Service Layer** – manages LLM-powered agents and routes conversations
- **Docker Compose Setup** – single command to launch all services
- **Local or CSC Hosting** – supports on-premise (CSC VM) or remote deployment

---

## 🧱 Tech Stack

| Component | Technology | Description |
|------------|-------------|-------------|
| **Team Chat Platform** | Mattermost | Open-source alternative to Slack, hosts the group conversations |
| **Backend / Bot Service** | Python 3.11 + FastAPI | REST API managing bot creation, message routing, and LLM calls (served from `/dashboard`) |
| **LLM Runtime** | Ollama / local models (LLaMA, Qwen, Mistral) | Runs locally on VM for privacy-compliant experiments |
| **Optional Remote Models** | OpenAI / HuggingFace API endpoints | Used if local resources are insufficient |
| **Container Orchestration** | Docker + Docker Compose | Unified setup for all components |
| **Database** | PostgreSQL | Stores bot configurations and conversation logs |
| **Hosting** | CSC VM (Mattermost + Bot Service), private WordPress server | Front page hosted separately (already paid until end of 2026) |

---

## 🧩 Directory Structure

```bash
effervesce-hub/
├── frontend/               # WordPress or static site
├── mattermost/             # Docker configs for Mattermost server
├── bot_service/            # FastAPI backend
│   ├── main.py             # Entry point for API
│   ├── models/             # LLM adapters, prompt templates
│   ├── routes/             # API routes
│   └── requirements.txt
├── docker-compose.yml
└── README.md

```

---

## ▶️ Running the Bot Service Locally

These instructions assume you want to run the FastAPI dashboard that lives in `bot_service/`.

1. **Create and activate a virtualenv**

   ```bash
   cd ./bot_service
   python -m venv .venv
   source .venv/bin/activate
   pip install -e .[dev]
   ```

2. **Export the required environment variables** (replace the example secrets with your own values):

   ```bash
   export DASHBOARD_BASE_PATH=/dashboard
   export DASHBOARD_PASSWORD="change-me"
   export SESSION_SECRET="session-secret"
   export FERNET_KEY="$(python - <<'PY'
from cryptography.fernet import Fernet
print(Fernet.generate_key().decode())
PY
)"
   export MATTERMOST_URL="https://chat.example.org"
   export MATTERMOST_SCHEME=https
   export MATTERMOST_PORT=443
   export DB_URL="sqlite:///./bot.db"
   export REDIS_URL="redis://localhost:6379/0"
   ```

3. **Start the FastAPI API + dashboard**

   ```bash
   uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```

   If you see `Address already in use`, another copy of the service is already bound to `8000` (likely the production instance). Either stop the existing process (`sudo lsof -i :8000` to identify it, then stop the service or kill the PID) or run your local process on another port, e.g. `--port 8001`.

4. **Run the background worker (optional but recommended for full functionality)** in a second shell with the same virtualenv + environment variables:

   ```bash
   python -m worker.worker
   ```

5. **Open the dashboard** at `http://localhost:8000/dashboard/login` (or the port you chose). When reverse-proxied through Nginx, the public URL is `https://chat.example.org/dashboard/login`.

---

## ℹ️ Helpful References

- Detailed bot-service docs: `bot_service/README.md`
- Nginx reverse proxy sample: `/etc/nginx/sites-enabled/mattermost`
- Mattermost service notes: `Mattermost_Service_Info.md`
