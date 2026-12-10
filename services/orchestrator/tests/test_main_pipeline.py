"""Unit tests for orchestrator main_pipeline plan_node and graph integration."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Self
from uuid import UUID, uuid4

import pytest
from common.schemas.topic import (
    SearchPlan,
    SearchQueryItem,
    SteelGradeMapping,
    SteelGradeSource,
    SubQuestionAspect,
    SubQuestionPlan,
)
from orchestrator.graphs import main_pipeline
from orchestrator.graphs.main_pipeline import PipelineState, build_pipeline_graph, plan_node
from orchestrator.planning.agent import SearchPlanValidationError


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


def _sample_plan(topic_id: UUID) -> SearchPlan:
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
        approved=False,
        error=None,
        generated_at=datetime.now(UTC),
    )


async def test_plan_node_with_injected_planner_agent() -> None:
    topic_id = uuid4()
    expected_plan = _sample_plan(topic_id)
    fake_agent = FakePlannerAgent(expected_plan)
    state: PipelineState = {
        "topic_id": str(topic_id),
        "query": "Непрерывная разливка стали 09Г2С",
        "languages": ["ru", "en"],
        "year_from": 2020,
        "year_to": 2025,
        "publication_types": ["journal-article"],
    }

    result = await plan_node(state, planner_agent=fake_agent)  # type: ignore[arg-type]

    assert len(fake_agent.calls) == 1
    assert fake_agent.calls[0] == {
        "topic_id": topic_id,
        "query": "Непрерывная разливка стали 09Г2С",
        "languages": ["ru", "en"],
        "year_from": 2020,
        "year_to": 2025,
        "publication_types": ["journal-article"],
    }
    assert result["search_plan"] == expected_plan.model_dump(mode="json")
    assert result["sub_questions"] == [
        sq.model_dump(mode="json") for sq in expected_plan.sub_questions
    ]


async def test_plan_node_creates_default_inference_client(monkeypatch: pytest.MonkeyPatch) -> None:
    topic_id = uuid4()
    expected_plan = _sample_plan(topic_id)
    lifecycle: dict[str, bool] = {"entered": False, "exited": False}

    class DummyInferenceClient:
        async def __aenter__(self) -> Self:
            lifecycle["entered"] = True
            return self

        async def __aexit__(self, *args: object) -> None:
            lifecycle["exited"] = True

    class DummyAgent:
        def __init__(self, client: DummyInferenceClient) -> None:
            self.client = client

        async def generate(self, **kwargs: Any) -> SearchPlan:
            assert lifecycle["entered"] is True
            assert lifecycle["exited"] is False
            return expected_plan

    monkeypatch.setattr(main_pipeline, "InferenceClient", DummyInferenceClient)
    monkeypatch.setattr(main_pipeline, "SearchPlanAgent", DummyAgent)

    result = await plan_node({"topic_id": str(topic_id), "query": "Test metallurgy query"})

    assert lifecycle == {"entered": True, "exited": True}
    assert len(result["sub_questions"]) == 3
    assert result["search_plan"]["topic_id"] == str(topic_id)


async def test_plan_node_missing_topic_id_raises() -> None:
    with pytest.raises(SearchPlanValidationError, match="topic_id"):
        await plan_node({"query": "Test query"})


async def test_build_pipeline_graph_executes_plan_node() -> None:
    topic_id = uuid4()
    expected_plan = _sample_plan(topic_id)
    fake_agent = FakePlannerAgent(expected_plan)

    graph = build_pipeline_graph(planner_agent=fake_agent).compile()  # type: ignore[arg-type]
    final_state = await graph.ainvoke(
        {
            "topic_id": str(topic_id),
            "query": "Непрерывная разливка стали 09Г2С",
            "languages": ["ru", "en"],
        }
    )

    assert len(fake_agent.calls) == 1
    assert final_state["search_plan"] == expected_plan.model_dump(mode="json")
    assert len(final_state["sub_questions"]) == 3
    assert final_state["papers_found"] == 0
    assert final_state["hypotheses"] == []
