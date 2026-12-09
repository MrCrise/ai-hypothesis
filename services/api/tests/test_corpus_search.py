import os
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from api.services.corpus_search import search_corpus
from common.db.models import Base, ChunkModel, PaperModel, TopicModel, TopicPaperModel
from common.inference import InferenceClient
from common.inference.schemas import RerankResult
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine


@pytest.fixture
async def search_session() -> AsyncIterator[AsyncSession]:
    url = os.getenv("CORPUS_SEARCH_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CORPUS_SEARCH_TEST_DATABASE_URL to run pgvector integration tests")

    engine = create_async_engine(url)
    schema = f"test_corpus_search_{uuid4().hex}"
    try:
        async with engine.connect() as connection, connection.begin() as transaction:
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await connection.execute(text(f"CREATE SCHEMA {schema}"))
            await connection.execute(text(f"SET LOCAL search_path TO {schema}, public"))
            await connection.run_sync(Base.metadata.create_all, checkfirst=False)
            async with AsyncSession(bind=connection) as session:
                yield session
            await transaction.rollback()
    finally:
        await engine.dispose()


@pytest.mark.parametrize(("query", "top_k"), [(" ", 5), ("steel", 0), ("steel", 21)])
async def test_search_rejects_invalid_input(query: str, top_k: int) -> None:
    session = AsyncMock(spec=AsyncSession)
    inference = AsyncMock(spec=InferenceClient)
    with pytest.raises(ValueError):
        await search_corpus(session, inference, topic_id=uuid4(), query=query, top_k=top_k)
    session.scalar.assert_not_awaited()
    inference.embed_queries.assert_not_awaited()


async def test_hybrid_search_scopes_candidates_and_preserves_reranking(
    search_session: AsyncSession,
) -> None:
    topic_id, other_topic_id = uuid4(), uuid4()
    paper_id, other_paper_id = uuid4(), uuid4()
    query = "09Г2С"
    near = [1.0, 0.0] + [0.0] * 1022
    medium = [0.0, 1.0] + [0.0] * 1022
    far = [-1.0, 0.0] + [0.0] * 1022
    lexical = ChunkModel(
        id=uuid4(),
        paper_id=paper_id,
        content="Марка 09Г2С",
        section="Методы",
        page=4,
        embedding=far,
    )
    semantic = ChunkModel(
        id=uuid4(),
        paper_id=paper_id,
        content="Low-alloy steel properties",
        embedding=near,
    )
    shared = ChunkModel(
        paper_id=paper_id,
        content="Образец 09Г2С",
        embedding=near,
    )
    foreign = ChunkModel(
        paper_id=other_paper_id,
        content="09Г2С в другой теме",
        embedding=near,
    )
    search_session.add_all(
        [TopicModel(id=topic_id, query=query), TopicModel(id=other_topic_id, query=query)]
    )
    search_session.add_all(
        [
            PaperModel(id=id_, title="Test", source="test", access_status="full_text")
            for id_ in (paper_id, other_paper_id)
        ]
    )
    await search_session.flush()
    search_session.add_all(
        [
            TopicPaperModel(topic_id=topic_id, paper_id=paper_id),
            TopicPaperModel(topic_id=other_topic_id, paper_id=other_paper_id),
            lexical,
            semantic,
            shared,
            foreign,
            *[
                ChunkModel(paper_id=paper_id, content=f"Filler {i}", embedding=medium)
                for i in range(18)
            ],
        ]
    )
    await search_session.flush()

    inference = AsyncMock(spec=InferenceClient)
    inference.embed_queries.return_value = [near]

    async def rerank(query: str, documents: list[str], *, top_n: int) -> list[RerankResult]:
        assert query == "09Г2С"
        assert top_n == 2
        assert len(documents) == 21
        assert documents.count(shared.content) == 1
        assert foreign.content not in documents
        return [
            RerankResult(index=documents.index(semantic.content), relevance_score=0.9),
            RerankResult(index=documents.index(lexical.content), relevance_score=0.8),
        ]

    inference.rerank.side_effect = rerank
    results = await search_corpus(
        search_session, inference, topic_id=topic_id, query=query, top_k=2
    )
    assert [result.chunk_id for result in results] == [semantic.id, lexical.id]
    assert (results[1].paper_id, results[1].content, results[1].section, results[1].page) == (
        paper_id,
        lexical.content,
        "Методы",
        4,
    )

    inference.reset_mock()
    empty_topic = TopicModel(id=uuid4(), query=query)
    search_session.add(empty_topic)
    await search_session.flush()
    assert (
        await search_corpus(search_session, inference, topic_id=empty_topic.id, query=query) == []
    )
    inference.embed_queries.assert_not_awaited()
    inference.rerank.assert_not_awaited()

    inference.rerank.side_effect = TimeoutError("Reranker unavailable")
    with pytest.raises(TimeoutError, match="Reranker unavailable"):
        await search_corpus(search_session, inference, topic_id=topic_id, query=query)
    inference.rerank.reset_mock()
    inference.embed_queries.side_effect = TimeoutError("Embeddings unavailable")
    with pytest.raises(TimeoutError, match="Embeddings unavailable"):
        await search_corpus(search_session, inference, topic_id=topic_id, query=query)
    inference.rerank.assert_not_awaited()
