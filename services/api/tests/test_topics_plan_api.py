from collections.abc import AsyncIterator
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from api.main import app
from common.db.models import DEFAULT_RANKING_WEIGHTS, TopicModel
from common.db.session import get_db_session
from common.schemas.topic import (
    SearchPlan,
    SearchQueryItem,
    SteelGradeMapping,
    SteelGradeSource,
    SubQuestionAspect,
    SubQuestionPlan,
    TaskStage,
)
from httpx import ASGITransport, AsyncClient


def _make_sub_question() -> SubQuestionPlan:
    return SubQuestionPlan(
        sub_question="Влияние режимов охлаждения на трещинообразование стали 09Г2С",
        aspect=SubQuestionAspect.PROCESS_STAGE,
        search_queries=[
            SearchQueryItem(
                query="09G2S continuous casting cooling cracking",
                language="en",
            ),
            SearchQueryItem(
                query="09Г2С непрерывная разливка охлаждение трещины",
                language="ru",
            ),
        ],
    )


def _make_populated_plan(
    topic_id: UUID,
    *,
    approved: bool = False,
    error: str | None = None,
) -> SearchPlan:
    return SearchPlan(
        topic_id=topic_id,
        sub_questions=[_make_sub_question()],
        steel_grade_mappings=[
            SteelGradeMapping(
                gost_grade="09Г2С",
                analogues=["ASTM A516 Gr.70", "EN S355J2"],
                source=SteelGradeSource.DICTIONARY,
                notes="Низколегированная конструкционная сталь",
            )
        ],
        approved=approved,
        error=error,
        generated_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
    )


@pytest.fixture
async def async_client() -> AsyncIterator[tuple[AsyncClient, AsyncMock]]:
    fake_session = AsyncMock()
    fake_session.commit = AsyncMock()
    fake_session.refresh = AsyncMock()

    async def override_db() -> AsyncIterator[AsyncMock]:
        yield fake_session

    app.dependency_overrides[get_db_session] = override_db
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, fake_session
    finally:
        app.dependency_overrides.clear()


