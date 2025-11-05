"""Application metrics exported via Prometheus."""

from __future__ import annotations

from prometheus_client import Counter


MESSAGES_PROCESSED = Counter("bot_messages_processed", "Total messages processed", ["bot_id"])


