"""Database utilities using SQLModel."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine

from .config import get_settings


logger = logging.getLogger(__name__)


def _build_engine_url() -> str:
    settings = get_settings()
    return _normalize_db_url(settings.db_url)


def _normalize_db_url(url: str) -> str:
    """Ensure sqlite URLs resolve relative paths against the project root."""

    if not url.startswith("sqlite"):
        return url

    if url in {"sqlite:///:memory:", "sqlite://"}:
        return url

    prefix = "sqlite:///"
    if not url.startswith(prefix):
        return url

    path_part = url[len(prefix) :]
    if not path_part:
        return url

    if path_part.startswith("/"):
        Path(path_part).parent.mkdir(parents=True, exist_ok=True)
        return url

    resolved = (Path.cwd() / path_part).resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{resolved}"


def create_db_engine():
    db_url = _build_engine_url()
    connect_args = {}
    if db_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    return create_engine(db_url, echo=False, connect_args=connect_args)


engine = create_db_engine()


def init_db() -> None:
    """Create database tables."""

    SQLModel.metadata.create_all(engine)
    _migrate_add_agent_model_column()
    _migrate_add_agent_top_p_column()
    _migrate_add_agent_disable_thinking_column()
    _migrate_add_bot_cancel_on_new_message_column()
    _migrate_add_bot_paused_column()
    _migrate_add_bot_reply_in_thread_column()
    _migrate_add_bot_on_new_message_column()
    _migrate_add_bot_context_scope_column()
    _migrate_add_bot_reply_decay_limit_column()
    _migrate_add_rag_file_agent_columns()


@contextmanager
def session_scope() -> Iterator[Session]:
    session = Session(engine)
    try:
        yield session
        session.commit()
    except Exception:  # pragma: no cover - rethrow after rollback
        session.rollback()
        raise
    finally:
        session.close()


def get_session() -> Iterator[Session]:
    with session_scope() as session:
        yield session


def _migrate_add_agent_model_column() -> None:
    """Add the 'model' column to the agent table if it doesn't exist."""
    db_url = _build_engine_url()
    if not db_url.startswith("sqlite"):
        # For non-SQLite databases, this migration would need to be handled differently
        logger.warning("Migration for 'model' column only supports SQLite. Please add the column manually for other databases.")
        return
    
    try:
        with engine.connect() as conn:
            # Check if table exists
            result = conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='agent'"
            ))
            if not result.fetchone():
                logger.debug("Agent table doesn't exist yet, will be created with model column")
                return
            
            # Check if column exists by querying table info
            result = conn.execute(text("PRAGMA table_info(agent)"))
            columns = [row[1] for row in result.fetchall()]
            if "model" in columns:
                logger.debug("Column 'model' already exists in agent table")
                return
            
            # Add the column
            conn.execute(text("ALTER TABLE agent ADD COLUMN model VARCHAR(128)"))
            conn.commit()
            logger.info("Added 'model' column to agent table")
    except Exception as e:
        logger.warning("Failed to add 'model' column to agent table: %s", e)


def _migrate_add_agent_top_p_column() -> None:
    """Add the 'top_p' column to the agent table if it doesn't exist."""
    db_url = _build_engine_url()
    if not db_url.startswith("sqlite"):
        logger.warning("Migration for 'top_p' column only supports SQLite. Please add the column manually for other databases.")
        return

    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='agent'"))
            if not result.fetchone():
                return
            result = conn.execute(text("PRAGMA table_info(agent)"))
            columns = [row[1] for row in result.fetchall()]
            if "top_p" in columns:
                return
            conn.execute(text("ALTER TABLE agent ADD COLUMN top_p FLOAT DEFAULT 0.9"))
            conn.commit()
            logger.info("Added 'top_p' column to agent table")
    except Exception as e:
        logger.warning("Failed to add 'top_p' column to agent table: %s", e)


