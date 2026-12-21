# Efferhub

[![CI](https://github.com/CODA-Research/EfferHub/actions/workflows/ci.yml/badge.svg)](https://github.com/CODA-Research/EfferHub/actions/workflows/ci.yml)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25507605.svg)](https://doi.org/10.5281/zenodo.25507605)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

Efferhub (Effervesce Hub) is a self-hosted research platform. People and bots talk in unmodified Mattermost Team Edition. A Python service decides when each bot speaks and calls local models through Ollama. Everything runs on one machine. Messages stay in Mattermost, and every agent output is stored beside the service.

It grew out of Effervesce: [Team Conversational AI: Introducing Effervesce](https://doi.org/10.18653/v1/2025.nlp4dh-1.43).

## How it works

Mattermost holds the conversation. Efferhub listens over the websocket, applies each bot's turn settings, runs that bot's agents in order, and posts only the last agent's text. Models stay on the machine, through Ollama.

Details and a diagram are in [docs/architecture.md](docs/architecture.md).

## Install

Docker, about 4 GB of RAM, and about 8 GB of free disk. The bundled models add about 2 GB more.

```bash
git clone https://github.com/CODA-Research/EfferHub.git
cd EfferHub
./scripts/install.sh
```

You get Mattermost at http://localhost:8065, the dashboard at http://127.0.0.1:8000/dashboard/login, a `demo` channel, and one example bot. Passwords are written to `.env` and are not printed. Requirements, an existing Ollama, GPU, backup, and the same steps without the script are in [docs/install.md](docs/install.md).

## An existing Mattermost

Python 3.11 or newer, Ollama, and Mattermost Team Edition:

```bash
git clone https://github.com/CODA-Research/EfferHub.git
cd EfferHub
pip install .
cp .env.example .env
efferhub serve
```

Set `MATTERMOST_URL`, `DASHBOARD_PASSWORD`, `SESSION_SECRET`, and `FERNET_KEY` in `.env`. Create the bot account in Mattermost first, then create it again in the dashboard with that token. The steps are in [docs/bots.md](docs/bots.md).

## Production

The Compose `https` profile puts Caddy on ports 80 and 443. Set `EFFERHUB_DOMAIN` and `MM_SITEURL` first. See [docs/install.md](docs/install.md).

A native layout (systemd, nginx, TLS, Mattermost privacy settings, and backups) is in [docs/deploy-server.md](docs/deploy-server.md).

## Configuration

Each bot has these settings:

| Setting | What it does |
|---------|----------------|
| Engage on mention | Reply only when the bot is mentioned. A direct message counts as addressed to the bot. |
| Reply probability | Chance of replying, from 0 to 100. |
| Decay limit | Thread replies after which that chance falls to zero. `0` keeps the full chance. The drop is linear. |
| Minimum gap | Seconds after a reply before the bot may speak again in that channel. Direct messages skip this wait. |
| Behaviour on a new message | `ignore` finishes the current reply, `cancel` drops it, `rewrite` answers the newer post. |
| Reply in thread | Post under the triggering message. Off means a new channel post. |
| Context scope | `thread` or `channel`: which posts the model sees. |
| Paused | Stay connected and do not reply. |

Agents run one after another in the same turn. The next one waits for the previous one to finish. Earlier agents are not posted. The last agent's text is the reply. `{"speak": false}` stops the chain. `NO_INTERVENTION` or `{"intervention_needed": false}` from the last agent also drops the reply.

Two chat commands work only when the bot is explicitly mentioned and has a single agent. Bots with more than one agent ignore them.

- `GET_SYSTEM_PROMPT` posts that agent's prompt.
- `SET_SYSTEM_PROMPT` followed by the new prompt replaces it.

Retrieval runs when an agent prompt contains `<ADDITIONAL_CONTEXT>`. The service replaces that tag with excerpts from the bot's uploaded files.

Bot accounts are created in Mattermost, then in the dashboard. See [docs/bots.md](docs/bots.md). The environment file is in [docs/configuration.md](docs/configuration.md). Example agents are in `examples/agents/`.

## Data and privacy

Messages, including bot posts, live in Mattermost's PostgreSQL database. Agent outputs live in the Efferhub SQLite database. How to export both is in [docs/data-export.md](docs/data-export.md).

## Ethics

Studies need ethics approval and informed consent from the people in the channels. Keep test personas and trial bots in private channels.

## Citing

Cite the software with [CITATION.cff](CITATION.cff) ([doi:10.5281/zenodo.25507606](https://doi.org/10.5281/zenodo.25507606)). Cite the system it grew out of as:

```bibtex
@inproceedings{skenderi-etal-2025-team,
  title = {Team Conversational {AI}: Introducing Effervesce},
  author = {Skenderi, Erjon and Laaksonen, Salla-Maaria and Huhtam{\"a}ki, Jukka},
  booktitle = {Proceedings of the 5th International Conference on Natural Language Processing for Digital Humanities},
  year = {2025},
  pages = {502--513},
  publisher = {Association for Computational Linguistics},
  doi = {10.18653/v1/2025.nlp4dh-1.43},
  url = {https://aclanthology.org/2025.nlp4dh-1.43/}
}
```

A Journal of Open Research Software paper is forthcoming.

## Acknowledgements

Development was supported by the Research Council of Finland project GET:ORG (decision numbers 362718, 362719, and 362720, https://www.getorg.fi). The authors acknowledge CSC – IT Center for Science, Finland, for computational resources.

## Licence

Apache-2.0. See [LICENSE](LICENSE), [NOTICE](NOTICE), and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Mattermost is a trademark of Mattermost, Inc. Efferhub is an independent research project and is not affiliated with or endorsed by Mattermost, Inc.

## Support

[GitHub Issues](https://github.com/CODA-Research/EfferHub/issues) and https://efferhub.com.
