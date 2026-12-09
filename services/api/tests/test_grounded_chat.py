import json
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
from api.main import app
from api.routers.chat import get_inference_client
from api.services.grounded_chat import AnswerDraft, Claim
from common.db.models import ChunkModel, PaperModel, TopicModel, TopicPaperModel
from common.inference import InferenceClient
from common.inference.client import (
    InferenceClientError,
    InferenceTimeoutError,
    TransientInferenceError,
)
from common.inference.schemas import RerankResult
from common.schemas.parsed import DocumentFormat, ParsedDocument, ParseMeta, TextBlock
from ingestion.indexer import index_parsed_document
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def test_chat_with_scoped_sources(sessions: async_sessionmaker[AsyncSession]) -> None:
    topic, other = uuid4(), uuid4()
    papers = [uuid4() for _ in range(3)]
    vector = [1.0] + [0.0] * 1023
    chunks = [
        ChunkModel(
            id=uuid4(),
            paper_id=paper,
            content=f"Методы. Образец {n} выдержал нагрузку.",
            page=n + 1,
            section="Испытания",
            embedding=vector,
        )
        for n, paper in enumerate(papers)
    ]
    client = AsyncMock(spec=InferenceClient)
    client.embed_queries.return_value = [vector]
    client.rerank.side_effect = lambda query, documents, **kw: [
        RerankResult(index=documents.index(c.content), relevance_score=1.0) for c in chunks[:2]
    ]
    async with sessions.begin() as db:
        db.add_all([TopicModel(id=t, query="сталь") for t in (topic, other)])
    app.dependency_overrides[get_inference_client] = lambda: client
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/"
        ) as api:

            async def ask(t=topic):
                return await api.post(
                    "chat", json={"topic_id": str(t), "question": "Каковы результаты испытаний?"}
                )

            assert (await ask(uuid4())).status_code == 404
            empty = await ask()
            assert empty.status_code == 200 and not empty.json()["has_answer_in_corpus"]
            client.embed_queries.assert_not_awaited()
            client.chat_structured.assert_not_awaited()
            async with sessions.begin() as db:
                db.add_all(
                    [
                        PaperModel(
                            id=p, title=f"Статья {i}", source="test", access_status="full_text"
                        )
                        for i, p in enumerate(papers)
                    ]
                )
                await db.flush()
                db.add_all(chunks)
                db.add_all(
                    [
                        TopicPaperModel(topic_id=topic if i < 2 else other, paper_id=p)
                        for i, p in enumerate(papers)
                    ]
                )
            claims = [
                Claim(statement=c.content, sentence_ids=[2 * (i + 1)]) for i, c in enumerate(chunks)
            ]
            client.chat_structured.return_value = AnswerDraft(has_answer=True, claims=claims[:2])
            response = await ask()
            assert response.status_code == 200
            body = response.json()
            assert body["has_answer_in_corpus"]
            assert body["answer"].splitlines() == [
                f"{c.content} [{i + 1}]" for i, c in enumerate(chunks[:2])
            ]
            for i, citation in enumerate(body["citations"]):
                assert citation == {
                    "chunk_id": str(chunks[i].id),
                    "paper_id": str(papers[i]),
                    "title": f"Статья {i}",
                    "section": "Испытания",
                    "page": i + 1,
                    "section_or_page": f"с. {i + 1}",
                    "quote": chunks[i].content.removeprefix("Методы. "),
                }
            assert len(body["citations"]) == 2
            for citation in body["citations"]:
                chunk_id = citation["chunk_id"]
                source = await api.get(f"topics/{topic}/chunks/{chunk_id}")
                assert source.status_code == 200
                document = source.json()
                for key in ("chunk_id", "paper_id", "title", "section", "page"):
                    assert citation[key] == document[key]
                assert citation["quote"] in document["content"]
                assert (await api.get(f"topics/{other}/chunks/{chunk_id}")).status_code == 404
            assert (await api.get(f"topics/{uuid4()}/chunks/{chunks[0].id}")).status_code == 404
            messages = client.chat_structured.await_args.args[0]
            sources = json.loads(messages[-1]["content"])["sources"]
            assert [entry["id"] for entry in sources] == [1, 2, 3, 4]
            assert all("Образец 2" not in entry["text"] for entry in sources)
            wrong_quote = Claim(statement="Факт", sentence_ids=[0])
            for draft_claims in ([], [claims[0], wrong_quote], [claims[0], claims[2]]):
                client.chat_structured.return_value = AnswerDraft(
                    has_answer=bool(draft_claims), claims=draft_claims
                )
                rejected = await ask()
                assert rejected.status_code == 200
                assert rejected.json() == empty.json()
            for error, status in (
                (InferenceClientError("private"), 502),
                (InferenceTimeoutError("private"), 504),
                (TransientInferenceError("private"), 503),
            ):
                client.chat_structured.side_effect = error
                failed = await ask()
                assert failed.status_code == status and "private" not in failed.text

            async def reindex(*args, **kwargs):
                document = ParsedDocument(
                    blocks=[TextBlock(text=chunks[1].content, page=chunks[1].page)],
                    meta=ParseMeta(filename="reindexed.pdf", format=DocumentFormat.PDF),
                )
                client.embed_documents.return_value = [vector]
                async with sessions.begin() as db:
                    paper = await db.get(PaperModel, papers[1])
                    assert paper is not None
                    assert await index_parsed_document(db, paper, document, client) == 1
                return AnswerDraft(has_answer=True, claims=claims[:2])

            client.chat_structured.side_effect = reindex
            assert (await ask()).json() == empty.json()
            assert (await api.get(f"topics/{topic}/chunks/{chunks[1].id}")).status_code == 404
            async with sessions() as db:
                replacement = await db.scalar(
                    select(ChunkModel.id).where(ChunkModel.paper_id == papers[1])
                )
            assert (await api.get(f"topics/{topic}/chunks/{replacement}")).status_code == 200
    finally:
        app.dependency_overrides.pop(get_inference_client)
