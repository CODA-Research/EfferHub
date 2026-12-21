"""Behavior of the on-new-message reply policy."""

from types import SimpleNamespace


def test_newer_posts_are_the_messages_that_arrived_after_the_trigger() -> None:
    from efferhub import ws_worker
    posts = [
        {"id": "a", "user_id": "u1", "create_at": 1, "message": "first"},
        {"id": "b", "user_id": "bot", "create_at": 2, "message": "already posted"},
        {"id": "c", "user_id": "u2", "create_at": 3, "message": "second"},
        {"id": "d", "user_id": "u2", "create_at": 4, "message": "   "},
        {"id": "e", "user_id": "u2", "create_at": 5, "message": "@bot SET_SYSTEM_PROMPT hello"},
    ]

    newer = ws_worker.newer_user_posts(posts, "a", "bot")

    assert [post["id"] for post in newer] == ["c"]


def test_on_new_message_action_uses_the_setting_and_falls_back_to_the_old_checkbox() -> None:
    from efferhub import ws_worker
    assert ws_worker.on_new_message_action(
        SimpleNamespace(on_new_message="rewrite", cancel_on_new_message=True)
    ) == "rewrite"
    assert ws_worker.on_new_message_action(
        SimpleNamespace(on_new_message=None, cancel_on_new_message=True)
    ) == "cancel"
    assert ws_worker.on_new_message_action(
        SimpleNamespace(on_new_message="nope", cancel_on_new_message=False)
    ) == "ignore"


def test_a_rewritten_reply_marks_the_posts_it_already_covered() -> None:
    from efferhub import ws_worker
    ws_worker._answered_post_ids.clear()
    ws_worker.remember_answered_posts(9, {"a", "b"})

    assert ws_worker.post_already_answered(9, "b")
    assert not ws_worker.post_already_answered(9, "c")
    assert not ws_worker.post_already_answered(3, "b")

    ws_worker._answered_post_ids.clear()


def test_thread_context_drops_messages_from_other_threads() -> None:
    from efferhub import ws_worker

    posts = [
        {"id": "root", "root_id": "", "create_at": 1, "message": "start"},
        {"id": "reply", "root_id": "root", "create_at": 2, "message": "in this thread"},
        {"id": "other", "root_id": "", "create_at": 3, "message": "another thread"},
        {"id": "other-reply", "root_id": "other", "create_at": 4, "message": "elsewhere"},
    ]

    visible = ws_worker.posts_in_scope(posts, scope="thread", thread_root_id="root")
    assert [post["id"] for post in visible] == ["root", "reply"]

    wider = ws_worker.posts_in_scope(posts, scope="channel", thread_root_id="root")
    assert [post["id"] for post in wider] == ["root", "reply", "other", "other-reply"]


def test_thread_history_labels_every_author_including_trigger() -> None:
    from efferhub import ws_worker

    posts = [
        {"id": "root", "user_id": "u-erjon", "message": "Proposal: open borders are fine"},
        {"id": "n1", "user_id": "u-nora", "message": "My town hospitals are full"},
        {"id": "m1", "user_id": "u-mate", "message": "you're too lazy erjon"},
    ]
    labels = {"u-erjon": "@erjon", "u-nora": "@nora", "u-mate": "@mate"}
    history = ws_worker._build_thread_history(
        posts,
        bot_user_id="u-facilion",
        trigger_post_id="m1",
        user_labels=labels,
        include_trigger=True,
    )
    assert "erjon: Proposal: open borders are fine" in history
    assert "nora: My town hospitals are full" in history
    assert "mate: you're too lazy erjon" in history
    # Bare usernames (no @) so models address people the way prompts require
    assert "@mate:" not in history

    labeled = ws_worker.label_user_message(
        "you're too lazy erjon",
        author_user_id="u-mate",
        bot_user_id="u-facilion",
        user_labels=labels,
    )
    assert labeled == "mate: you're too lazy erjon"


def test_abstain_and_repeated_message_are_not_posted() -> None:
    from efferhub.ws_worker import _is_abstain, repeats_own_previous_message

    assert _is_abstain("NO_INTERVENTION")
    assert _is_abstain('{"intervention_needed": false}')
    assert not _is_abstain("That claim does not follow.")

    posts = [
        {"user_id": "facilion", "create_at": 1, "message": "Great discussion everyone!"},
        {"user_id": "nora", "create_at": 2, "message": "I disagree."},
    ]
    assert repeats_own_previous_message(posts, "facilion", "Great discussion everyone!")
    assert not repeats_own_previous_message(posts, "facilion", "Let's get back to the claim.")


