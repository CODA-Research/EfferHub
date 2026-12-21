# Install

The Docker install starts Mattermost, PostgreSQL, Efferhub, and, unless you already have one, Ollama. The first run creates an admin account, a team, a `demo` channel, and one example bot.

## Requirements

- Docker Engine or Docker Desktop, with Compose v2
- About 4 GB of RAM for the services, and more if a model is running
- About 8 GB of free disk for the images. The bundled Ollama image is about 3.3 GB, and the quickstart models (`qwen3:1.7b` and `mxbai-embed-large`) add about 2 GB

Linux, macOS, and Windows through WSL2 use the same script.

## Quick start

```bash
git clone https://github.com/CODA-Research/EfferHub.git
cd EfferHub
./scripts/install.sh
```

The script creates `.env` when it is missing, generates the passwords there, and does not print them. When setup finishes it prints two addresses:

- Mattermost: http://localhost:8065
- Dashboard: http://127.0.0.1:8000/dashboard/login

Read `MM_ADMIN_PASSWORD` and `DASHBOARD_PASSWORD` from `.env`. The Mattermost username is `admin`. The example bot is `@effervesce` in the `demo` channel of the `research` team. Adding another bot is described in [bots.md](bots.md).

Running the script again skips accounts, the team, the channel, the bot, and the agent that already exist.

## The same steps without the script

```bash
cp .env.example .env
chmod 600 .env
# Fill POSTGRES_PASSWORD, MM_ADMIN_PASSWORD, DASHBOARD_PASSWORD, SESSION_SECRET, and FERNET_KEY.
docker compose --profile ollama up -d --build --wait postgres mattermost ollama efferhub
docker compose --profile ollama up --no-deps --abort-on-container-exit --exit-code-from setup setup
```

A Fernet key is 32 random bytes, URL-safe base64 encoded:

```bash
python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'
```

## Use an Ollama that is already running

Set this in `.env` before the first start, or before a later `docker compose up`:

```bash
OLLAMA_URL=http://host.docker.internal:11434
```

Leave `COMPOSE_PROFILES` without `ollama`. The installer then does not start an Ollama container and does not download a second copy of the models. Setup still asks that Ollama to pull `qwen3:1.7b` and `mxbai-embed-large` if they are missing.

On Linux, Ollama must accept connections from the Docker bridge. A process bound only to `127.0.0.1` is not visible at `host.docker.internal`. Start it with `OLLAMA_HOST=0.0.0.0:11434`, or keep the bundled container by leaving `OLLAMA_URL` empty.

Docker Desktop on macOS and Windows can reach a host process that listens on `127.0.0.1`.

## Profiles

Set `COMPOSE_PROFILES` in `.env`.

- `gpu` starts Ollama with `--gpus all`. The NVIDIA Container Toolkit must be installed. Do not set this together with an external `OLLAMA_URL`.
- `https` starts Caddy (`caddy:2.11.9`) on ports 80 and 443. Set `EFFERHUB_DOMAIN` to the public name, and set `MM_SITEURL` to `https://that-name`. Caddy obtains a certificate from Let's Encrypt. Also set `MATTERMOST_PUBLISH=127.0.0.1:8065` so Mattermost's own port is not reachable from other machines. The dashboard stays on `127.0.0.1:8000`.

## Add a model

The bundled Ollama is only on the Compose network. Pull from inside that container. The files stay in the `ollama-data` volume.

```bash
docker compose exec ollama ollama pull qwen3:14b
docker compose restart efferhub
```

With the `gpu` profile the service name is `ollama-gpu` instead of `ollama`.

The agent form loads the model list when Efferhub starts, so the restart is what makes the new name appear. Pick it on the agent, or set `OLLAMA_MODEL` in `.env` and leave the agent's model empty. The first install pulls only `OLLAMA_MODEL` (`qwen3:1.7b`) and `RAG_EMBEDDING_MODEL` (`mxbai-embed-large`).

## What the example bot uses

`examples/agents/effervesce-1.0.json` uses `qwen3:1.7b`. The installer registers that prompt and sets the demo agent's model from `OLLAMA_MODEL`, which is the same value unless you change `.env`.

## Backup and restore

Stop the stack, then copy the named volumes. They hold the Mattermost database, Mattermost files, the Efferhub SQLite database, Ollama models when the bundled container is used, and the generated bot token (`setup-state`).

```bash
docker compose stop
docker run --rm -v efferhub_postgres-data:/from -v "$PWD/backup:/to" alpine \
  tar -C /from -czf /to/postgres-data.tgz .
```

Repeat for `efferhub_mattermost-data`, `efferhub_mattermost-config`, `efferhub_efferhub-data`, `efferhub_ollama-data`, and `efferhub_setup-state`. Also keep `.env`. The volume prefix is the Compose project name, which is the directory name.

Restore by extracting each archive into a new volume, then start the stack again. Do not publish the backup: it contains passwords and the bot token.

## Upgrade

Take a backup first. Read the Mattermost upgrade notes before moving the Mattermost tag across a major version.

The installer writes the Ollama and https profiles it used into `COMPOSE_PROFILES` in `.env`. Running it again uses that file and starts the same services, including the bundled Ollama:

```bash
./scripts/install.sh
```

To upgrade the images by hand after changing the pinned tags in `compose.yaml`:

```bash
docker compose pull
docker compose up -d --build
```

`docker compose` reads `COMPOSE_PROFILES` from `.env`. If that variable is empty, the bundled Ollama container is not started.

## Uninstall

```bash
docker compose --profile ollama --profile gpu --profile https down
```

Add `-v` to delete the volumes as well. That removes the chat history, the dashboard database, and the models stored in the bundled Ollama volume.
