"""Application configuration handling for the Mattermost multi-bot service."""

from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet
from pydantic import Field, AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Runtime configuration pulled from environment variables."""

    mattermost_url: AnyHttpUrl = Field(..., env="MATTERMOST_URL")
    mattermost_scheme: str = Field("https", env="MATTERMOST_SCHEME")
    mattermost_port: int = Field(443, env="MATTERMOST_PORT")

    db_url: str = Field("sqlite:///./bot.db", env="DB_URL")
    redis_url: str = Field("redis://redis:6379/0", env="REDIS_URL")

    dashboard_password: str = Field(..., env="DASHBOARD_PASSWORD")
    fernet_key: str = Field(..., env="FERNET_KEY")

    log_level: str = Field("INFO", env="LOG_LEVEL")

    rag_enabled: bool = Field(True, env="RAG_ENABLED")
    rag_dir: str = Field("./data/rag", env="RAG_DIR")

    session_secret: str = Field(..., env="SESSION_SECRET")

    metrics_namespace: str = Field("bot_service", env="METRICS_NAMESPACE")

    dashboard_base_path: str = Field("/dashboard", env="DASHBOARD_BASE_PATH")

    ollama_base_url: AnyHttpUrl = Field("http://localhost:11434", env="OLLAMA_BASE_URL")
    ollama_model: str = Field("llama3", env="OLLAMA_MODEL")
    ollama_request_timeout: float = Field(120.0, env="OLLAMA_REQUEST_TIMEOUT")

    class Config:
        case_sensitive = False

    @field_validator("mattermost_scheme")
    @classmethod
    def _validate_scheme(cls, value: str) -> str:
        scheme = value.lower()
        if scheme not in {"http", "https"}:
            raise ValueError("MATTERMOST_SCHEME must be http or https")
        return scheme

    @field_validator("dashboard_base_path")
    @classmethod
    def _normalize_base_path(cls, value: str) -> str:
        raw = value.strip()
        if raw in {"", "/"}:
            return ""
        if not raw.startswith("/"):
            raw = f"/{raw}"
        return raw.rstrip("/")

    @field_validator("fernet_key")
    @classmethod
    def _normalize_fernet_key(cls, value: str) -> str:
        key = value.strip()
        if not key:
            raise ValueError("FERNET_KEY must not be empty")

        # Attempt to use the key as-is first.
        try:
            Fernet(key.encode())
            return key
        except ValueError:
            pass

        # Apply URL-safe base64 padding if missing.
        padding_needed = (-len(key)) % 4
        if padding_needed:
            key_padded = key + "=" * padding_needed
            try:
                Fernet(key_padded.encode())
                return key_padded
            except ValueError:
                pass

        raise ValueError("FERNET_KEY must be a valid URL-safe base64-encoded 32-byte key")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""

    return Settings()