def test_deleted_and_reply_posts_resolve_to_a_postable_root() -> None:
    from efferhub.ws_worker import postable_root_id

    assert postable_root_id(None) is None
    assert postable_root_id({"id": "root", "root_id": "", "delete_at": 123}) is None
    assert postable_root_id({"id": "root", "root_id": "", "delete_at": 0}) == "root"
    assert postable_root_id({"id": "reply", "root_id": "root", "delete_at": 0}) == "root"


def test_thread_reply_count_ignores_the_opening_post() -> None:
    from efferhub.ws_worker import thread_reply_count

    posts = [
        {"id": "root", "message": "topic"},
        {"id": "a", "root_id": "root", "message": "one"},
        {"id": "b", "root_id": "root", "message": "two", "type": "system_join_channel"},
        {"id": "c", "root_id": "root", "message": "three"},
    ]

    assert thread_reply_count(posts, "root") == 2


def test_merge_posts_keeps_one_copy_in_time_order() -> None:
    from efferhub import ws_worker
    merged = ws_worker.merge_posts(
        [{"id": "b", "create_at": 2}, {"id": "a", "create_at": 1}],
        [{"id": "a", "create_at": 1}, {"id": "c", "create_at": 3}],
    )

    assert [post["id"] for post in merged] == ["a", "b", "c"]


def test_sanitize_reply_mentions_keeps_only_thread_usernames() -> None:
    from efferhub.ws_worker import sanitize_reply_mentions

    text = "Hey @Nora and @user and @ThinkTwice, focus please."
    cleaned = sanitize_reply_mentions(text, {"nora"})
    assert cleaned == "Hey @Nora and user and ThinkTwice, focus please."


def test_single_agent_waits_for_multi_agent_then_resumes() -> None:
    import threading
    import time

    from efferhub import ws_worker

    ws_worker.reset_thread_turns_for_tests()
    key = "thread:wait-test"
    resumed = threading.Event()
    order: list[str] = []

    def multi() -> None:
        ws_worker.begin_thread_turn(1, agent_count=4, activity_key=key, trigger_post_id="p1")
        order.append("multi-start")
        time.sleep(0.2)
        order.append("multi-end")
        ws_worker.end_thread_turn(1, key)

    def single() -> None:
        time.sleep(0.05)
        # No pending evaluator post -> should not wait on active-only when trigger unset path
        # With no trigger and multi active, single waits for active multi-agent.
        ws_worker.begin_thread_turn(2, agent_count=1, activity_key=key)
        order.append("single-start")
        resumed.set()
        ws_worker.end_thread_turn(2, key)

    t1 = threading.Thread(target=multi)
    t2 = threading.Thread(target=single)
    t1.start()
    t2.start()
    t1.join(timeout=2)
    t2.join(timeout=2)
    assert resumed.is_set()
    assert order == ["multi-start", "multi-end", "single-start"]
    ws_worker.reset_thread_turns_for_tests()


def test_single_agent_waits_until_evaluator_queue_is_idle() -> None:
    import threading
    import time

    from efferhub import ws_worker

    ws_worker.reset_thread_turns_for_tests()
    key = "thread:through-trigger"
    order: list[str] = []

    ws_worker.register_serial_evaluator(1, 4)
    ws_worker.note_post_awaiting_evaluators(key, "post-old")
    ws_worker.note_post_awaiting_evaluators(key, "post-trigger")
    ws_worker.note_post_awaiting_evaluators(key, "post-newer")

    def single() -> None:
        ws_worker.begin_thread_turn(
            2, agent_count=1, activity_key=key, trigger_post_id="post-trigger"
        )
        order.append("single-start")
        ws_worker.end_thread_turn(2, key)

    t = threading.Thread(target=single)
    t.start()
    time.sleep(0.15)
    assert order == []
    ws_worker.mark_evaluator_finished(1, key, "post-old")
    ws_worker.mark_evaluator_finished(1, key, "post-trigger")
    time.sleep(0.15)
    # Newer evaluator work still blocks — wait for Facilion again.
    assert order == []
    ws_worker.mark_evaluator_finished(1, key, "post-newer")
    t.join(timeout=2)
    assert order == ["single-start"]
    ws_worker.reset_thread_turns_for_tests()


