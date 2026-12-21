# Efferhub

Efferhub (Effervesce Hub) is a self-hosted platform for research on group conversational bots. People and bots talk in Mattermost. A Python service decides when each bot speaks and calls local models through Ollama.

## Install with Docker

```bash
git clone https://github.com/CODA-Research/EfferHub.git
cd EfferHub
./scripts/install.sh
```

Mattermost is at http://localhost:8065 and the dashboard at http://127.0.0.1:8000/dashboard/login. Passwords are written to `.env` and are not printed. To use an Ollama that is already installed, set `OLLAMA_URL` in `.env` before starting. Details, profiles, backup, and the commands without the script are in `docs/install.md`.

## Run from this repository

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# Edit .env: set DASHBOARD_PASSWORD, SESSION_SECRET, FERNET_KEY and MATTERMOST_URL.
efferhub serve
```

Open `http://127.0.0.1:8000/dashboard/login`.

Configuration is described in `docs/configuration.md`. Neutral example agents are in `examples/agents/`.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

The tests mock Ollama and Mattermost and do not need network access.
