from uuid import UUID

from common.db.models import TopicModel
from common.db.session import get_db_session
from common.db.topic_results import topic_hypotheses
from common.schemas.hypothesis import HypothesisSchema
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/topics/{topic_id}/hypotheses", tags=["hypotheses"])


@router.get("", response_model=list[HypothesisSchema])
async def list_hypotheses(
    topic_id: UUID, session: AsyncSession = Depends(get_db_session)
) -> list[HypothesisSchema]:
    if await session.get(TopicModel, topic_id) is None:
        raise HTTPException(404, "Topic not found")
    return await topic_hypotheses(session, topic_id)
