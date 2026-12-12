import logging
from uuid import UUID

from common.db.models import (
    DEFAULT_RANKING_WEIGHTS,
    ChunkModel,
    PaperModel,
    TopicModel,
    TopicOverviewModel,
    TopicPaperModel,
)
from common.db.session import get_db_session
from common.schemas.topic import (
    SearchPlan,
    TaskStage,
    TopicChunkResponse,
    TopicCreateRequest,
    TopicOverviewSchema,
    TopicStatusResponse,
)
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/topics", tags=["topics"])


_LEGACY_STAGE_MAP: dict[str, TaskStage] = {
    "analysis": TaskStage.OVERVIEW,
}


def _parse_task_stage(raw_stage: str) -> TaskStage:
    try:
        return TaskStage(raw_stage)
    except ValueError:
        mapped = _LEGACY_STAGE_MAP.get(raw_stage, TaskStage.FAILED)
        logger.warning("Mapping legacy or unknown topic stage %r to %s", raw_stage, mapped.value)
        return mapped


def _parse_search_plan(topic: TopicModel) -> SearchPlan | None:
    if not topic.search_plan:
        return None
    try:
        return SearchPlan.model_validate(topic.search_plan)
    except ValidationError:
        logger.warning("Topic %s has invalid stored search_plan payload", topic.id)
        return None


def _topic_to_response(topic: TopicModel) -> TopicStatusResponse:
    return TopicStatusResponse(
        topic_id=topic.id,
        query=topic.query,
        stage=_parse_task_stage(topic.stage),
        search_plan=_parse_search_plan(topic),
        execution_error=topic.execution_error,
        created_at=topic.created_at,
        year_from=topic.year_from,
        year_to=topic.year_to,
        languages=list(topic.languages) if topic.languages is not None else ["ru", "en"],
        publication_types=(
            list(topic.publication_types) if topic.publication_types is not None else []
        ),
        found_raw_count=topic.found_raw_count or 0,
        ranking_weights=(
            dict(topic.ranking_weights)
            if topic.ranking_weights is not None
            else dict(DEFAULT_RANKING_WEIGHTS)
        ),
    )


@router.post("", response_model=TopicStatusResponse, status_code=status.HTTP_201_CREATED)
async def create_topic(
    req: TopicCreateRequest,
    session: AsyncSession = Depends(get_db_session),
) -> TopicStatusResponse:
    topic = TopicModel(
        query=req.query,
        stage=TaskStage.PLANNING.value,
        search_plan={},
        year_from=req.year_from,
        year_to=req.year_to,
        languages=list(req.languages),
        publication_types=list(req.publication_types),
        found_raw_count=0,
        ranking_weights=(
            dict(req.ranking_weights)
            if req.ranking_weights is not None
            else dict(DEFAULT_RANKING_WEIGHTS)
        ),
    )
    session.add(topic)
    await session.commit()
    await session.refresh(topic)
    return _topic_to_response(topic)


