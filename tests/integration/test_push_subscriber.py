"""Real-Valkey integration coverage for the per-session subscriber loop."""

import asyncio
import json

import pytest

from memoryhub_core.services.push_broadcast import broadcast_to_sessions
from memoryhub_core.services.push_subscriber import (
    ensure_memoryhub_subscriber_running,
    get_active_subscriber_count,
    stop_memoryhub_subscriber,
)
from memoryhub_core.services.valkey_client import ValkeyClient

pytestmark = pytest.mark.integration


class RecordingSession:
    """Small stand-in for a connected MCP session."""

    def __init__(self, *, failures: int = 0) -> None:
        self.failures = failures
        self.notifications = []
        self.delivered = asyncio.Event()

    async def send_notification(self, notification) -> None:
        self.notifications.append(notification)
        if len(self.notifications) <= self.failures:
            raise RuntimeError("simulated transport failure")
        self.delivered.set()


def _notification_payload(notification):
    """Unwrap MCP's ServerNotification root model across MCP versions."""
    return getattr(notification, "root", notification)


async def test_subscriber_delivers_broadcast_from_real_valkey(
    valkey_client: ValkeyClient,
) -> None:
    session_id = "subscriber-delivery-session"
    session = RecordingSession()
    notification = {
        "method": "notifications/resources/updated",
        "params": {"uri": "memoryhub://memory/integration-test"},
    }
    await valkey_client.register_active_session(session_id)
    await ensure_memoryhub_subscriber_running(session_id, session, valkey_client)

    try:
        stats = await broadcast_to_sessions(
            notification,
            memory_embedding=None,
            valkey_client=valkey_client,
        )
        await asyncio.wait_for(session.delivered.wait(), timeout=3)

        assert stats == {"targeted": 1, "delivered": 1, "filtered": 0, "errors": 0}
        assert len(session.notifications) == 1
        delivered = _notification_payload(session.notifications[0])
        assert delivered.method == notification["method"]
        assert str(delivered.params.uri) == notification["params"]["uri"]
    finally:
        await stop_memoryhub_subscriber(session_id)


async def test_subscriber_continues_after_real_valkey_pop_timeouts(
    valkey_client: ValkeyClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty-queue BRPOP timeout is a heartbeat, not a loop failure."""
    session_id = "subscriber-timeout-session"
    session = RecordingSession()
    timeout_count = 0
    saw_repeated_timeouts = asyncio.Event()
    real_pop = valkey_client.pop_broadcast_message

    async def observe_pop(_session_id: str, timeout_seconds: int | None = None) -> str | None:
        nonlocal timeout_count
        result = await real_pop(_session_id, timeout_seconds=1)
        if result is None:
            timeout_count += 1
            if timeout_count == 2:
                saw_repeated_timeouts.set()
        return result

    monkeypatch.setattr(valkey_client, "pop_broadcast_message", observe_pop)
    await ensure_memoryhub_subscriber_running(session_id, session, valkey_client)

    try:
        await asyncio.wait_for(saw_repeated_timeouts.wait(), timeout=4)
        assert session.notifications == []
        assert get_active_subscriber_count() == 1
    finally:
        await stop_memoryhub_subscriber(session_id)


async def test_subscriber_retries_delivery_failure_through_valkey_queue(
    valkey_client: ValkeyClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_id = "subscriber-retry-session"
    session = RecordingSession(failures=1)
    notification = {
        "method": "notifications/resources/updated",
        "params": {"uri": "memoryhub://memory/retry-test"},
    }
    attempts_seen = []
    real_pop = valkey_client.pop_broadcast_message

    async def record_attempt(
        _session_id: str,
        timeout_seconds: int | None = None,
    ) -> str | None:
        message = await real_pop(_session_id, timeout_seconds=timeout_seconds)
        if message is not None:
            attempts_seen.append(json.loads(message)["attempt"])
        return message

    monkeypatch.setattr(valkey_client, "pop_broadcast_message", record_attempt)
    await valkey_client.register_active_session(session_id)
    await ensure_memoryhub_subscriber_running(session_id, session, valkey_client)

    try:
        stats = await broadcast_to_sessions(
            notification,
            memory_embedding=None,
            valkey_client=valkey_client,
        )
        await asyncio.wait_for(session.delivered.wait(), timeout=3)

        assert stats["delivered"] == 1
        assert len(session.notifications) == 2
        assert attempts_seen == [0, 1]
        delivered = _notification_payload(session.notifications[-1])
        assert str(delivered.params.uri) == notification["params"]["uri"]
    finally:
        await stop_memoryhub_subscriber(session_id)


async def test_stopping_subscriber_cancels_task_and_cleans_registry(
    valkey_client: ValkeyClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_id = "subscriber-cancellation-session"
    session = RecordingSession()
    waiting_for_message = asyncio.Event()
    real_pop = valkey_client.pop_broadcast_message

    async def observe_pop(
        _session_id: str,
        timeout_seconds: int | None = None,
    ) -> str | None:
        waiting_for_message.set()
        return await real_pop(_session_id, timeout_seconds=timeout_seconds)

    monkeypatch.setattr(valkey_client, "pop_broadcast_message", observe_pop)
    await ensure_memoryhub_subscriber_running(session_id, session, valkey_client)
    await asyncio.wait_for(waiting_for_message.wait(), timeout=1)
    assert get_active_subscriber_count() == 1

    await stop_memoryhub_subscriber(session_id)

    assert get_active_subscriber_count() == 0
