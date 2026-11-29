import json
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from common.db.models import PaperModel
from common.inference import InferenceClient
from common.schemas.parsed import (
    DocumentFormat,
    ParsedDocument,
    ParseMeta,
    Section,
    Table,
    TextBlock,
)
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

    mock_client = MagicMock(spec=InferenceClient)
    fake_vector = [0.03125] * 1024
    mock_client.embed_documents = AsyncMock(return_value=[fake_vector, fake_vector, fake_vector])

    count = await index_parsed_document(mock_session, paper, doc, inference_client=mock_client)
    assert count == 3
    assert mock_session.execute.call_count == 1
    assert mock_session.add_all.call_count == 1
    mock_client.embed_documents.assert_awaited_once()

    added = mock_session.add_all.call_args[0][0]
    assert len(added) == 3
    assert added[0].section == "Методика"
    assert added[1].section == "Методика > Химический состав"
    assert added[2].section == "Методика > Химический состав"
    assert all("ГОСТ 19281-2014" not in ch.content for ch in added)

    # Idempotent reindex
    mock_session.reset_mock()
    count_again = await index_parsed_document(
        mock_session, paper, doc, inference_client=mock_client
    )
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

    mock_client = MagicMock(spec=InferenceClient)
    fake_vector = [0.03125] * 1024
    mock_client.embed_documents = AsyncMock(return_value=[fake_vector, fake_vector, fake_vector])

    count = await index_paper_chunks(
        mock_session,
        paper_id,
        doc.model_dump(mode="json"),
        inference_client=mock_client,
    )
    assert count == 3


async def test_index_parsed_document_uses_inference_client_v1_embeddings_and_retries() -> None:
    attempts = 0
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        seen_urls.append(str(request.url))
        if attempts == 1:
            return httpx.Response(503, text="Models loading")
        payload = json.loads(request.content)
        data = [
            {"index": idx, "embedding": [0.6, 0.8] + [0.0] * 1022, "object": "embedding"}
            for idx, _ in enumerate(payload["input"])
        ]
        return httpx.Response(
            200,
            json={"object": "list", "model": "Qwen/Qwen3-Embedding-0.6B", "data": data},
        )

    paper = PaperModel(
        id=uuid4(),
        title="Исследование коррозии стали",
        access_status="full_text",
        source="manual_upload",
    )
    doc = _sample_doc()
    mock_session = AsyncMock()
    mock_session.add_all = MagicMock()

    client = InferenceClient(ml_inference_base_url="http://ml-inference:8081")
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        count = await index_parsed_document(mock_session, paper, doc, inference_client=client)
    finally:
        await client.close()

    assert count == 3
    assert attempts == 2
    assert all(url == "http://ml-inference:8081/v1/embeddings" for url in seen_urls)


async def test_index_parsed_document_rejects_wrong_dimension() -> None:
    paper = PaperModel(
        id=uuid4(),
        title="Тест",
        access_status="full_text",
        source="manual_upload",
    )
    doc = _sample_doc()
    mock_session = AsyncMock()
    mock_session.add_all = MagicMock()

    mock_client = MagicMock(spec=InferenceClient)
    mock_client.embed_documents = AsyncMock(return_value=[[1.0, 2.0], [1.0, 2.0], [1.0, 2.0]])

    with pytest.raises(ValueError, match="Expected embedding dimension 1024"):
        await index_parsed_document(mock_session, paper, doc, inference_client=mock_client)
