import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from common.db.models import MULTILINGUAL_FTS_EXPRESSION, ChunkModel, TopicPaperModel
from common.inference import InferenceClient
from sqlalchemy import Text, bindparam, func, literal_column, select, text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

_CANDIDATES_PER_SEARCH = 20
_MAX_FTS_TOKENS = 16
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_DIGIT_RE = re.compile(r"\d")


@dataclass(frozen=True, slots=True)
class CorpusSearchResult:
    chunk_id: UUID
    paper_id: UUID
    content: str
    section: str
    page: int | None


def _build_search_terms(query: str) -> Any:
    query_param = bindparam("search_query", query, type_=Text())
    terms: Any = (
        func.plainto_tsquery(literal_column("'russian'"), query_param)
        .op("||")(func.plainto_tsquery(literal_column("'english'"), query_param))
        .op("||")(func.plainto_tsquery(literal_column("'simple'"), query_param))
    )
    tokens = list(dict.fromkeys(_TOKEN_RE.findall(query)))[:_MAX_FTS_TOKENS]
    if len(tokens) <= 1:
        return terms

    # Add per-token OR terms routed by script so natural-language questions still yield
    # lexical candidates while PostgreSQL stopwords remain filtered out.
    for idx, token in enumerate(tokens):
        if len(token) < 2 and not _DIGIT_RE.search(token):
            continue
        token_param = bindparam(f"fts_tok_{idx}", token, type_=Text())
        if _DIGIT_RE.search(token):
            terms = terms.op("||")(func.plainto_tsquery(literal_column("'simple'"), token_param))
        elif _CYRILLIC_RE.search(token):
            terms = terms.op("||")(func.plainto_tsquery(literal_column("'russian'"), token_param))
        elif _LATIN_RE.search(token):
            terms = terms.op("||")(func.plainto_tsquery(literal_column("'english'"), token_param))
    return terms


async def _enable_hnsw_iterative_scan(session: AsyncSession) -> None:
    try:
        async with session.begin_nested():
            await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    except DBAPIError:
        pass


async def search_corpus(
    session: AsyncSession,
    inference: InferenceClient,
    *,
    topic_id: UUID,
    query: str,
    top_k: int = 5,
) -> list[CorpusSearchResult]:
    query = query.strip()
    if not query:
        raise ValueError("Search query must not be blank")
    if not 1 <= top_k <= _CANDIDATES_PER_SEARCH:
        raise ValueError(f"top_k must be between 1 and {_CANDIDATES_PER_SEARCH}")

    candidates = await find_corpus_candidates(session, inference, topic_id=topic_id, query=query)
    return await rerank_candidates(inference, query, candidates, top_k=top_k)


async def find_corpus_candidates(
    session: AsyncSession, inference: InferenceClient, *, topic_id: UUID, query: str
) -> list[CorpusSearchResult]:
    in_topic = (
        select(TopicPaperModel.paper_id)
        .where(
            TopicPaperModel.topic_id == topic_id, TopicPaperModel.paper_id == ChunkModel.paper_id
        )
        .exists()
    )
    if not await session.scalar(select(select(ChunkModel.id).where(in_topic).exists())):
        return []

    candidates = (
        select(ChunkModel)
        .options(defer(ChunkModel.embedding))
        .where(in_topic)
        .limit(_CANDIDATES_PER_SEARCH)
    )
    search_vector = literal_column(MULTILINGUAL_FTS_EXPRESSION, type_=TSVECTOR())
    search_terms = _build_search_terms(query)
    lexical = await session.scalars(
        candidates.where(search_vector.bool_op("@@")(search_terms)).order_by(
            func.ts_rank_cd(search_vector, search_terms).desc(), ChunkModel.id
        )
    )

    (embedding,) = await inference.embed_queries([query])
    await _enable_hnsw_iterative_scan(session)
    semantic = await session.scalars(
        candidates.where(ChunkModel.embedding.is_not(None)).order_by(
            ChunkModel.embedding.cosine_distance(embedding)
        )
    )
    chunks_by_id = {chunk.id: chunk for chunk in [*lexical, *semantic]}
    return [
        CorpusSearchResult(chunk.id, chunk.paper_id, chunk.content, chunk.section, chunk.page)
        for chunk in chunks_by_id.values()
    ]


async def rerank_candidates(
    inference: InferenceClient, query: str, candidates: list[CorpusSearchResult], *, top_k: int
) -> list[CorpusSearchResult]:
    if not candidates:
        return []

    ranked = await inference.rerank(query, [chunk.content for chunk in candidates], top_n=top_k)
    return [candidates[result.index] for result in ranked[:top_k]]
