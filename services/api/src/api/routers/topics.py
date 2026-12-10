from uuid import UUID

from common.db.models import DEFAULT_RANKING_WEIGHTS, TopicModel
from common.db.session import get_db_session
from common.schemas.topic import (
    SearchPlan,
    TaskStage,
    TopicCreateRequest,
    TopicStatusResponse,
)
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/topics", tags=["topics"])


def _topic_to_response(topic: TopicModel) -> TopicStatusResponse:
    return TopicStatusResponse(
        topic_id=topic.id,
        query=topic.query,
        stage=TaskStage(topic.stage),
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
    topic = await session.get(TopicModel, topic_id)
    if not topic:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    if plan.topic_id != topic_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Plan topic_id does not match path topic_id",
        )
    if plan.approved and len(plan.sub_questions) == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Cannot approve an empty search plan",
        )
    topic.search_plan = plan.model_dump(mode="json")
    if plan.approved:
        topic.stage = TaskStage.SEARCHING.value
    await session.commit()
    return plan


@router.post("/{topic_id}/plan/regenerate", response_model=TopicStatusResponse)
async def regenerate_search_plan(
    topic_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> TopicStatusResponse:
    topic = await session.get(TopicModel, topic_id)
    if not topic:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Topic not found")
    topic.search_plan = {}
    topic.stage = TaskStage.PLANNING.value
    await session.commit()
    await session.refresh(topic)
    return _topic_to_response(topic)
