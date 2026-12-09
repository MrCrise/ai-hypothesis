from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from common.db.models import ChunkModel, HypothesisModel, TopicPaperModel
from common.schemas.hypothesis import HypothesisSchema


async def topic_hypotheses(session: AsyncSession, topic_id: UUID) -> list[HypothesisSchema]:
    rows = (
        await session.scalars(
            select(HypothesisModel)
            .where(HypothesisModel.topic_id == topic_id)
            .order_by(HypothesisModel.rank_score.desc(), HypothesisModel.id)
        )
    ).all()
    candidates = []
    for row in rows:
        try:
            item = HypothesisSchema.model_validate(row.payload)
        except ValidationError:
            continue
        if item.topic_id == topic_id and item.hypothesis_id == row.id:
            candidates.append(item)
    ids = {claim.citation.chunk_id for h in candidates for claim in h.supporting_claims}
    if not ids:
        return []
    evidence = {
        chunk_id: (paper_id, content)
        for chunk_id, paper_id, content in await session.execute(
            select(ChunkModel.id, ChunkModel.paper_id, ChunkModel.content)
            .join(TopicPaperModel, TopicPaperModel.paper_id == ChunkModel.paper_id)
            .where(TopicPaperModel.topic_id == topic_id, ChunkModel.id.in_(ids))
        )
    }
    return [
        h
        for h in candidates
        if all(
            c.chunk_id in evidence
            and evidence[c.chunk_id][0] == c.paper_id
            and c.quote in evidence[c.chunk_id][1]
            for c in (claim.citation for claim in h.supporting_claims)
        )
    ]
