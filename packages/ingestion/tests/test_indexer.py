from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from common.db.models import PaperModel
from common.schemas.parsed import (
    DocumentFormat,
    ParsedDocument,
    ParseMeta,
    Section,
    Table,
    TextBlock,
)
from ingestion.embedder import EmbeddingClient
from ingestion.indexer import index_paper_chunks, index_parsed_document


def _sample_doc() -> ParsedDocument:
    return ParsedDocument(
        title="Исследование коррозии стали 09Г2С",
        sections=[
            Section(index=0, title="Методика", level=1, path="Методика"),
            Section(
                index=1,
                title="Химический состав",
                level=2,
                path="Методика > Химический состав",
            ),
        ],
        blocks=[
            TextBlock(
                text="Образцы испытывались в камере солевого тумана.",
                section_index=0,
                page=1,
            ),
            TextBlock(
                text="Содержание серы не превышает 0.008 мас.%.",
                section_index=1,
                page=2,
            ),
        ],
        tables=[
            Table(
                caption="Таблица 1. Состав стали",
                section_index=1,
                page=2,
                n_rows=2,
                n_cols=2,
                markdown="| Элемент | % |\n| --- | --- |\n| Mn | 1.45 |",
            )
        ],
        references=["1. ГОСТ 19281-2014."],
        meta=ParseMeta(filename="corrosion.pdf", format=DocumentFormat.PDF),
    )


async def test_index_parsed_document_replaces_old_chunks_and_excludes_refs() -> None:
    paper = PaperModel(
        id=uuid4(),
        title="Исследование коррозии стали",
        access_status="full_text",
        source="manual_upload",
    )
    doc = _sample_doc()

    mock_session = AsyncMock()
    mock_session.add_all = MagicMock()

    mock_embedder = MagicMock(spec=EmbeddingClient)
    fake_vector = [0.03125] * 1024
    mock_embedder.get_embeddings = AsyncMock(return_value=[fake_vector, fake_vector, fake_vector])

    count = await index_parsed_document(mock_session, paper, doc, embedder=mock_embedder)
    assert count == 3
    assert mock_session.execute.call_count == 1
    assert mock_session.add_all.call_count == 1

    added = mock_session.add_all.call_args[0][0]
    assert len(added) == 3
    assert added[0].section == "Методика"
    assert added[1].section == "Методика > Химический состав"
    assert added[2].section == "Методика > Химический состав"
    assert all("ГОСТ 19281-2014" not in ch.content for ch in added)

    # Idempotent reindex
    mock_session.reset_mock()
    count_again = await index_parsed_document(mock_session, paper, doc, embedder=mock_embedder)
    assert count_again == 3
    assert mock_session.execute.call_count == 1
    assert mock_session.add_all.call_count == 1


async def test_index_paper_chunks_validates_dict() -> None:
    paper_id = uuid4()
    paper = PaperModel(
        id=paper_id,
        title="Тест",
        access_status="internal",
        source="manual_upload",
    )
    doc = _sample_doc()
    mock_session = AsyncMock()
    mock_session.get.return_value = paper
    mock_session.add_all = MagicMock()

    mock_embedder = MagicMock(spec=EmbeddingClient)
    fake_vector = [0.03125] * 1024
    mock_embedder.get_embeddings = AsyncMock(return_value=[fake_vector, fake_vector, fake_vector])

    count = await index_paper_chunks(
        mock_session,
        paper_id,
        doc.model_dump(mode="json"),
        embedder=mock_embedder,
    )
    assert count == 3


async def test_embedding_client_batches_normalizes_and_retries() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503)
        import json

        payload = json.loads(request.content)
        data = [
            {"index": idx, "embedding": [3.0, 4.0] + [0.0] * 1022}
            for idx, _ in enumerate(payload["input"])
        ]
        return httpx.Response(200, json={"data": data})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = EmbeddingClient(
            base_url="http://embedding-server:7997/v1",
            expected_dim=1024,
            client=http_client,
        )
        vecs = await client.get_embeddings(["a", "b", "c"], batch_size=2)

    assert len(vecs) == 3
    assert attempts == 3  # 1 failed + 2 succeeded batches
    assert pytest.approx(vecs[0][0], rel=1e-6) == 0.6
    assert pytest.approx(vecs[0][1], rel=1e-6) == 0.8


async def test_embedding_client_rejects_wrong_dimension() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0, 2.0]}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = EmbeddingClient(
            base_url="http://embedding-server:7997/v1",
            expected_dim=1024,
            client=http_client,
        )
        with pytest.raises(ValueError, match="Expected dim 1024"):
            await client.get_embeddings(["test"])
