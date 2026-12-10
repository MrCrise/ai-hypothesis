from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Self
from uuid import UUID, uuid4

from common.db.models import TopicModel
from common.inference.client import InferenceClientError
from common.schemas.topic import (
    SearchPlan,
    SearchQueryItem,
    SubQuestionAspect,
    SubQuestionPlan,
    TaskStage,
)
from orchestrator.worker import process_next_planning_topic, run_worker_loop


class _FakeResult:
    def __init__(self, scalar: TopicModel | None) -> None:
        self._scalar = scalar

    def scalar_one_or_none(self) -> TopicModel | None:
        return self._scalar


class _FakeSession:
    def __init__(self, topics: dict[UUID, TopicModel]) -> None:
        self._topics = topics
        self.closed = False
        self.committed = False
        self.executed_statements: list[Any] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.closed = True

    async def execute(self, stmt: Any) -> _FakeResult:
        self.executed_statements.append(stmt)
        planning_topics = [
            topic for topic in self._topics.values() if topic.stage == TaskStage.PLANNING.value
        ]
        planning_topics.sort(key=lambda item: item.created_at)
        return _FakeResult(planning_topics[0] if planning_topics else None)

    async def get(self, model: type[TopicModel], ident: UUID) -> TopicModel | None:
        assert model is TopicModel
        return self._topics.get(ident)

    async def commit(self) -> None:
        self.committed = True


class _FakeSessionFactory:
    def __init__(self, topics: dict[UUID, TopicModel]) -> None:
        self.topics = topics
        self.sessions: list[_FakeSession] = []

    def __call__(self) -> _FakeSession:
        session = _FakeSession(self.topics)
        self.sessions.append(session)
        return session


def _make_topic(
    *,
    stage: TaskStage = TaskStage.PLANNING,
    query: str = "Снижение трещинообразования при непрерывной разливке стали 09Г2С",
) -> TopicModel:
    return TopicModel(
        id=uuid4(),
        query=query,
        stage=stage.value,
        search_plan={},
        year_from=2015,
        year_to=2025,
        languages=["ru", "en"],
        publication_types=["journal-article"],
        created_at=datetime.now(UTC),
    )


def _make_plan(topic_id: UUID) -> SearchPlan:
    return SearchPlan(
        topic_id=topic_id,
        sub_questions=[
            SubQuestionPlan(
                sub_question="Влияние скорости охлаждения на трещинообразование стали 09Г2С",
                aspect=SubQuestionAspect.PROCESS_STAGE,
                search_queries=[
                    SearchQueryItem(
                        query="continuous casting 09G2S crack formation cooling rate",
                        language="en",
                    ),
                    SearchQueryItem(
                        query="непрерывная разливка 09Г2С трещинообразование охлаждение",
                        language="ru",
                    ),
                ],
            )
        ],
        approved=False,
        generated_at=datetime.now(UTC),
    )


