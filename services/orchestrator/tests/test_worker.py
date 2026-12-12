from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from common.db.models import TopicModel
from common.schemas.topic import SearchPlan, TaskStage
from orchestrator.graphs.main_pipeline import Transition
from orchestrator.worker import TopicWorker, format_execution_error, run_worker_loop


class _FakeLoopWorker:
    def __init__(self, results: list[bool | Exception], stop_event: asyncio.Event) -> None:
        self._results = list(results)
        self._stop_event = stop_event
        self.calls = 0

    async def run_once(self) -> bool:
        self.calls += 1
        if not self._results:
            self._stop_event.set()
            return False
        nxt = self._results.pop(0)
        if not self._results:
            self._stop_event.set()
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


async def test_run_worker_loop_polls_and_stops_cleanly() -> None:
    stop_event = asyncio.Event()
    worker = _FakeLoopWorker([True, False], stop_event)

    await run_worker_loop(
        worker,  # type: ignore[arg-type]
        poll_interval=0.01,
        stop_event=stop_event,
    )

    assert worker.calls == 2


async def test_run_worker_loop_recovers_from_transient_queue_errors() -> None:
    stop_event = asyncio.Event()
    worker = _FakeLoopWorker([RuntimeError("db blip"), True], stop_event)

    await run_worker_loop(
        worker,  # type: ignore[arg-type]
        poll_interval=0.01,
        stop_event=stop_event,
    )

    assert worker.calls == 2


async def test_run_worker_loop_handles_cancellation_during_sleep() -> None:
    stop_event = asyncio.Event()

    class _IdleWorker:
        def __init__(self) -> None:
            self.called = asyncio.Event()

        async def run_once(self) -> bool:
            self.called.set()
            return False

    idle = _IdleWorker()
    task = asyncio.create_task(
        run_worker_loop(
            idle,  # type: ignore[arg-type]
            poll_interval=60.0,
            stop_event=stop_event,
        )
    )
    await asyncio.wait_for(idle.called.wait(), timeout=2.0)
    task.cancel()
    await asyncio.wait_for(task, timeout=2.0)


async def test_run_once_persists_diagnostic_search_plan_on_planning_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    topic_id = uuid4()
    topic = TopicModel(
        id=topic_id,
        query="Сталь 09Г2С",
        stage=TaskStage.PLANNING.value,
        search_plan={},
        created_at=datetime.now(UTC),
    )

    captured: dict[str, object] = {}

    class _FailingGraph:
        async def ainvoke(self, payload: dict[str, object]) -> dict[str, object]:
            raise RuntimeError("planner boom at https://secret.example/v1")

    worker = TopicWorker(AsyncMock(), _FailingGraph())  # type: ignore[arg-type]

    async def _fake_claim(owner: UUID) -> TopicModel | None:
        return topic

    async def _fake_heartbeat(topic_id: UUID, owner: UUID) -> None:
        await asyncio.sleep(60)

    async def _fake_finish(
        snapshot: TopicModel,
        owner: UUID,
        transition: Transition,
        error: str | None = None,
    ) -> bool:
        captured["transition"] = transition
        captured["error"] = error
        if transition.persist is not None:
            await transition.persist(AsyncMock(), snapshot)
        return True

    monkeypatch.setattr(worker, "claim", _fake_claim)
    monkeypatch.setattr(worker, "heartbeat", _fake_heartbeat)
    monkeypatch.setattr(worker, "finish", _fake_finish)

    assert await worker.run_once() is True
    transition = captured["transition"]
    assert isinstance(transition, Transition)
    assert transition.stage == TaskStage.FAILED.value
    assert transition.checkpoint["retry_stage"] == TaskStage.PLANNING.value

    saved_plan = SearchPlan.model_validate(topic.search_plan)
    assert saved_plan.topic_id == topic_id
    assert saved_plan.sub_questions == []
    assert saved_plan.approved is False
    assert saved_plan.error is not None
    assert "planner boom" in saved_plan.error
    assert "secret.example" not in saved_plan.error


def test_format_execution_error_sanitizes_urls_and_http_errors() -> None:
    req = httpx.Request("GET", "https://api.internal/secret?token=123")
    resp = httpx.Response(503, request=req)
    exc = httpx.HTTPStatusError("boom", request=req, response=resp)
    assert format_execution_error("planning", exc) == "planning: HTTPStatusError: HTTP 503"

    raw = RuntimeError("failed contacting https://secret.example/path")
    formatted = format_execution_error("planning", raw)
    assert "<url>" in formatted
    assert "secret.example" not in formatted
