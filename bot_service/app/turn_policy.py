"""Turn-taking and agent selection policy utilities."""

from __future__ import annotations

import random
import threading
import time
from typing import Dict, Iterable, List


# In-memory thread-safe storage
_storage_lock = threading.Lock()
_timestamp_storage: Dict[str, int] = {}
_round_robin_storage: Dict[str, int] = {}


class TurnPolicy:
    """Encapsulates logic for deciding if a bot should reply to a message."""

    def __init__(self, redis_conn=None) -> None:
        # Keep parameter for backwards compatibility but don't use it
        pass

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

    @staticmethod
    def decayed_probability(base_probability: int, reply_count: int, limit: int) -> int:
        """Linear decay from the full chance at zero replies down to zero at the limit."""
        if limit <= 0:
            return base_probability
        remaining = limit - max(reply_count, 0)
        if remaining <= 0:
            return 0
        scaled = base_probability * remaining / limit
        return max(0, min(100, int(round(scaled))))

    def min_gap_ok(self, bot_id: int, channel_id: str, min_gap_seconds: int) -> bool:
        if min_gap_seconds <= 0:
            return True

        key = f"bot:{bot_id}:channel:{channel_id}:last_ts"
        now = int(time.time())
        with _storage_lock:
            last_ts = _timestamp_storage.get(key)
        if last_ts is None:
            return True
        return now - last_ts >= min_gap_seconds

    def record_reply(self, bot_id: int, channel_id: str) -> None:
        key = f"bot:{bot_id}:channel:{channel_id}:last_ts"
        with _storage_lock:
            _timestamp_storage[key] = int(time.time())


class RoundRobinSelector:
    """Round-robin agent selector using in-memory storage."""

    def __init__(self, redis_conn=None) -> None:
        # Keep parameter for backwards compatibility but don't use it
        pass

    def next_agent_id(self, bot_id: int, agent_ids: Iterable[int]) -> int:
        ordered: List[int] = list(agent_ids)
        if not ordered:
            raise ValueError("No agents available for selection")
        ordered.sort()

        key = f"bot:{bot_id}:rr_index"
        with _storage_lock:
            current = _round_robin_storage.get(key, -1)
            current += 1
            _round_robin_storage[key] = current
        idx = current % len(ordered)
        return ordered[idx]

    def reset(self, bot_id: int) -> None:
        key = f"bot:{bot_id}:rr_index"
        with _storage_lock:
            _round_robin_storage.pop(key, None)


