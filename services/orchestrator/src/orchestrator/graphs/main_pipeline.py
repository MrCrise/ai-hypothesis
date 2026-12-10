"""Main LangGraph pipeline definition for metallurgy hypothesis generation."""

from __future__ import annotations

from typing import Any, TypedDict
from uuid import UUID

from common.inference.client import InferenceClient
from langgraph.graph import END, START, StateGraph

from orchestrator.planning.agent import SearchPlanAgent, SearchPlanValidationError


class PipelineState(TypedDict, total=False):
    topic_id: str
    query: str
    languages: list[str]
    year_from: int | None
    year_to: int | None
    publication_types: list[str]
    search_plan: dict[str, Any]
    sub_questions: list[dict[str, Any]]
    papers_found: int
    hypotheses: list[dict[str, Any]]


async def plan_node(
    state: PipelineState,
    *,
    planner_agent: SearchPlanAgent | None = None,
) -> dict[str, Any]:
    """Generate a structured search plan for the topic in PipelineState."""
    raw_topic_id = state.get("topic_id")
    if not raw_topic_id:
        raise SearchPlanValidationError("PipelineState is missing 'topic_id'")

    topic_id = raw_topic_id if isinstance(raw_topic_id, UUID) else UUID(str(raw_topic_id))
    query = state.get("query", "")
    languages = state.get("languages")
    year_from = state.get("year_from")
    year_to = state.get("year_to")
    publication_types = state.get("publication_types")

    if planner_agent is not None:
        plan = await planner_agent.generate(
            topic_id=topic_id,
            query=query,
            languages=languages,
            year_from=year_from,
            year_to=year_to,
            publication_types=publication_types,
        )
    else:
        async with InferenceClient() as client:
            agent = SearchPlanAgent(client)
            plan = await agent.generate(
                topic_id=topic_id,
                query=query,
                languages=languages,
                year_from=year_from,
                year_to=year_to,
                publication_types=publication_types,
            )

    return {
        "search_plan": plan.model_dump(mode="json"),
        "sub_questions": [sq.model_dump(mode="json") for sq in plan.sub_questions],
    }


async def search_filter_node(state: PipelineState) -> dict[str, Any]:
    return {"papers_found": 0}


async def ingest_node(state: PipelineState) -> dict[str, Any]:
    return {}


async def overview_gaps_node(state: PipelineState) -> dict[str, Any]:
    return {}


async def generate_hypotheses_node(state: PipelineState) -> dict[str, Any]:
    return {"hypotheses": []}


async def novelty_ranking_node(state: PipelineState) -> dict[str, Any]:
    return {}


def build_pipeline_graph(planner_agent: SearchPlanAgent | None = None) -> StateGraph[PipelineState]:
    """Build the main orchestrator LangGraph pipeline."""
    builder: StateGraph[PipelineState] = StateGraph(PipelineState)

    async def _plan_node(state: PipelineState) -> dict[str, Any]:
        return await plan_node(state, planner_agent=planner_agent)

    builder.add_node("plan", _plan_node)
    builder.add_node("search_filter", search_filter_node)
    builder.add_node("ingest", ingest_node)
    builder.add_node("overview_gaps", overview_gaps_node)
    builder.add_node("generate_hypotheses", generate_hypotheses_node)
    builder.add_node("novelty_ranking", novelty_ranking_node)

    builder.add_edge(START, "plan")
    builder.add_edge("plan", "search_filter")
    builder.add_edge("search_filter", "ingest")
    builder.add_edge("ingest", "overview_gaps")
    builder.add_edge("overview_gaps", "generate_hypotheses")
    builder.add_edge("generate_hypotheses", "novelty_ranking")
    builder.add_edge("novelty_ranking", END)
    return builder
