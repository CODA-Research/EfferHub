# Data export

Two stores hold a study.

| What | Where |
|------|--------|
| Channel messages, threads, and the posts the bots sent | Mattermost PostgreSQL |
| Every agent output, including agents that did not post and chains that abstained | Efferhub SQLite, table `agentoutputlog` |
| Bot settings, agent prompts, and uploaded files | The same SQLite database and `EFFERHUB_DATA_DIR` |

The default SQLite file is `data/efferhub.db` under `EFFERHUB_DATA_DIR`.

## Agent outputs

`scripts/export_agent_outputs.py` writes one JSON object per line from `agentoutputlog`. Bot tokens are not in that table.

```bash
python scripts/export_agent_outputs.py --output agent-outputs.jsonl
```

The default database is `$EFFERHUB_DATA_DIR/efferhub.db`, or `./data/efferhub.db` when that variable is unset. Pass `--db` to use another file.

Each line has `id`, `bot_id`, `agent_id`, `agent_name`, `agent_role`, `output_text`, `channel_id`, `thread_root_id`, `trigger_post_id`, and `created_at`.

## Messages

Export chat messages from Mattermost. `mmctl export` and a PostgreSQL dump both work. Efferhub does not copy those posts into its own database.

A Mattermost export and an agent-output file join on the post id. `trigger_post_id` is the message the bot was answering. A posted reply is a normal Mattermost post by the bot user.

Keep `.env` with your other secrets. The export script does not read it.
