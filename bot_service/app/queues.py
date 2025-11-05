"""RQ queue helpers."""

from __future__ import annotations

from functools import lru_cache

from redis import Redis
from rq import Queue

from .config import get_settings


@lru_cache(maxsize=1)
def get_redis() -> Redis:
    settings = get_settings()
    return Redis.from_url(settings.redis_url)


def get_queue(name: str = "default") -> Queue:
    return Queue(name, connection=get_redis())


