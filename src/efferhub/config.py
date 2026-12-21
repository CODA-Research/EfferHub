"""Application configuration handling for the Efferhub service."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv
from pydantic import AliasChoices, AnyHttpUrl, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()


class Settings(BaseSettings):
    """Runtime configuration pulled from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    mattermost_url: AnyHttpUrl = Field(..., validation_alias=AliasChoices("MATTERMOST_URL"))
    mattermost_scheme: str = Field("https", validation_alias=AliasChoices("MATTERMOST_SCHEME"))
    mattermost_port: int = Field(443, validation_alias=AliasChoices("MATTERMOST_PORT"))

    data_dir: str = Field("./data", validation_alias=AliasChoices("EFFERHUB_DATA_DIR", "DATA_DIR"))
    db_url: str = Field("", validation_alias=AliasChoices("DB_URL"))
    dashboard_password: str = Field(..., validation_alias=AliasChoices("DASHBOARD_PASSWORD"))
    fernet_key: str = Field(..., validation_alias=AliasChoices("FERNET_KEY"))

    log_level: str = Field("INFO", validation_alias=AliasChoices("LOG_LEVEL"))

    rag_enabled: bool = Field(True, validation_alias=AliasChoices("RAG_ENABLED"))
    rag_dir: str = Field("", validation_alias=AliasChoices("RAG_DIR"))
    rag_top_k: int = Field(6, validation_alias=AliasChoices("RAG_TOP_K"))
    # Cosine floor measured on the local mxbai-embed-large index.
    # Related passages score about 0.55 and up; unrelated ones stay under 0.40.
    rag_min_score: float = Field(0.45, validation_alias=AliasChoices("RAG_MIN_SCORE"))
    rag_chunk_size: int = Field(500, validation_alias=AliasChoices("RAG_CHUNK_SIZE"))
    rag_chunk_overlap: int = Field(50, validation_alias=AliasChoices("RAG_CHUNK_OVERLAP"))
    rag_context_history_messages: int = Field(
        8, validation_alias=AliasChoices("RAG_CONTEXT_HISTORY_MESSAGES")
    )
    rag_embedding_model: str = Field(
        "embeddinggemma", validation_alias=AliasChoices("RAG_EMBEDDING_MODEL")
    )
    rag_embedding_max_chars: int = Field(
        4000, validation_alias=AliasChoices("RAG_EMBEDDING_MAX_CHARS")
    )
    # Query text sent to the embedder. mxbai-embed-large reads about 512 tokens.
    rag_query_max_chars: int = Field(1500, validation_alias=AliasChoices("RAG_QUERY_MAX_CHARS"))

    session_secret: str = Field(..., validation_alias=AliasChoices("SESSION_SECRET"))

    metrics_namespace: str = Field("efferhub", validation_alias=AliasChoices("METRICS_NAMESPACE"))

    dashboard_base_path: str = Field("/dashboard", validation_alias=AliasChoices("DASHBOARD_BASE_PATH"))

    ollama_base_url: AnyHttpUrl = Field(
        "http://localhost:11434", validation_alias=AliasChoices("OLLAMA_BASE_URL")
    )
    ollama_model: str = Field("qwen3:1.7b", validation_alias=AliasChoices("OLLAMA_MODEL"))
    ollama_request_timeout: float = Field(
        120.0, validation_alias=AliasChoices("OLLAMA_REQUEST_TIMEOUT")
    )
    # Shared generation window. Must stay within the smallest chat model's native context.
    ollama_num_ctx: int = Field(32768, validation_alias=AliasChoices("OLLAMA_NUM_CTX"))

    @model_validator(mode="after")
    def _default_data_paths(self) -> "Settings":
        data = Path(self.data_dir)
        if not self.db_url:
            self.db_url = f"sqlite:///{(data / 'efferhub.db').as_posix()}"
        if not self.rag_dir:
            self.rag_dir = str(data / "rag")
        return self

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

        try:
            Fernet(key.encode())
            return key
        except ValueError:
            pass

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
