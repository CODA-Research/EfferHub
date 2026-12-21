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

| Setting | Column | Default | Effect |
|---------|--------|---------|--------|
| Engage on mention | `engage_on_mention` | on | Reply only when the bot is mentioned. A direct message counts as addressed to the bot. |
| Reply probability | `reply_probability` | 100 | Percent chance of replying when the bot is eligible. |
| Decay limit | `reply_decay_limit` | 0 | Number of replies already in the thread at which the chance reaches zero. `0` disables decay. The chance falls in a straight line. |
| Minimum gap | `min_gap_seconds` | 30 | Seconds to wait after this bot's last reply in the channel. Direct messages skip the wait. The clock is in memory and resets when the process restarts. |
| Behaviour on a new message | `on_new_message` | `ignore` | `ignore` posts the reply already generated. `cancel` drops it. `rewrite` answers the newer post instead. |
| Reply in thread | `reply_in_thread` | on | On posts under the triggering message. Off posts a new channel message. |
| Context scope | `context_scope` | `thread` | `thread` sends the thread. `channel` sends recent channel posts. |
| Paused | `paused` | off | The bot stays connected and does not reply. |

Agents run one after another in `order_index` order. The next agent starts only after the previous one has finished, and receives that text as additional context. Earlier agents do not post. The last agent's text is the candidate reply. Nothing is posted when an agent returns `{"speak": false}`, or when the last agent returns `NO_INTERVENTION` or `{"intervention_needed": false}`. The abstaining text is stored.

### Chat commands

These run only when the message explicitly mentions the bot and the bot has one agent. A bot with several agents ignores them. A direct message does not count as the mention for this purpose.

- `GET_SYSTEM_PROMPT` posts the agent's prompt.
- `SET_SYSTEM_PROMPT` followed by the new text replaces that prompt. The bot replies `System prompt updated.`

Write them in the same message as the mention, for example `@effervesce GET_SYSTEM_PROMPT`.

## Logs

The service writes JSON logs to stdout. `scripts/capture_logs.py` filters those lines by bot, agent, or level:

```bash
efferhub serve 2>&1 | python scripts/capture_logs.py --bot-id 1
```
