# Example agents

These files hold the neutral agents used with Efferhub. They contain prompts and settings only. They do not contain tokens, channel IDs, or conversation data.

- `effervesce-1.0.json` — Effervesce 1.0, a single conversational agent.
- `turn-taking.json` — two agents. The first decides whether to speak. The second writes the reply, or `NO_INTERVENTION` when the decision is no. Mention is off, so the first agent is the gate.
- `generic-chain.md` — shorter sample prompts for a decision, retrieval, and writing chain.

The JSON examples use `qwen3:1.7b`, the model the installer pulls.

To use an example, create a bot in the dashboard, then add each agent with the fields from the JSON file. The screens are described in [docs/bots.md](../../docs/bots.md).
