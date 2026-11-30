from __future__ import annotations

from pathlib import Path

import pytest

from ikaros_runtime.storage import SqliteRuntimeStore

from .helpers import run_config_template


def test_agent_mailbox_survives_restart_and_projection_rebuild(tmp_path: Path) -> None:
    database = tmp_path / "state.db"
    store = SqliteRuntimeStore(database)
    source, _ = store.create_thread("Source")
    target, _ = store.create_thread("Target")
    try:
        first, first_event, first_count = store.queue_agent_message(
            target_thread_id=target.id,
            source_thread_id=source.id,
            source_task_name="root",
            content="first durable message",
            client_request_id="message-request-1",
        )
        second, _second_event, second_count = store.queue_agent_message(
            target_thread_id=target.id,
            source_thread_id=source.id,
            source_task_name="root",
            content="second durable message",
            client_request_id="message-request-2",
        )
        assert first_event is not None
        assert first_count == 1
        assert second_count == 2
        assert first.status == second.status == "pending"
    finally:
        store.close()

    reopened = SqliteRuntimeStore(database)
    try:
        messages = reopened.pending_agent_mailbox_messages(target.id)
        assert [message.content for message in messages] == [
            "first durable message",
            "second durable message",
        ]
        assert [message.client_request_id for message in messages] == [
            "message-request-1",
            "message-request-2",
        ]

        duplicate, duplicate_event, duplicate_count = reopened.queue_agent_message(
            target_thread_id=target.id,
            source_thread_id=source.id,
            source_task_name="root",
            content="first durable message",
            client_request_id="message-request-1",
        )
        assert duplicate.message_id == first.message_id
        assert duplicate_event is None
        assert duplicate_count == 2
        with pytest.raises(ValueError, match="different parameters"):
            reopened.queue_agent_message(
                target_thread_id=target.id,
                source_thread_id=source.id,
                source_task_name="root",
                content="conflicting content",
                client_request_id="message-request-1",
            )

        reopened.rebuild_projections()
        rebuilt = reopened.pending_agent_mailbox_messages(target.id)
        assert [message.message_id for message in rebuilt] == [
            first.message_id,
            second.message_id,
        ]
        assert reopened.pending_agent_mailbox_count(target.id) == 2
        events = reopened.replay_events(0, 1000)[0]
        assert [event.type for event in events].count("agent.message_queued") == 2
    finally:
        reopened.close()


def test_followup_mailbox_consumption_rolls_back_with_turn_creation(tmp_path: Path) -> None:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    try:
        source, _ = store.create_thread("Source")
        target, _ = store.create_thread("Target")
        queued, _event, _count = store.queue_agent_message(
            target_thread_id=target.id,
            source_thread_id=source.id,
            source_task_name="root",
            content="waiting message",
            client_request_id="message-request-rollback",
        )
        before_events = store.latest_sequence()
        before_turns = store._connection.execute(
            "SELECT COUNT(*) FROM turns WHERE thread_id = ?",
            (target.id,),
        ).fetchone()[0]

        with pytest.raises(RuntimeError, match="mailbox message is invalid"):
            store.prepare_turn(
                thread_id=target.id,
                branch_id=target.default_branch_id,
                content="follow-up",
                run_config_template=run_config_template("scripted", "scripted-v1"),
                client_request_id="followup-request-rollback",
                agent_mailbox_message_ids=(queued.message_id, "mailbox_missing"),
            )

        assert store.latest_sequence() == before_events
        assert store._connection.execute(
            "SELECT COUNT(*) FROM turns WHERE thread_id = ?",
            (target.id,),
        ).fetchone()[0] == before_turns
        assert store.pending_agent_mailbox_count(target.id) == 1
    finally:
        store.close()