class _RecordingPlanner:
    def __init__(
        self,
        session_factory: _FakeSessionFactory,
        *,
        result_plan: SearchPlan | None = None,
        error: Exception | None = None,
        on_generate: Any | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._result_plan = result_plan
        self._error = error
        self._on_generate = on_generate
        self.calls: list[dict[str, Any]] = []
        self.session_states_at_generate: list[tuple[int, bool]] = []

    async def generate(
        self,
        *,
        topic_id: UUID,
        query: str,
        languages: list[str] | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        publication_types: list[str] | None = None,
    ) -> SearchPlan:
        self.calls.append(
            {
                "topic_id": topic_id,
                "query": query,
                "languages": languages,
                "year_from": year_from,
                "year_to": year_to,
                "publication_types": publication_types,
            }
        )
        self.session_states_at_generate.append(
            (
                len(self._session_factory.sessions),
                self._session_factory.sessions[0].closed,
            )
        )
        if self._on_generate is not None:
            self._on_generate()
        if self._error is not None:
            raise self._error
        assert self._result_plan is not None
        return self._result_plan


async def test_process_next_planning_topic_returns_false_when_empty() -> None:
    other_topic = _make_topic(stage=TaskStage.AWAITING_PLAN_APPROVAL)
    factory = _FakeSessionFactory({other_topic.id: other_topic})
    planner = _RecordingPlanner(factory, result_plan=_make_plan(other_topic.id))

    processed = await process_next_planning_topic(factory, planner)  # type: ignore[arg-type]

    assert processed is False
    assert planner.calls == []
    assert len(factory.sessions) == 1
    assert factory.sessions[0].closed is True
    assert factory.sessions[0].committed is False


async def test_process_next_planning_topic_happy_path_closes_session_before_llm() -> None:
    topic = _make_topic(stage=TaskStage.PLANNING)
    expected_plan = _make_plan(topic.id)
    factory = _FakeSessionFactory({topic.id: topic})
    planner = _RecordingPlanner(factory, result_plan=expected_plan)

    processed = await process_next_planning_topic(factory, planner)  # type: ignore[arg-type]

    assert processed is True
    assert len(planner.calls) == 1
    assert planner.calls[0] == {
        "topic_id": topic.id,
        "query": topic.query,
        "languages": ["ru", "en"],
        "year_from": 2015,
        "year_to": 2025,
        "publication_types": ["journal-article"],
    }
    # Critical: Session 1 must be closed before generate() runs, and Session 2 not opened yet.
    assert planner.session_states_at_generate == [(1, True)]

    assert len(factory.sessions) == 2
    assert factory.sessions[0].closed is True
    assert factory.sessions[0].committed is False
    assert factory.sessions[1].closed is True
    assert factory.sessions[1].committed is True

    assert topic.stage == TaskStage.AWAITING_PLAN_APPROVAL.value
    saved_plan = SearchPlan.model_validate(topic.search_plan)
    assert saved_plan.topic_id == topic.id
    assert len(saved_plan.sub_questions) == 1
    assert saved_plan.approved is False
    assert saved_plan.error is None


async def test_process_next_planning_topic_handles_inference_error() -> None:
    topic = _make_topic(stage=TaskStage.PLANNING)
    factory = _FakeSessionFactory({topic.id: topic})
    planner = _RecordingPlanner(
        factory,
        error=InferenceClientError("LLM server unavailable after retries"),
    )

    processed = await process_next_planning_topic(factory, planner)  # type: ignore[arg-type]

    assert processed is True
    assert len(factory.sessions) == 2
    assert factory.sessions[1].committed is True
    assert topic.stage == TaskStage.FAILED.value

    saved_plan = SearchPlan.model_validate(topic.search_plan)
    assert saved_plan.topic_id == topic.id
    assert saved_plan.sub_questions == []
    assert saved_plan.approved is False
    assert saved_plan.error == "LLM server unavailable after retries"


async def test_process_next_planning_topic_handles_validation_error() -> None:
    class SearchPlanValidationError(ValueError):
        pass

    topic = _make_topic(stage=TaskStage.PLANNING)
    factory = _FakeSessionFactory({topic.id: topic})
    planner = _RecordingPlanner(
        factory,
        error=SearchPlanValidationError("Expected at least 3 sub-questions, got 1"),
    )

    processed = await process_next_planning_topic(factory, planner)  # type: ignore[arg-type]

    assert processed is True
    assert len(factory.sessions) == 2
    assert factory.sessions[1].committed is True
    assert topic.stage == TaskStage.FAILED.value

    saved_plan = SearchPlan.model_validate(topic.search_plan)
    assert saved_plan.error == "Expected at least 3 sub-questions, got 1"
    assert saved_plan.sub_questions == []
    assert saved_plan.approved is False


async def test_process_next_planning_topic_empty_exception_message_uses_class_name() -> None:
    topic = _make_topic(stage=TaskStage.PLANNING)
    factory = _FakeSessionFactory({topic.id: topic})
    planner = _RecordingPlanner(factory, error=InferenceClientError(""))

    processed = await process_next_planning_topic(factory, planner)  # type: ignore[arg-type]

    assert processed is True
    assert topic.stage == TaskStage.FAILED.value
    saved_plan = SearchPlan.model_validate(topic.search_plan)
    assert saved_plan.error == "InferenceClientError"


async def test_process_next_planning_topic_skips_if_stage_changed_externally() -> None:
    topic = _make_topic(stage=TaskStage.PLANNING)
    expected_plan = _make_plan(topic.id)
    factory = _FakeSessionFactory({topic.id: topic})

    def _mutate_stage() -> None:
        topic.stage = TaskStage.SEARCHING.value
        topic.search_plan = {"external": True}

    planner = _RecordingPlanner(
        factory,
        result_plan=expected_plan,
        on_generate=_mutate_stage,
    )

    processed = await process_next_planning_topic(factory, planner)  # type: ignore[arg-type]

    assert processed is True
    assert len(factory.sessions) == 2
    assert factory.sessions[1].committed is False
    assert topic.stage == TaskStage.SEARCHING.value
    assert topic.search_plan == {"external": True}


async def test_run_worker_loop_stops_cleanly_on_stop_event() -> None:
    factory = _FakeSessionFactory({})
    planner = _RecordingPlanner(factory)
    stop_event = asyncio.Event()

    async def _trigger_stop() -> None:
        await asyncio.sleep(0.02)
        stop_event.set()

    stopper = asyncio.create_task(_trigger_stop())
    await asyncio.wait_for(
        run_worker_loop(
            factory,  # type: ignore[arg-type]
            planner,  # type: ignore[arg-type]
            poll_interval=5.0,
            stop_event=stop_event,
        ),
        timeout=1.0,
    )
    await stopper

    assert len(factory.sessions) >= 1
    assert all(session.closed for session in factory.sessions)


async def test_run_worker_loop_survives_transient_error_and_stops_on_event() -> None:
    stop_event = asyncio.Event()
    calls = 0

    class _FlakyFactory:
        def __call__(self) -> _FakeSession:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("temporary db glitch")
            stop_event.set()
            return _FakeSession({})

    planner = _RecordingPlanner(_FakeSessionFactory({}))
    await asyncio.wait_for(
        run_worker_loop(
            _FlakyFactory(),  # type: ignore[arg-type]
            planner,  # type: ignore[arg-type]
            poll_interval=0.01,
            stop_event=stop_event,
        ),
        timeout=1.0,
    )

    assert calls >= 2


async def test_run_worker_loop_handles_cancellation_cleanly() -> None:
    factory = _FakeSessionFactory({})
    planner = _RecordingPlanner(factory)

    task = asyncio.create_task(
        run_worker_loop(
            factory,  # type: ignore[arg-type]
            planner,  # type: ignore[arg-type]
            poll_interval=5.0,
        )
    )
    await asyncio.sleep(0.02)
    task.cancel()

    await asyncio.wait_for(task, timeout=1.0)
