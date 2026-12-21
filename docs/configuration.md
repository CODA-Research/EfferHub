# Configuration

Copy `.env.example` to `.env` and fill in the placeholders. Every variable that the service reads is listed there.

## Data

`EFFERHUB_DATA_DIR` (default `./data`) holds the SQLite database, uploads, and retrieval indexes. Leave `DB_URL` and `RAG_DIR` empty to place those files under that folder.

## Dashboard

Start the service with `efferhub serve`. Host and port come from `EFFERHUB_HOST` and `EFFERHUB_PORT`. Sign in with `DASHBOARD_PASSWORD`. Write requests need the CSRF token from the login response.

Bot tokens are stored encrypted with `FERNET_KEY`. If a stored token cannot be decrypted, that bot is skipped and the others keep running. Enter a new token in the dashboard.

## Models

`OLLAMA_MODEL` is the default chat model when an agent does not set one. The example file uses `qwen3:1.7b`. The published studies used `qwen3:14b`.

The Docker install reads `OLLAMA_URL`. Leave it empty to start an Ollama container. Set it to an existing server, such as `http://host.docker.internal:11434`, to use that server instead. See `docs/install.md`.

Retrieval runs when an agent prompt contains `<ADDITIONAL_CONTEXT>`. Uploaded documents are chunked, embedded through Ollama, and stored as JSON under the data folder.

## Bots and agents

A bot has turn-taking settings: engage on mention, reply probability, decay limit, minimum gap, behaviour on a new message, reply in thread, context scope, and paused.

Agents run in `order_index` order. Earlier agents do not post. The last agent's text is the candidate reply. A chain can abstain with `NO_INTERVENTION` or `{"intervention_needed": false}`.

## Logs

The service writes JSON logs to stdout. `scripts/capture_logs.py` filters those lines by bot, agent, or level:

```bash
efferhub serve 2>&1 | python scripts/capture_logs.py --bot-id 1
```