async def test_get_plan_topic_not_found(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    fake_session.get.return_value = None

    response = await client.get(f"/api/v1/topics/{uuid4()}/plan")

    assert response.status_code == 404
    assert "Topic not found" in response.json()["detail"]


async def test_get_plan_empty_in_planning_stage(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    topic_id = uuid4()
    fake_session.get.return_value = TopicModel(
        id=topic_id,
        query="Непрерывная разливка стали 09Г2С",
        stage=TaskStage.PLANNING.value,
        search_plan={},
        created_at=datetime.now(UTC),
    )

    response = await client.get(f"/api/v1/topics/{topic_id}/plan")

    assert response.status_code == 200
    assert response.json() == {
        "topic_id": str(topic_id),
        "sub_questions": [],
        "steel_grade_mappings": [],
        "approved": False,
        "error": None,
        "generated_at": None,
    }


async def test_get_plan_populated_with_mappings_and_error(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    topic_id = uuid4()
    plan = _make_populated_plan(topic_id, approved=False, error="LLM fallback warning")
    fake_session.get.return_value = TopicModel(
        id=topic_id,
        query="Непрерывная разливка стали 09Г2С",
        stage=TaskStage.AWAITING_PLAN_APPROVAL.value,
        search_plan=plan.model_dump(mode="json"),
        created_at=datetime.now(UTC),
    )

    response = await client.get(f"/api/v1/topics/{topic_id}/plan")

    assert response.status_code == 200
    body = response.json()
    assert body["topic_id"] == str(topic_id)
    assert body["approved"] is False
    assert body["error"] == "LLM fallback warning"
    assert len(body["sub_questions"]) == 1
    assert body["sub_questions"][0]["aspect"] == "process_stage"
    assert len(body["sub_questions"][0]["search_queries"]) == 2
    assert len(body["steel_grade_mappings"]) == 1
    assert body["steel_grade_mappings"][0]["gost_grade"] == "09Г2С"
    assert body["steel_grade_mappings"][0]["source"] == "dictionary"


async def test_put_plan_topic_not_found(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    fake_session.get.return_value = None
    topic_id = uuid4()
    plan = _make_populated_plan(topic_id, approved=True)

    response = await client.put(
        f"/api/v1/topics/{topic_id}/plan",
        json=plan.model_dump(mode="json"),
    )

    assert response.status_code == 404
    assert "Topic not found" in response.json()["detail"]
    fake_session.commit.assert_not_awaited()


async def test_put_plan_mismatched_topic_id_returns_422(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    path_topic_id = uuid4()
    other_topic_id = uuid4()
    fake_session.get.return_value = TopicModel(
        id=path_topic_id,
        query="Сталь 09Г2С",
        stage=TaskStage.AWAITING_PLAN_APPROVAL.value,
        search_plan={},
        created_at=datetime.now(UTC),
    )
    plan = _make_populated_plan(other_topic_id, approved=False)

    response = await client.put(
        f"/api/v1/topics/{path_topic_id}/plan",
        json=plan.model_dump(mode="json"),
    )

    assert response.status_code == 422
    assert "topic_id" in response.json()["detail"]
    fake_session.commit.assert_not_awaited()


async def test_put_plan_approve_empty_sub_questions_returns_422(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    topic_id = uuid4()
    topic = TopicModel(
        id=topic_id,
        query="Сталь 09Г2С",
        stage=TaskStage.AWAITING_PLAN_APPROVAL.value,
        search_plan={},
        created_at=datetime.now(UTC),
    )
    fake_session.get.return_value = topic
    empty_approved_plan = SearchPlan(topic_id=topic_id, sub_questions=[], approved=True)

    response = await client.put(
        f"/api/v1/topics/{topic_id}/plan",
        json=empty_approved_plan.model_dump(mode="json"),
    )

    assert response.status_code == 422
    assert "empty search plan" in response.json()["detail"].lower()
    assert topic.stage == TaskStage.AWAITING_PLAN_APPROVAL.value
    fake_session.commit.assert_not_awaited()


async def test_put_plan_unapproved_edits_keep_stage_unchanged(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    topic_id = uuid4()
    topic = TopicModel(
        id=topic_id,
        query="Сталь 09Г2С",
        stage=TaskStage.AWAITING_PLAN_APPROVAL.value,
        search_plan={},
        created_at=datetime.now(UTC),
    )
    fake_session.get.return_value = topic
    edited_plan = _make_populated_plan(topic_id, approved=False)

    response = await client.put(
        f"/api/v1/topics/{topic_id}/plan",
        json=edited_plan.model_dump(mode="json"),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["topic_id"] == str(topic_id)
    assert body["approved"] is False
    assert topic.stage == TaskStage.AWAITING_PLAN_APPROVAL.value
    assert topic.search_plan == edited_plan.model_dump(mode="json")
    fake_session.commit.assert_awaited_once()


async def test_put_plan_approved_non_empty_transitions_to_searching(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    topic_id = uuid4()
    topic = TopicModel(
        id=topic_id,
        query="Сталь 09Г2С",
        stage=TaskStage.AWAITING_PLAN_APPROVAL.value,
        search_plan={},
        created_at=datetime.now(UTC),
    )
    fake_session.get.return_value = topic
    approved_plan = _make_populated_plan(topic_id, approved=True)

    response = await client.put(
        f"/api/v1/topics/{topic_id}/plan",
        json=approved_plan.model_dump(mode="json"),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["approved"] is True
    assert topic.stage == TaskStage.SEARCHING.value
    assert topic.search_plan == approved_plan.model_dump(mode="json")
    fake_session.commit.assert_awaited_once()


async def test_regenerate_plan_topic_not_found(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    fake_session.get.return_value = None

    response = await client.post(f"/api/v1/topics/{uuid4()}/plan/regenerate")

    assert response.status_code == 404
    assert "Topic not found" in response.json()["detail"]
    fake_session.commit.assert_not_awaited()


async def test_regenerate_plan_clears_plan_and_resets_stage(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    topic_id = uuid4()
    created_at = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    existing_plan = _make_populated_plan(topic_id, approved=True)
    topic = TopicModel(
        id=topic_id,
        query="Водородное охрупчивание стали 09Г2С",
        stage=TaskStage.FAILED.value,
        search_plan=existing_plan.model_dump(mode="json"),
        created_at=created_at,
        year_from=2020,
        year_to=2026,
        languages=["ru", "en"],
        publication_types=["journal-article"],
        found_raw_count=0,
        ranking_weights=dict(DEFAULT_RANKING_WEIGHTS),
    )
    fake_session.get.return_value = topic

    response = await client.post(f"/api/v1/topics/{topic_id}/plan/regenerate")

    assert response.status_code == 200
    body = response.json()
    assert body["topic_id"] == str(topic_id)
    assert body["query"] == "Водородное охрупчивание стали 09Г2С"
    assert body["stage"] == TaskStage.PLANNING.value
    assert body["year_from"] == 2020
    assert body["year_to"] == 2026
    assert body["languages"] == ["ru", "en"]
    assert body["publication_types"] == ["journal-article"]
    assert topic.search_plan == {}
    assert topic.stage == TaskStage.PLANNING.value
    fake_session.commit.assert_awaited_once()
    fake_session.refresh.assert_awaited_once_with(topic)


async def test_regenerate_plan_rejects_completed_or_searching_topic_with_409(
    async_client: tuple[AsyncClient, AsyncMock],
) -> None:
    client, fake_session = async_client
    for blocked_stage in (TaskStage.SEARCHING, TaskStage.COMPLETED):
        topic_id = uuid4()
        topic = TopicModel(
            id=topic_id,
            query="Сталь 09Г2С",
            stage=blocked_stage.value,
            search_plan=_make_populated_plan(topic_id, approved=True).model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )
        fake_session.get.return_value = topic

        response = await client.post(f"/api/v1/topics/{topic_id}/plan/regenerate")

        assert response.status_code == 409
        assert topic.stage == blocked_stage.value
        fake_session.commit.assert_not_awaited()
