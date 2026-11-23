"""Behavior of the on-new-message reply policy."""

from types import SimpleNamespace


def test_newer_posts_are_the_messages_that_arrived_after_the_trigger() -> None:
    from app import ws_worker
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
    from app import ws_worker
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
    from app import ws_worker
    ws_worker._answered_post_ids.clear()
    ws_worker.remember_answered_posts(9, {"a", "b"})

    assert ws_worker.post_already_answered(9, "b")
    assert not ws_worker.post_already_answered(9, "c")
    assert not ws_worker.post_already_answered(3, "b")

    ws_worker._answered_post_ids.clear()


def test_thread_context_drops_messages_from_other_threads() -> None:
    from app import ws_worker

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


def test_abstain_and_repeated_message_are_not_posted() -> None:
    from app.ws_worker import _is_abstain, repeats_own_previous_message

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
    from app.ws_worker import postable_root_id

    assert postable_root_id(None) is None
    assert postable_root_id({"id": "root", "root_id": "", "delete_at": 123}) is None
    assert postable_root_id({"id": "root", "root_id": "", "delete_at": 0}) == "root"
    assert postable_root_id({"id": "reply", "root_id": "root", "delete_at": 0}) == "root"


def test_thread_reply_count_ignores_the_opening_post() -> None:
    from app.ws_worker import thread_reply_count

    posts = [
        {"id": "root", "message": "topic"},
        {"id": "a", "root_id": "root", "message": "one"},
        {"id": "b", "root_id": "root", "message": "two", "type": "system_join_channel"},
        {"id": "c", "root_id": "root", "message": "three"},
    ]

    assert thread_reply_count(posts, "root") == 2


def test_merge_posts_keeps_one_copy_in_time_order() -> None:
    from app import ws_worker
    merged = ws_worker.merge_posts(
        [{"id": "b", "create_at": 2}, {"id": "a", "create_at": 1}],
        [{"id": "a", "create_at": 1}, {"id": "c", "create_at": 3}],
    )

    assert [post["id"] for post in merged] == ["a", "b", "c"]
