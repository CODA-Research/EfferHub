"""Database utilities using SQLModel."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlmodel import Session, SQLModel, create_engine

from .config import get_settings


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
        return url

    base_dir = Path(__file__).resolve().parent.parent
    resolved = (base_dir / path_part).resolve()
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


