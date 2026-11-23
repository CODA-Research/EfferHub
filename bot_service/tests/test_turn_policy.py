"""Tests for turn policy logic."""

from __future__ import annotations

import random
import time

import fakeredis

from app.turn_policy import RoundRobinSelector, TurnPolicy


def test_probability_distribution():
    random.seed(42)
    redis_conn = fakeredis.FakeRedis()
    policy = TurnPolicy(redis_conn)
    trials = 1000
    hits = sum(1 for _ in range(trials) if policy.probability_ok(30))
    ratio = hits / trials
    assert 0.2 < ratio < 0.4


def test_reply_chance_decays_toward_the_thread_limit():
    policy = TurnPolicy()
    assert policy.decayed_probability(22, 0, 0) == 22
    assert policy.decayed_probability(22, 0, 10) == 22
    assert policy.decayed_probability(22, 5, 10) == 11
    assert policy.decayed_probability(22, 9, 10) == 2
    assert policy.decayed_probability(22, 10, 10) == 0
    assert policy.decayed_probability(22, 14, 10) == 0


def test_min_gap_enforcement():
    redis_conn = fakeredis.FakeRedis()
    policy = TurnPolicy(redis_conn)
    bot_id = 1
    channel_id = "chan"

    assert policy.min_gap_ok(bot_id, channel_id, 10) is True
    policy.record_reply(bot_id, channel_id)
    assert policy.min_gap_ok(bot_id, channel_id, 10) is False

    now = int(time.time()) - 20
    redis_conn.set(f"bot:{bot_id}:channel:{channel_id}:last_ts", now)
    assert policy.min_gap_ok(bot_id, channel_id, 10) is True


def test_round_robin_selector():
    redis_conn = fakeredis.FakeRedis()
    selector = RoundRobinSelector(redis_conn)
    order = [selector.next_agent_id(1, [5, 7, 9]) for _ in range(5)]
    assert order == [5, 7, 9, 5, 7]