@router.get("/{topic_id}/chunks/{chunk_id}", response_model=TopicChunkResponse)
async def get_topic_chunk(
    topic_id: UUID, chunk_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> TopicChunkResponse:
    result = await session.execute(
        select(
            ChunkModel.id.label("chunk_id"),
            ChunkModel.paper_id,
            PaperModel.title,
            ChunkModel.section,
            ChunkModel.page,
            ChunkModel.content,
        )
        .join(PaperModel, PaperModel.id == ChunkModel.paper_id)
        .join(TopicPaperModel, TopicPaperModel.paper_id == ChunkModel.paper_id)
        .where(TopicPaperModel.topic_id == topic_id, ChunkModel.id == chunk_id)
    )
    chunk = result.mappings().one_or_none()
    if chunk is None:
        raise HTTPException(404, "Chunk not found")
    return TopicChunkResponse.model_validate(chunk)


@router.get("", response_model=list[TopicStatusResponse])
async def list_topics(
    session: AsyncSession = Depends(get_db_session),
) -> list[TopicStatusResponse]:
    result = await session.execute(select(TopicModel).order_by(TopicModel.created_at.desc()))
    topics = result.scalars().all()
    return [_topic_to_response(t) for t in topics]


@router.get("/{topic_id}", response_model=TopicStatusResponse)
async def get_topic(
    topic_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> TopicStatusResponse:
    topic = await session.get(TopicModel, topic_id)
    if not topic:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    return _topic_to_response(topic)


@router.get("/{topic_id}/plan", response_model=SearchPlan)
async def get_search_plan(
    topic_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> SearchPlan:
    topic = await session.get(TopicModel, topic_id)
    if not topic:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    if not topic.search_plan:
        return SearchPlan(topic_id=topic.id, sub_questions=[], approved=False)
    return SearchPlan.model_validate(topic.search_plan)


@router.put("/{topic_id}/plan", response_model=SearchPlan)
async def update_search_plan(
    topic_id: UUID,
    plan: SearchPlan,
    session: AsyncSession = Depends(get_db_session),
) -> SearchPlan:
    topic = await session.get(TopicModel, topic_id, with_for_update=True)
    if not topic:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    if plan.topic_id != topic_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Plan topic_id does not match path topic_id",
        )
    if plan.approved and (
        not plan.sub_questions
        or not any(item.query.strip() for sub in plan.sub_questions for item in sub.search_queries)
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Cannot approve an empty search plan",
        )
    if topic.stage not in {TaskStage.PLANNING, TaskStage.AWAITING_PLAN_APPROVAL}:
        if plan.approved and topic.search_plan == plan.model_dump(mode="json"):
            return plan
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This plan is no longer editable",
        )
    topic.lease_owner = None
    topic.lease_until = None
    topic.stage = (
        TaskStage.SEARCHING.value if plan.approved else TaskStage.AWAITING_PLAN_APPROVAL.value
    )
    topic.search_plan = plan.model_dump(mode="json")
    await session.commit()
    return plan


@router.post("/{topic_id}/plan/regenerate", response_model=TopicStatusResponse)
async def regenerate_search_plan(
    topic_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> TopicStatusResponse:
    topic = await session.get(TopicModel, topic_id, with_for_update=True)
    if not topic:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    if topic.stage not in {
        TaskStage.PLANNING,
        TaskStage.AWAITING_PLAN_APPROVAL,
        TaskStage.FAILED,
    }:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot regenerate search plan after execution has progressed",
        )
    topic.lease_owner = None
    topic.lease_until = None
    topic.execution_error = None
    topic.search_plan = {}
    topic.stage = TaskStage.PLANNING.value
    await session.commit()
    await session.refresh(topic)
    return _topic_to_response(topic)


@router.post("/{topic_id}/retry", response_model=TopicStatusResponse)
async def retry_topic(
    topic_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> TopicStatusResponse:
    topic = await session.get(TopicModel, topic_id, with_for_update=True)
    if topic is None:
        raise HTTPException(404, "Topic not found")
    checkpoint = dict(topic.execution_data or {})
    stage = checkpoint.pop("retry_stage", None)
    if topic.stage != TaskStage.FAILED or stage not in {
        TaskStage.PLANNING,
        TaskStage.SEARCHING,
        TaskStage.FILTERING,
        TaskStage.INGESTING,
        TaskStage.OVERVIEW,
        TaskStage.HYPOTHESES,
        TaskStage.NOVELTY_CHECK,
        TaskStage.RANKING,
    }:
        raise HTTPException(409, "Topic has no retryable failure")
    topic.lease_owner = None
    topic.lease_until = None
    topic.stage, topic.execution_data, topic.execution_error = stage, checkpoint, None
    await session.commit()
    return _topic_to_response(topic)


@router.get("/{topic_id}/overview", response_model=TopicOverviewSchema)
async def get_topic_overview(
    topic_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> TopicOverviewSchema:
    overview = await session.scalar(
        select(TopicOverviewModel).where(TopicOverviewModel.topic_id == topic_id)
    )
    if overview is None:
        if await session.get(TopicModel, topic_id) is None:
            raise HTTPException(404, "Topic not found")
        raise HTTPException(409, "Overview is not available yet")
    return TopicOverviewSchema(
        overview_id=overview.id,
        topic_id=topic_id,
        summary=overview.summary,
        subtopics=overview.subtopics,
        established_findings=overview.established_findings,
        contradictions=overview.contradictions,
        created_at=overview.created_at,
        updated_at=overview.updated_at,
    )