def _migrate_add_agent_disable_thinking_column() -> None:
    """Add the 'disable_thinking' column to the agent table if it doesn't exist."""
    db_url = _build_engine_url()
    if not db_url.startswith("sqlite"):
        logger.warning(
            "Migration for 'disable_thinking' column only supports SQLite. "
            "Please add the column manually for other databases."
        )
        return

    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='agent'"))
            if not result.fetchone():
                return
            result = conn.execute(text("PRAGMA table_info(agent)"))
            columns = [row[1] for row in result.fetchall()]
            if "disable_thinking" in columns:
                return
            conn.execute(text("ALTER TABLE agent ADD COLUMN disable_thinking BOOLEAN DEFAULT 0"))
            conn.commit()
            logger.info("Added 'disable_thinking' column to agent table")
    except Exception as e:
        logger.warning("Failed to add 'disable_thinking' column to agent table: %s", e)


def _migrate_add_bot_cancel_on_new_message_column() -> None:
    """Add the 'cancel_on_new_message' column to the bot table if it doesn't exist."""
    db_url = _build_engine_url()
    if not db_url.startswith("sqlite"):
        logger.warning("Migration for 'cancel_on_new_message' column only supports SQLite. Please add the column manually for other databases.")
        return
    
    try:
        with engine.connect() as conn:
            # Check if table exists
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='bot'"))
            if not result.fetchone():
                logger.debug("Bot table doesn't exist yet, will be created with cancel_on_new_message column")
                return
            
            # Check if column exists by querying table info
            result = conn.execute(text("PRAGMA table_info(bot)"))
            columns = [row[1] for row in result.fetchall()]
            if "cancel_on_new_message" in columns:
                logger.debug("Column 'cancel_on_new_message' already exists in bot table")
                return
            
            # Add the column
            conn.execute(text("ALTER TABLE bot ADD COLUMN cancel_on_new_message BOOLEAN DEFAULT 0"))
            conn.commit()
            logger.info("Added 'cancel_on_new_message' column to bot table")
    except Exception as e:
        logger.warning("Failed to add 'cancel_on_new_message' column to bot table: %s", e)


def _migrate_add_bot_reply_in_thread_column() -> None:
    """Add the 'reply_in_thread' column to the bot table if it doesn't exist."""
    db_url = _build_engine_url()
    if not db_url.startswith("sqlite"):
        logger.warning("Migration for 'reply_in_thread' column only supports SQLite. Please add the column manually for other databases.")
        return

    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='bot'"))
            if not result.fetchone():
                return

            result = conn.execute(text("PRAGMA table_info(bot)"))
            columns = [row[1] for row in result.fetchall()]
            if "reply_in_thread" in columns:
                return

            conn.execute(text("ALTER TABLE bot ADD COLUMN reply_in_thread BOOLEAN DEFAULT 1"))
            conn.commit()
            logger.info("Added 'reply_in_thread' column to bot table")
    except Exception as e:
        logger.warning("Failed to add 'reply_in_thread' column to bot table: %s", e)


def _migrate_add_bot_on_new_message_column() -> None:
    """Add the 'on_new_message' column and copy the old cancel checkbox into it."""
    db_url = _build_engine_url()
    if not db_url.startswith("sqlite"):
        logger.warning("Migration for 'on_new_message' column only supports SQLite. Please add the column manually for other databases.")
        return

    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='bot'"))
            if not result.fetchone():
                return

            result = conn.execute(text("PRAGMA table_info(bot)"))
            columns = [row[1] for row in result.fetchall()]
            if "on_new_message" in columns:
                return

            conn.execute(text("ALTER TABLE bot ADD COLUMN on_new_message VARCHAR(16) DEFAULT 'ignore'"))
            conn.execute(
                text(
                    "UPDATE bot SET on_new_message = 'cancel' "
                    "WHERE cancel_on_new_message IN (1, '1', 'true')"
                )
            )
            conn.commit()
            logger.info("Added 'on_new_message' column to bot table")
    except Exception as e:
        logger.warning("Failed to add 'on_new_message' column to bot table: %s", e)


