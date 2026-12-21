"""Settings read .env and the documented environment names."""

from __future__ import annotations

from cryptography.fernet import Fernet

from efferhub.config import Settings


def _set_required(monkeypatch, **overrides: str) -> None:
    values = {
        "MATTERMOST_URL": "http://localhost:8065",
        "DASHBOARD_PASSWORD": "secret",
        "FERNET_KEY": Fernet.generate_key().decode(),
        "SESSION_SECRET": "session-secret",
    }
    values.update(overrides)
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def test_settings_read_efferhub_data_dir(tmp_path, monkeypatch) -> None:
    data = tmp_path / "store"
    monkeypatch.delenv("DATA_DIR", raising=False)
    monkeypatch.delenv("DB_URL", raising=False)
    monkeypatch.delenv("RAG_DIR", raising=False)
    _set_required(monkeypatch, EFFERHUB_DATA_DIR=str(data))
    settings = Settings(_env_file=None)
    assert settings.data_dir == str(data)
    assert str(data / "efferhub.db") in settings.db_url


def test_settings_load_env_file_and_ignore_unknown_keys(tmp_path, monkeypatch) -> None:
    for key in (
        "MATTERMOST_URL",
        "DASHBOARD_PASSWORD",
        "FERNET_KEY",
        "SESSION_SECRET",
        "EFFERHUB_DATA_DIR",
        "DATA_DIR",
        "DB_URL",
        "RAG_DIR",
    ):
        monkeypatch.delenv(key, raising=False)
    env_path = tmp_path / ".env"
    data = tmp_path / "from-file"
    env_path.write_text(
        "\n".join(
            [
                "MATTERMOST_URL=http://localhost:8065",
                "DASHBOARD_PASSWORD=from-file",
                f"FERNET_KEY={Fernet.generate_key().decode()}",
                "SESSION_SECRET=from-file",
                f"EFFERHUB_DATA_DIR={data}",
                "OLLAMA_URL=",
                "COMPOSE_PROFILES=ollama",
                "POSTGRES_PASSWORD=unused",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=env_path)
    assert settings.dashboard_password == "from-file"
    assert settings.data_dir == str(data)
    assert str(data / "efferhub.db") in settings.db_url