def test_posted_reply_blocks_next_single_until_evaluator_finishes() -> None:
    """After a debater posts, others wait for Facilion before the next turn."""
    from efferhub import ws_worker

    ws_worker.reset_thread_turns_for_tests()
    key = "thread:post-gate"
    ws_worker.register_serial_evaluator(1, 4)
    ws_worker.note_post_awaiting_evaluators(key, "debater-post-1")
    reasons = ws_worker._single_agent_blockers(key, bot_id=2, trigger_post_id=None)
    assert reasons["evaluator_pending"] == [1]
    ws_worker.mark_evaluator_finished(1, key, "debater-post-1")
    reasons = ws_worker._single_agent_blockers(key, bot_id=2, trigger_post_id=None)
    assert reasons["evaluator_pending"] == []
    assert reasons["evaluator_active"] == []
    ws_worker.reset_thread_turns_for_tests()


def test_evaluator_own_posts_do_not_block_debaters() -> None:
    """Facilion's replies must not sit as pending forever (own WS is skipped)."""
    from efferhub import ws_worker

    ws_worker.reset_thread_turns_for_tests()
    key = "thread:facilion-own"
    facilion_user = "facilion-user-id"
    ws_worker.register_serial_evaluator(1, 4, user_id=facilion_user)
    ws_worker.note_post_awaiting_evaluators(
        key, "facilion-reply", author_user_id=facilion_user
    )
    reasons = ws_worker._single_agent_blockers(key, bot_id=3, trigger_post_id=None)
    assert reasons["evaluator_pending"] == []
    # A later note without author still stays clear via done-set.
    ws_worker.note_post_awaiting_evaluators(key, "facilion-reply")
    reasons = ws_worker._single_agent_blockers(key, bot_id=3, trigger_post_id=None)
    assert reasons["evaluator_pending"] == []
    ws_worker.reset_thread_turns_for_tests()


def test_single_agents_take_turns_one_at_a_time() -> None:
    import threading
    import time

    from efferhub import ws_worker

    ws_worker.reset_thread_turns_for_tests()
    key = "thread:single-slot"
    order: list[str] = []

    def runner(bot_id: int) -> None:
        ws_worker.begin_thread_turn(bot_id, agent_count=1, activity_key=key, trigger_post_id=None)
        order.append(f"start-{bot_id}")
        time.sleep(0.2)
        order.append(f"end-{bot_id}")
        ws_worker.end_thread_turn(bot_id, key)

    t1 = threading.Thread(target=runner, args=(3,))
    t2 = threading.Thread(target=runner, args=(4,))
    t1.start()
    time.sleep(0.05)
    t2.start()
    t1.join(timeout=2)
    t2.join(timeout=2)
    assert order in (
        ["start-3", "end-3", "start-4", "end-4"],
        ["start-4", "end-4", "start-3", "end-3"],
    )
    # Must not interleave starts before the other ends.
    assert order.index("end-3") < order.index("start-4") or order.index("end-4") < order.index("start-3")
    ws_worker.reset_thread_turns_for_tests()


def test_all_bots_enqueue_fifo_per_thread() -> None:
    import queue
    import threading

    from efferhub import ws_worker

    ws_worker.reset_thread_turns_for_tests()
    ws_worker.register_serial_evaluator(1, 4)
    wake: queue.Queue = queue.Queue()
    lock = threading.Lock()
    pending: dict = {}

    def job(post_id: str) -> dict:
        return {
            "post_id": post_id,
            "channel_id": "chan",
            "thread_root_id": "root-1",
            "callback": lambda: None,
        }

    assert ws_worker.enqueue_bot_reply_job(
        bot_id=1,
        agent_count=4,
        job=job("a"),
        pending_by_thread=pending,
        wake_queue=wake,
        pending_lock=lock,
    ) == "enqueued"
    assert ws_worker.enqueue_bot_reply_job(
        bot_id=1,
        agent_count=4,
        job=job("b"),
        pending_by_thread=pending,
        wake_queue=wake,
        pending_lock=lock,
    ) == "enqueued"
    assert [j["post_id"] for j in pending["thread:root-1"]] == ["a", "b"]
    assert ws_worker._evaluator_pending_posts["thread:root-1"][1] == {"a", "b"}

    first = ws_worker.take_next_thread_job(
        thread_key="thread:root-1",
        pending_by_thread=pending,
        wake_queue=wake,
        pending_lock=lock,
    )
    assert first and first["post_id"] == "a"
    second = ws_worker.take_next_thread_job(
        thread_key=wake.get_nowait(),
        pending_by_thread=pending,
        wake_queue=wake,
        pending_lock=lock,
    )
    assert second and second["post_id"] == "b"
    ws_worker.finish_serial_reply_job(1, 4, first)
    ws_worker.finish_serial_reply_job(1, 4, second)
    assert "thread:root-1" not in ws_worker._evaluator_pending_posts

    pending.clear()
    while not wake.empty():
        wake.get_nowait()
    assert ws_worker.enqueue_bot_reply_job(
        bot_id=3,
        agent_count=1,
        job=job("c"),
        pending_by_thread=pending,
        wake_queue=wake,
        pending_lock=lock,
    ) == "enqueued"
    assert ws_worker.enqueue_bot_reply_job(
        bot_id=3,
        agent_count=1,
        job=job("d"),
        pending_by_thread=pending,
        wake_queue=wake,
        pending_lock=lock,
    ) == "enqueued"
    assert [j["post_id"] for j in pending["thread:root-1"]] == ["c", "d"]
    # Debater enqueue still marks the post as awaiting the registered evaluator.
    assert ws_worker._evaluator_pending_posts["thread:root-1"][1] == {"c", "d"}
    ws_worker.reset_thread_turns_for_tests()