def _migrate_add_bot_context_scope_column() -> None:
    """Add the 'context_scope' column. Existing bots stay limited to the current thread."""
    db_url = _build_engine_url()
    if not db_url.startswith("sqlite"):
        logger.warning("Migration for 'context_scope' column only supports SQLite. Please add the column manually for other databases.")
        return

    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='bot'"))
            if not result.fetchone():
                return

            result = conn.execute(text("PRAGMA table_info(bot)"))
            columns = [row[1] for row in result.fetchall()]
            if "context_scope" in columns:
                return

            conn.execute(text("ALTER TABLE bot ADD COLUMN context_scope VARCHAR(16) DEFAULT 'thread'"))
            conn.commit()
            logger.info("Added 'context_scope' column to bot table")
    except Exception as e:
        logger.warning("Failed to add 'context_scope' column to bot table: %s", e)


def _migrate_add_bot_reply_decay_limit_column() -> None:
    """Add the reply decay limit. Zero keeps the reply chance constant."""
    db_url = _build_engine_url()
    if not db_url.startswith("sqlite"):
        logger.warning("Migration for 'reply_decay_limit' column only supports SQLite. Please add the column manually for other databases.")
        return

    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='bot'"))
            if not result.fetchone():
                return

            result = conn.execute(text("PRAGMA table_info(bot)"))
            columns = [row[1] for row in result.fetchall()]
            if "reply_decay_limit" in columns:
                return

            conn.execute(text("ALTER TABLE bot ADD COLUMN reply_decay_limit INTEGER DEFAULT 0"))
            conn.commit()
            logger.info("Added 'reply_decay_limit' column to bot table")
    except Exception as e:
        logger.warning("Failed to add 'reply_decay_limit' column to bot table: %s", e)


def _migrate_add_bot_paused_column() -> None:
    """Add the 'paused' column to the bot table if it doesn't exist."""
    db_url = _build_engine_url()
    if not db_url.startswith("sqlite"):
        logger.warning("Migration for 'paused' column only supports SQLite. Please add the column manually for other databases.")
        return
    
    try:
        with engine.connect() as conn:
            # Check if table exists
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='bot'"))
            if not result.fetchone():
                logger.debug("Bot table doesn't exist yet, will be created with paused column")
                return
            
            # Check if column exists by querying table info
            result = conn.execute(text("PRAGMA table_info(bot)"))
            columns = [row[1] for row in result.fetchall()]
            if "paused" in columns:
                logger.debug("Column 'paused' already exists in bot table")
                return
            
            # Add the column
            conn.execute(text("ALTER TABLE bot ADD COLUMN paused BOOLEAN DEFAULT 0"))
            conn.commit()
            logger.info("Added 'paused' column to bot table")
    except Exception as e:
        logger.warning("Failed to add 'paused' column to bot table: %s", e)


def _migrate_add_rag_file_agent_columns() -> None:
    """Add per-agent/version/json metadata columns to rag_file if missing."""
    db_url = _build_engine_url()
    if not db_url.startswith("sqlite"):
        logger.warning(
            "Migration for RAG columns only supports SQLite. Please add columns manually for other databases."
        )
        return

    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='ragfile'"))
            if not result.fetchone():
                logger.debug("RagFile table doesn't exist yet, will be created with latest columns")
                return

            result = conn.execute(text("PRAGMA table_info(ragfile)"))
            columns = [row[1] for row in result.fetchall()]

            if "agent_id" not in columns:
                conn.execute(text("ALTER TABLE ragfile ADD COLUMN agent_id INTEGER"))
            if "json_path" not in columns:
                conn.execute(text("ALTER TABLE ragfile ADD COLUMN json_path VARCHAR(512) DEFAULT '' NOT NULL"))
            if "version" not in columns:
                conn.execute(text("ALTER TABLE ragfile ADD COLUMN version INTEGER DEFAULT 1 NOT NULL"))
            if "embedding_model" not in columns:
                conn.execute(
                    text("ALTER TABLE ragfile ADD COLUMN embedding_model VARCHAR(128) DEFAULT '' NOT NULL")
                )
            conn.commit()
    except Exception as e:
        logger.warning("Failed to add per-agent RAG columns to ragfile table: %s", e)


