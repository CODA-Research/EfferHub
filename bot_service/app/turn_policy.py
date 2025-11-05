"""Turn-taking and agent selection policy utilities."""

from __future__ import annotations

import random
import time
from typing import Iterable, List

import redis


class TurnPolicy:
    """Encapsulates logic for deciding if a bot should reply to a message."""

    def __init__(self, redis_conn: redis.Redis) -> None:
        self.redis = redis_conn

    @staticmethod
    def mention_ok(engage_on_mention: bool, mentioned: bool) -> bool:
        if not engage_on_mention:
            return True
        return mentioned

    @staticmethod
    def probability_ok(probability: int) -> bool:
        if probability >= 100:
            return True
        if probability <= 0:
            return False
        return random.random() < (probability / 100.0)

    def min_gap_ok(self, bot_id: int, channel_id: str, min_gap_seconds: int) -> bool:
        if min_gap_seconds <= 0:
            return True

        key = f"bot:{bot_id}:channel:{channel_id}:last_ts"
        last_ts = self.redis.get(key)
        now = int(time.time())
        if last_ts is None:
            return True
        try:
            last_val = int(last_ts)
        except (TypeError, ValueError):  # pragma: no cover - defensive
            return True
        return now - last_val >= min_gap_seconds

    def record_reply(self, bot_id: int, channel_id: str) -> None:
        key = f"bot:{bot_id}:channel:{channel_id}:last_ts"
        self.redis.set(key, int(time.time()))


class RoundRobinSelector:
    """Round-robin agent selector persisted in Redis for multi-worker safety."""

    def __init__(self, redis_conn: redis.Redis) -> None:
        self.redis = redis_conn

    def next_agent_id(self, bot_id: int, agent_ids: Iterable[int]) -> int:
        ordered: List[int] = list(agent_ids)
        if not ordered:
            raise ValueError("No agents available for selection")
        ordered.sort()

        key = f"bot:{bot_id}:rr_index"
        next_index = self.redis.incr(key) - 1
        idx = next_index % len(ordered)
        return ordered[idx]

    def reset(self, bot_id: int) -> None:
        key = f"bot:{bot_id}:rr_index"
        self.redis.delete(key)


