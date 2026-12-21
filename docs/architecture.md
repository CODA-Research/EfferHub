# How it works

Efferhub is one Python process. It serves the dashboard and listens to Mattermost. Replies are generated in that process. There is no job queue.

```text
people and bots
      |
      v
Mattermost Team Edition  ---- messages stay in PostgreSQL
      |
      | websocket
      v
Efferhub
      |-- decides whether a bot speaks
      |-- runs that bot's agents, in order
      |-- calls Ollama on this machine
      |-- posts the last agent's text, or nothing
      |
      +-- SQLite: bots, agents, uploaded files, every agent output
```

Mattermost is unmodified Team Edition. Efferhub talks to it with a bot token and the Mattermost API. The dashboard is a separate path on the same process (`/dashboard`).

## When a bot speaks

Each bot has its own turn settings. A paused bot does not reply. Otherwise the service checks, in order: whether the bot was mentioned (direct messages count as addressed to the bot), the reply probability, the decay limit inside a thread, and the minimum gap since the bot's previous reply in that channel. Those timers are kept in memory and start again when the process restarts.

## What a reply is

Agents belong to a bot and run in `order_index` order. Each agent can see the earlier agents' text. Only the last agent's text is posted to the channel. Earlier agents are not posted.

A chain can decline. The reply is dropped when the last agent returns `NO_INTERVENTION` or JSON `{"intervention_needed": false}`. That text is still stored with the other agent outputs. It is not posted.

If another person writes while a reply is being generated, the bot follows its "behaviour on a new message" setting: finish the current reply (`ignore`), drop it (`cancel`), or answer the newer post instead (`rewrite`).

## Models and retrieval

Chat and embeddings go to Ollama over HTTP. An agent uses its own model when one is set, and `OLLAMA_MODEL` otherwise.

Retrieval runs only when that agent's prompt contains `<ADDITIONAL_CONTEXT>`. Matching chunks replace the tag. Uploaded files are converted to text, split, embedded, and stored as JSON under the data directory.

## Where data lives

Chat messages, including bot posts, are Mattermost posts in PostgreSQL. Agent outputs, including agents that did not post, are rows in the Efferhub SQLite database. See `docs/data-export.md`.
