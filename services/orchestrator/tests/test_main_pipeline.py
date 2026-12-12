from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from common.db.models import TopicModel
from common.inference import InferenceClient
from common.schemas.topic import (
    SearchPlan,
    SearchQueryItem,
    SteelGradeMapping,
    SteelGradeSource,
    SubQuestionAspect,
    SubQuestionPlan,
    TaskStage,
)
from orchestrator.graphs.main_pipeline import (
    TopicPipeline,
    Transition,
    build_pipeline_graph,
    queries,
)
from orchestrator.planning.agent import SearchPlanAgent


class FakePlannerAgent:
    """Stub SearchPlanAgent recording generate() calls."""

    def __init__(self, plan: SearchPlan) -> None:
        self.plan = plan
        self.calls: list[dict[str, Any]] = []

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
        return self.plan


def _sample_plan(topic_id: UUID, *, approved: bool = False) -> SearchPlan:
    return SearchPlan(
        topic_id=topic_id,
        sub_questions=[
            SubQuestionPlan(
                sub_question=f"Sub-question {i + 1}",
                aspect=SubQuestionAspect.PROCESS_STAGE,
                search_queries=[
                    SearchQueryItem(query=f"query en {i + 1}", language="en"),
                    SearchQueryItem(query=f"запрос ru {i + 1}", language="ru"),
                ],
            )
            for i in range(3)
        ],
        steel_grade_mappings=[
            SteelGradeMapping(
                gost_grade="09Г2С",
                analogues=["ASTM A516 Grade 70", "EN S355J2"],
                source=SteelGradeSource.DICTIONARY,
            )
        ],
        approved=approved,
        error=None,
        generated_at=datetime.now(UTC),
    )


async def test_topic_pipeline_planning_uses_injected_search_plan_agent() -> None:
    topic_id = uuid4()
    expected_plan = _sample_plan(topic_id)
    fake_agent = FakePlannerAgent(expected_plan)
    topic = TopicModel(
        id=topic_id,
        query="Непрерывная разливка стали 09Г2С",
        stage=TaskStage.PLANNING.value,
        search_plan={},
        languages=["ru", "en"],
        year_from=2020,
        year_to=2025,
        publication_types=["journal-article"],
    )

    pipeline = TopicPipeline(
        AsyncMock(),  # type: ignore[arg-type]
        AsyncMock(spec=InferenceClient),
        planner=fake_agent,  # type: ignore[arg-type]
    )
    graph = build_pipeline_graph(pipeline)
    result = await graph.ainvoke({"topic": topic})
    transition: Transition = result["result"]

    assert transition.stage == TaskStage.AWAITING_PLAN_APPROVAL.value
    assert transition.persist is not None
    assert fake_agent.calls == [
        {
            "topic_id": topic_id,
            "query": "Непрерывная разливка стали 09Г2С",
            "languages": ["ru", "en"],
            "year_from": 2020,
            "year_to": 2025,
            "publication_types": ["journal-article"],
        }
    ]

    await transition.persist(AsyncMock(), topic)
    assert topic.search_plan == expected_plan.model_dump(mode="json")


def test_topic_pipeline_creates_default_search_plan_agent() -> None:
    client = AsyncMock(spec=InferenceClient)
    pipeline = TopicPipeline(AsyncMock(), client)  # type: ignore[arg-type]
    assert isinstance(pipeline.planner, SearchPlanAgent)
    assert pipeline.planner.inference_client is client


def test_queries_extracts_and_deduplicates_typed_and_legacy_queries() -> None:
    topic_id = uuid4()
    plan = _sample_plan(topic_id, approved=True)
    topic = TopicModel(
        id=topic_id,
        query="Сталь 09Г2С",
        stage=TaskStage.SEARCHING.value,
        search_plan=plan.model_dump(mode="json"),
    )
    assert queries(topic) == [
        "query en 1",
        "запрос ru 1",
        "query en 2",
        "запрос ru 2",
        "query en 3",
        "запрос ru 3",
    ]

    legacy_topic = TopicModel(
        id=topic_id,
        query="Сталь 09Г2С",
        stage=TaskStage.SEARCHING.value,
        search_plan={
            "topic_id": str(topic_id),
            "sub_questions": [
                {
                    "sub_question": "Q",
                    "search_queries": ["argon stirring", "argon stirring", "продувка аргоном"],
                }
            ],
            "approved": True,
        },
    )
    assert queries(legacy_topic) == ["argon stirring", "продувка аргоном"]


def test_queries_rejects_unapproved_plan() -> None:
    topic_id = uuid4()
    topic = TopicModel(
        id=topic_id,
        query="Сталь 09Г2С",
        stage=TaskStage.SEARCHING.value,
        search_plan=_sample_plan(topic_id, approved=False).model_dump(mode="json"),
    )
    with pytest.raises(ValueError, match="approved plan"):
        queries(topic)