def test_direct_message_does_not_wait_for_group_evaluator() -> None:
    import queue
    import threading

    from efferhub import ws_worker

    ws_worker.reset_thread_turns_for_tests()
    ws_worker.register_serial_evaluator(1, 4)
    wake: queue.Queue = queue.Queue()
    lock = threading.Lock()
    pending: dict = {}
    job = {
        "post_id": "dm-post",
        "channel_id": "dm-chan",
        "thread_root_id": "dm-post",
        "author_user_id": "human",
        "is_direct_message": True,
        "callback": lambda: None,
    }
    assert ws_worker.enqueue_bot_reply_job(
        bot_id=2,
        agent_count=1,
        job=job,
        pending_by_thread=pending,
        wake_queue=wake,
        pending_lock=lock,
    ) == "enqueued"
    assert "thread:dm-post" not in ws_worker._evaluator_pending_posts
    ws_worker.begin_thread_turn(
        2,
        agent_count=1,
        activity_key="thread:dm-post",
        trigger_post_id="dm-post",
        skip_evaluator_wait=True,
    )
    assert ws_worker._single_agent_slot["thread:dm-post"] == 2
    ws_worker.end_thread_turn(2, "thread:dm-post")
    ws_worker.reset_thread_turns_for_tests()


def test_evaluator_outside_the_channel_does_not_block() -> None:
    from efferhub import ws_worker

    ws_worker.reset_thread_turns_for_tests()
    ws_worker.register_serial_evaluator(1, 4)
    ws_worker.set_evaluator_channels(1, {"room-a"})
    ws_worker.note_post_awaiting_evaluators(
        "thread:root-b", "post-b", channel_id="room-b"
    )
    reasons = ws_worker._single_agent_blockers(
        "thread:root-b", bot_id=2, trigger_post_id="post-b"
    )
    assert reasons["evaluator_pending"] == []
    assert reasons["trigger_pending"] == []
    ws_worker.note_post_awaiting_evaluators(
        "thread:root-a", "post-a", channel_id="room-a"
    )
    reasons = ws_worker._single_agent_blockers(
        "thread:root-a", bot_id=2, trigger_post_id="post-a"
    )
    assert reasons["evaluator_pending"] == [1]
    ws_worker.forget_evaluator_channel(1, "room-a")
    reasons = ws_worker._single_agent_blockers(
        "thread:root-a", bot_id=2, trigger_post_id="post-a"
    )
    assert reasons["evaluator_pending"] == []
    ws_worker.reset_thread_turns_for_tests()


def test_strip_think_blocks_removes_empty_and_full_blocks() -> None:
    from efferhub.llm import strip_think_blocks

    assert strip_think_blocks("<think></think>Hello") == "Hello"
    assert strip_think_blocks("<think>secret</think>\nNO_INTERVENTION") == "NO_INTERVENTION"


def test_inflight_claim_blocks_a_second_owner() -> None:
    from efferhub import ws_worker

    ws_worker._inflight_post_ids.clear()
    assert ws_worker.claim_inflight_post(1, "post-a")
    assert not ws_worker.claim_inflight_post(1, "post-a")
    assert ws_worker.post_should_skip_enqueue(1, "post-a")
    ws_worker.release_inflight_post(1, "post-a")
    assert not ws_worker.post_should_skip_enqueue(1, "post-a")
    ws_worker._inflight_post_ids.clear()
