# Bots

A bot account is created in Mattermost first. It is registered in the Efferhub dashboard second, using the token from that account. The dashboard cannot create the Mattermost user.

Mattermost posts the replies. Efferhub decides when to speak and what to say. After the dashboard entry exists, add at least one agent. A bot with no agents shows **No agents configured** and does not reply.

The Docker install creates one example, `@effervesce`, in the `demo` channel. Any other bot follows the two steps below.

## 1. Create the account in Mattermost

The Docker install already allows bot accounts. On your own Mattermost server, turn on **Enable Bot Account Creation** under **System Console → Integrations → Integration Management**.

1. In Mattermost, open **Integrations → Bot Accounts → Add Bot Account**.
2. Set the username. That becomes the `@` handle people mention.
3. Open the new bot and choose **Create New Token**. Copy the token. Mattermost shows it once.
4. Invite the bot into the team and into each channel where it should speak. A channel menu has **Add members**.
5. Copy a channel ID for the dashboard form. Open the channel name at the top and choose **View Info**. The ID is at the bottom of that panel.

The bot replies in every channel it belongs to, including a direct message. It does not need to be mentioned in a direct message. The channel ID is only the value the dashboard form asks for. Listening is not limited to that channel.

## 2. Create it in the dashboard

After `efferhub serve`, or after `./scripts/install.sh`, open http://127.0.0.1:8000/dashboard/login. The password is `DASHBOARD_PASSWORD` in `.env`.

On the home page, use **Create Bot**. This is a second record. It does not replace the Mattermost account.

| Field | What to enter |
|-------|----------------|
| Name | The same name as the Mattermost username, so `@name` matches. |
| Description | Optional. Shown only in the dashboard. |
| Default Channel ID | The ID from View Info. |
| Bot Token | The token Mattermost just issued. |
| Reply Probability | Chance of replying, 0–100. |
| Reply decay limit | Replies in a thread after which the chance reaches zero. `0` leaves the chance unchanged. |
| Min Gap Seconds | Wait after a reply in that channel. Direct messages skip this. |
| Reply As | **Thread** posts under the message. **New message** posts in the channel. |
| Context | **This thread** or **Channel**. |
| On new messages | **Do nothing**, **Cancel**, or **Rewrite with new context**. |
| Engage On Mention | **True** replies only when the bot is mentioned. |

**Create Bot** stores the token encrypted with `FERNET_KEY`. The list should then show **Listening**. If it stays on **Not Started**, use **Force Listen**. **Pause** keeps the connection and stops replies.

Open the bot's name to change these fields. Leave **Bot Token** blank to keep the current token. Paste a new one only when you have rotated it in Mattermost.

## Add agents

From the bot page, open **Manage Agents** and **Create Agent**. Agents run from the lowest order to the highest. Only the last agent's text is posted.

| Field | What to enter |
|-------|----------------|
| Name | A label for the logs. |
| Role | A label as well. The buttons are Rag, Weather Info, Decision, Context, Response, and Assistant. |
| Prompt | The system prompt for this step. |
| LLM Model | A model Ollama already has, or empty to use `OLLAMA_MODEL`. |
| Temperature, Top-p, Max Tokens | Sampling settings. Defaults are 0.8, 0.9, and 2048. |
| Disable thinking | Sends `think: false` for this agent. |
| Order Index | Leave empty to take the next number. |

`examples/agents/effervesce-1.0.json` is one agent. `examples/agents/turn-taking.json` is two. The turn-taking agent runs first and returns `{"speak": true or false}`. The reply-writing agent runs only after that, and only when `speak` is true. Its text is the message that gets posted. Copy each agent's fields into the form. Both files use `qwen3:1.7b`. Leave the model empty to follow `OLLAMA_MODEL` instead.

A chain can decline to post. If the last agent returns `NO_INTERVENTION` or `{"intervention_needed": false}`, Efferhub stores the text and does not post it.

## Files for retrieval

**Manage RAG Files** accepts `.txt` and `.pdf`. Upload them, then put `<ADDITIONAL_CONTEXT>` in the agent prompt that should see the excerpts. Without that tag, the files are stored and not inserted.

## Try a message

On the bot page, **Simulate Message** posts as that bot in a channel it can see. For a normal test, write in Mattermost and mention the bot.

Two commands work only when the message mentions the bot and the bot has a single agent:

- `@name GET_SYSTEM_PROMPT`
- `@name SET_SYSTEM_PROMPT` followed by the new prompt

A bot with several agents ignores both.
