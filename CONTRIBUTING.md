# Contributing

Questions and bug reports go to [GitHub Issues](https://github.com/CODA-Research/EfferHub/issues). There is no separate support address.

## Development setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

Fill `MATTERMOST_URL`, `DASHBOARD_PASSWORD`, `SESSION_SECRET`, and `FERNET_KEY` in `.env`. The service reads that file. Do not commit it.

Python 3.11 or newer is required.

## Tests

```bash
pytest
```

The tests mock Mattermost and Ollama. They do not need network access. CI runs this on Python 3.11 and 3.12.

`black` and `ruff` are included in the dev extra. CI does not run them.
