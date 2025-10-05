# Effervesce Hub

**Build, test, and scale your conversational AI teams.**

Effervesce Hub is a shared environment for developing and studying group chatbots.  
It combines research infrastructure and deployable tools that make it easy to create, host, and evaluate conversational AI systems — from single agents to multi-bot setups.

---

## 🚀 Overview

Effervesce Hub provides:

- **Frontpage Website (WordPress)** – public entry point for the platform  
- **Mattermost Server** – Slack-like open-source team chat for experiments  
- **Bot Service Layer** – manages LLM-powered agents and routes conversations  
- **Docker Compose Setup** – single command to launch all services  
- **Local or CSC Hosting** – supports on-premise (CSC VM) or remote deployment

---

## 🧱 Tech Stack

| Component | Technology | Description |
|------------|-------------|-------------|
| **Frontend / Landing Page** | WordPress (PHP 8+, MySQL 8) | Public site describing the Hub and its features |
| **Team Chat Platform** | Mattermost (Docker container) | Open-source alternative to Slack, hosts the group conversations |
| **Backend / Bot Service** | Python 3.11 + FastAPI | REST API managing bot creation, message routing, and LLM calls |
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
