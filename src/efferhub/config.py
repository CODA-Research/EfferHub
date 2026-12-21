"""Application configuration handling for the Efferhub service."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet
from pydantic import Field, AnyHttpUrl, field_validator, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Runtime configuration pulled from environment variables."""

    mattermost_url: AnyHttpUrl = Field(..., env="MATTERMOST_URL")
    mattermost_scheme: str = Field("https", env="MATTERMOST_SCHEME")
    mattermost_port: int = Field(443, env="MATTERMOST_PORT")

    data_dir: str = Field("./data", env="EFFERHUB_DATA_DIR")
    db_url: str = Field("", env="DB_URL")
    dashboard_password: str = Field(..., env="DASHBOARD_PASSWORD")
    fernet_key: str = Field(..., env="FERNET_KEY")

    log_level: str = Field("INFO", env="LOG_LEVEL")

    rag_enabled: bool = Field(True, env="RAG_ENABLED")
    rag_dir: str = Field("", env="RAG_DIR")
    rag_top_k: int = Field(6, env="RAG_TOP_K")
    # Cosine floor measured on the local mxbai-embed-large index.
    # Related passages score about 0.55 and up; unrelated ones stay under 0.40.
    rag_min_score: float = Field(0.45, env="RAG_MIN_SCORE")
    rag_chunk_size: int = Field(500, env="RAG_CHUNK_SIZE")
    rag_chunk_overlap: int = Field(50, env="RAG_CHUNK_OVERLAP")
    rag_context_history_messages: int = Field(8, env="RAG_CONTEXT_HISTORY_MESSAGES")
    rag_embedding_model: str = Field("embeddinggemma", env="RAG_EMBEDDING_MODEL")
    rag_embedding_max_chars: int = Field(4000, env="RAG_EMBEDDING_MAX_CHARS")
    # Query text sent to the embedder. mxbai-embed-large reads about 512 tokens.
    rag_query_max_chars: int = Field(1500, env="RAG_QUERY_MAX_CHARS")

    session_secret: str = Field(..., env="SESSION_SECRET")

    metrics_namespace: str = Field("efferhub", env="METRICS_NAMESPACE")

    dashboard_base_path: str = Field("/dashboard", env="DASHBOARD_BASE_PATH")

    ollama_base_url: AnyHttpUrl = Field("http://localhost:11434", env="OLLAMA_BASE_URL")
    ollama_model: str = Field("qwen3:1.7b", env="OLLAMA_MODEL")
    ollama_request_timeout: float = Field(120.0, env="OLLAMA_REQUEST_TIMEOUT")
    # Shared generation window. Must stay within the smallest chat model's native context.
    ollama_num_ctx: int = Field(32768, env="OLLAMA_NUM_CTX")

    class Config:
        case_sensitive = False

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
