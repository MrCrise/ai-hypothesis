from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from api.main import app
from api.services.ingestion_pipeline import run_ingestion_pipeline
from common.db.models import DEFAULT_RANKING_WEIGHTS, PaperModel, TopicModel
from common.db.session import get_db_session
from common.schemas.parsed import DocumentFormat, ParsedDocument, ParseMeta, Section, TextBlock
from fastapi.testclient import TestClient


@pytest.fixture
def db_session_mock() -> Iterator[AsyncMock]:
    fake_session = AsyncMock()
    fake_session.add_all = MagicMock()
    fake_session.commit = AsyncMock()

    fake_topic = TopicModel(id=uuid4(), query="Исследование сталей")
    fake_session.get.return_value = fake_topic

    async def override_db() -> AsyncIterator[AsyncMock]:
        yield fake_session

    app.dependency_overrides[get_db_session] = override_db
    yield fake_session
    app.dependency_overrides.clear()


def test_upload_topic_not_found() -> None:
    fake_session = AsyncMock()
    fake_session.get.return_value = None

    async def override_db() -> AsyncIterator[AsyncMock]:
        yield fake_session

    app.dependency_overrides[get_db_session] = override_db
    try:
        client = TestClient(app)
        topic_id = uuid4()
        files = {"file": ("paper.pdf", b"%PDF-1.5 dummy", "application/pdf")}
        data = {"title": "Test Title", "is_internal": "true"}

        response = client.post(
            f"/api/v1/topics/{topic_id}/corpus/upload",
            files=files,
            data=data,
        )
        assert response.status_code == 404
        assert "Topic not found" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_upload_invalid_file_extension(db_session_mock: AsyncMock) -> None:
    client = TestClient(app)
    topic_id = uuid4()
    files = {"file": ("data.txt", b"plain text", "text/plain")}
    data = {"title": "Test Title", "is_internal": "true"}

    response = client.post(
        f"/api/v1/topics/{topic_id}/corpus/upload",
        files=files,
        data=data,
    )
    assert response.status_code == 400
    assert "Unsupported file format" in response.json()["detail"]


def test_upload_file_too_large(db_session_mock: AsyncMock) -> None:
    client = TestClient(app)
    topic_id = uuid4()
    huge_data = b"%PDF-1.5 " + b"0" * (51 * 1024 * 1024)
    files = {"file": ("paper.pdf", huge_data, "application/pdf")}
    data = {"title": "Huge Paper", "is_internal": "true"}

    response = client.post(
        f"/api/v1/topics/{topic_id}/corpus/upload",
        files=files,
        data=data,
    )
    assert response.status_code == 413
    assert "File exceeds maximum allowed size" in response.json()["detail"]


def test_upload_invalid_pdf_magic_bytes(db_session_mock: AsyncMock) -> None:
    client = TestClient(app)
    topic_id = uuid4()
    files = {"file": ("paper.pdf", b"Not a real pdf header", "application/pdf")}
    data = {"title": "Test Title", "is_internal": "true"}

    response = client.post(
        f"/api/v1/topics/{topic_id}/corpus/upload",
        files=files,
        data=data,
    )
    assert response.status_code == 400
    assert "Invalid PDF file format" in response.json()["detail"]


def test_upload_invalid_docx_magic_bytes(db_session_mock: AsyncMock) -> None:
    client = TestClient(app)
    topic_id = uuid4()
    files = {
        "file": (
            "doc.docx",
            b"Not a zip archive for docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    }
    data = {"title": "Test Title", "is_internal": "true"}

    response = client.post(
        f"/api/v1/topics/{topic_id}/corpus/upload",
        files=files,
        data=data,
    )
    assert response.status_code == 400
    assert "Invalid DOCX file format" in response.json()["detail"]


def test_upload_valid_pdf_schedules_pipeline(db_session_mock: AsyncMock) -> None:
    topic_id = uuid4()

    with (
        patch(
            "api.routers.corpus.s3_storage.upload_bytes", new_callable=AsyncMock
        ) as mock_s3_upload,
        patch("api.routers.corpus.run_ingestion_pipeline", new_callable=AsyncMock) as mock_pipeline,
    ):
        mock_s3_upload.return_value = "papers/key.pdf"

        client = TestClient(app)
        valid_pdf = b"%PDF-1.5 test document header and binary payload"
        files = {"file": ("paper.pdf", valid_pdf, "application/pdf")}
        data = {"title": "Металлургическое исследование", "is_internal": "true"}

        response = client.post(
            f"/api/v1/topics/{topic_id}/corpus/upload",
            files=files,
            data=data,
        )

        assert response.status_code == 201
        res_data = response.json()
        assert res_data["title"] == "Металлургическое исследование"
        assert res_data["parse_status"] == "pending"
        assert res_data["parse_error"] is None

        assert mock_s3_upload.call_count == 1
        assert mock_pipeline.call_count == 1


def test_get_paper_status_idor_protection(db_session_mock: AsyncMock) -> None:
    client = TestClient(app)
    topic_id = uuid4()
    paper_id = uuid4()

    # Simulate execute returning None (not in topic)
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    db_session_mock.execute.return_value = mock_result

    response = client.get(f"/api/v1/topics/{topic_id}/corpus/papers/{paper_id}/status")
    assert response.status_code == 404
    assert "Paper not found in topic" in response.json()["detail"]


def test_reindex_paper_already_processing(db_session_mock: AsyncMock) -> None:
    client = TestClient(app)
    topic_id = uuid4()
    paper_id = uuid4()

    paper = PaperModel(
        id=paper_id,
        title="Тест",
        source="upload",
        access_status="internal",
        parse_status="processing",
    )
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = paper
    db_session_mock.execute.return_value = mock_result

    response = client.post(f"/api/v1/topics/{topic_id}/corpus/papers/{paper_id}/reindex")
    assert response.status_code == 409
    assert "Paper is already processing" in response.json()["detail"]


def test_upload_sanitizes_path_traversal_filename(db_session_mock: AsyncMock) -> None:
    topic_id = uuid4()
    with (
        patch(
            "api.routers.corpus.s3_storage.upload_bytes", new_callable=AsyncMock
        ) as mock_s3_upload,
        patch("api.routers.corpus.run_ingestion_pipeline", new_callable=AsyncMock),
    ):
        client = TestClient(app)
        files = {"file": ("../../etc/passwd.pdf", b"%PDF-1.5 payload", "application/pdf")}
        response = client.post(
            f"/api/v1/topics/{topic_id}/corpus/upload",
            files=files,
            data={"title": "Test", "is_internal": "true"},
        )
        assert response.status_code == 201
        s3_key = mock_s3_upload.call_args.kwargs["key"]
        assert ".." not in s3_key
        assert s3_key.endswith("/passwd.pdf")


async def test_pipeline_parses_and_indexes_fresh_document() -> None:
    paper_id = uuid4()
    paper = PaperModel(
        id=paper_id,
        title="Сталь 09Г2С",
        source="manual_upload",
        access_status="internal",
        s3_key="t/p/report.pdf",
        parse_status="pending",
        parsed_structure=None,
    )
    parsed = ParsedDocument(
        title="Сталь 09Г2С",
        sections=[Section(index=0, title="Введение", level=1, path="Введение")],
        blocks=[TextBlock(text="Текст\x00 про сталь.", section_index=0, page=1)],
        meta=ParseMeta(filename="report.pdf", format=DocumentFormat.PDF),
    )

    mock_session = AsyncMock()
    mock_session.get.return_value = paper
    session_ctx = AsyncMock()
    session_ctx.__aenter__.return_value = mock_session

    with (
        patch("api.services.ingestion_pipeline.async_session_factory", return_value=session_ctx),
        patch(
            "api.services.ingestion_pipeline.s3_storage.download_bytes",
            new_callable=AsyncMock,
            return_value=b"%PDF-1.5",
        ) as mock_download,
        patch(
            "api.services.ingestion_pipeline.parse_document",
            new_callable=AsyncMock,
            return_value=parsed,
        ) as mock_parse,
        patch(
            "api.services.ingestion_pipeline.index_parsed_document",
            new_callable=AsyncMock,
            return_value=1,
        ) as mock_index,
    ):
        await run_ingestion_pipeline(paper_id=paper_id, filename="report.pdf")

    mock_download.assert_awaited_once_with("t/p/report.pdf")
    mock_parse.assert_awaited_once()
    mock_index.assert_awaited_once()
    assert paper.parse_status == "done"
    assert paper.parse_error is None
    assert paper.parsed_structure is not None
    assert "\x00" not in paper.parsed_structure["blocks"][0]["text"]


async def test_pipeline_reuses_parsed_structure_idempotently() -> None:
    paper_id = uuid4()
    parsed = ParsedDocument(
        sections=[Section(index=0, title="Результаты", level=1, path="Результаты")],
        blocks=[TextBlock(text="Данные.", section_index=0, page=1)],
        meta=ParseMeta(filename="doc.docx", format=DocumentFormat.DOCX),
    )
    paper = PaperModel(
        id=paper_id,
        title="Отчёт",
        source="manual_upload",
        access_status="internal",
        s3_key="t/p/doc.docx",
        parse_status="pending",
        parsed_structure=parsed.model_dump(mode="json"),
    )

    mock_session = AsyncMock()
    mock_session.get.return_value = paper
    session_ctx = AsyncMock()
    session_ctx.__aenter__.return_value = mock_session

    with (
        patch("api.services.ingestion_pipeline.async_session_factory", return_value=session_ctx),
        patch(
            "api.services.ingestion_pipeline.s3_storage.download_bytes",
            new_callable=AsyncMock,
        ) as mock_download,
        patch(
            "api.services.ingestion_pipeline.parse_document",
            new_callable=AsyncMock,
        ) as mock_parse,
        patch(
            "api.services.ingestion_pipeline.index_parsed_document",
            new_callable=AsyncMock,
            return_value=1,
        ) as mock_index,
    ):
        await run_ingestion_pipeline(paper_id=paper_id, filename="doc.docx")

    mock_download.assert_not_awaited()
    mock_parse.assert_not_awaited()
    mock_index.assert_awaited_once()
    assert paper.parse_status == "done"


async def test_pipeline_rolls_back_and_sets_failed_on_error() -> None:
    paper_id = uuid4()
    paper = PaperModel(
        id=paper_id,
        title="Битый файл",
        source="manual_upload",
        access_status="internal",
        s3_key="t/p/bad.pdf",
        parse_status="pending",
    )

    mock_session = AsyncMock()
    mock_session.get.return_value = paper
    session_ctx = AsyncMock()
    session_ctx.__aenter__.return_value = mock_session

    with (
        patch("api.services.ingestion_pipeline.async_session_factory", return_value=session_ctx),
        patch(
            "api.services.ingestion_pipeline.s3_storage.download_bytes",
            new_callable=AsyncMock,
            return_value=b"%PDF-1.5",
        ),
        patch(
            "api.services.ingestion_pipeline.parse_document",
            new_callable=AsyncMock,
            side_effect=RuntimeError("docling-serve crashed"),
        ),
    ):
        await run_ingestion_pipeline(paper_id=paper_id, filename="bad.pdf")

    mock_session.rollback.assert_awaited_once()
    assert paper.parse_status == "failed"
    assert paper.parse_error is not None and "docling-serve crashed" in paper.parse_error


def test_funnel_uses_found_raw_count_when_greater_than_after_dedup(
    db_session_mock: AsyncMock,
) -> None:
    topic_id = uuid4()
    db_session_mock.get.return_value = TopicModel(
        id=topic_id,
        query="Сталь 09Г2С",
        found_raw_count=120,
    )
    mock_result = MagicMock()
    mock_result.one.return_value = SimpleNamespace(total=45, relevant=20, with_full_text=12)
    db_session_mock.execute.return_value = mock_result

    client = TestClient(app)
    response = client.get(f"/api/v1/topics/{topic_id}/corpus/funnel")
    assert response.status_code == 200
    assert response.json() == {
        "found_total": 120,
        "after_dedup": 45,
        "relevant": 20,
        "with_full_text": 12,
    }


def test_funnel_falls_back_to_after_dedup_when_found_raw_count_is_smaller(
    db_session_mock: AsyncMock,
) -> None:
    topic_id = uuid4()
    db_session_mock.get.return_value = TopicModel(
        id=topic_id,
        query="Ручная загрузка",
        found_raw_count=0,
    )
    mock_result = MagicMock()
    mock_result.one.return_value = SimpleNamespace(total=5, relevant=5, with_full_text=5)
    db_session_mock.execute.return_value = mock_result

    client = TestClient(app)
    response = client.get(f"/api/v1/topics/{topic_id}/corpus/funnel")
    assert response.status_code == 200
    assert response.json() == {
        "found_total": 5,
        "after_dedup": 5,
        "relevant": 5,
        "with_full_text": 5,
    }


def test_funnel_topic_not_found() -> None:
    fake_session = AsyncMock()
    fake_session.get.return_value = None

    async def override_db() -> AsyncIterator[AsyncMock]:
        yield fake_session

    app.dependency_overrides[get_db_session] = override_db
    try:
        client = TestClient(app)
        response = client.get(f"/api/v1/topics/{uuid4()}/corpus/funnel")
        assert response.status_code == 404
        assert "Topic not found" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_create_topic_persists_filters_and_ranking_weights() -> None:
    fake_session = AsyncMock()
    added_objects: list[TopicModel] = []

    def fake_add(obj: TopicModel) -> None:
        added_objects.append(obj)

    async def fake_refresh(obj: TopicModel) -> None:
        if obj.id is None:
            obj.id = uuid4()
        if obj.created_at is None:
            obj.created_at = datetime.now(UTC)

    fake_session.add = MagicMock(side_effect=fake_add)
    fake_session.commit = AsyncMock()
    fake_session.refresh = AsyncMock(side_effect=fake_refresh)

    async def override_db() -> AsyncIterator[AsyncMock]:
        yield fake_session

    app.dependency_overrides[get_db_session] = override_db
    try:
        client = TestClient(app)
        payload = {
            "query": "Повышение стойкости футеровки конвертера",
            "year_from": 2019,
            "year_to": 2026,
            "languages": ["ru", "en", "de"],
            "publication_types": ["journal-article", "patent"],
            "ranking_weights": {
                "novelty": 0.4,
                "verifiability": 0.3,
                "expected_effect": 0.2,
                "verification_cost": 0.1,
            },
        }
        response = client.post("/api/v1/topics", json=payload)
        assert response.status_code == 201
        data = response.json()
        assert data["query"] == payload["query"]
        assert data["year_from"] == 2019
        assert data["year_to"] == 2026
        assert data["languages"] == ["ru", "en", "de"]
        assert data["publication_types"] == ["journal-article", "patent"]
        assert data["found_raw_count"] == 0
        assert data["ranking_weights"] == payload["ranking_weights"]

        assert len(added_objects) == 1
        saved = added_objects[0]
        assert saved.year_from == 2019
        assert saved.year_to == 2026
        assert saved.languages == ["ru", "en", "de"]
        assert saved.publication_types == ["journal-article", "patent"]
        assert saved.ranking_weights == payload["ranking_weights"]
    finally:
        app.dependency_overrides.clear()


def test_get_topic_returns_defaults_for_backwards_compatibility(
    db_session_mock: AsyncMock,
) -> None:
    topic_id = uuid4()
    db_session_mock.get.return_value = TopicModel(
        id=topic_id,
        query="Базовая тема",
        stage="planning",
        created_at=datetime.now(UTC),
    )

    client = TestClient(app)
    response = client.get(f"/api/v1/topics/{topic_id}")
    assert response.status_code == 200
    data = response.json()
    assert data["topic_id"] == str(topic_id)
    assert data["year_from"] is None
    assert data["year_to"] is None
    assert data["languages"] == ["ru", "en"]
    assert data["publication_types"] == []
    assert data["found_raw_count"] == 0
    assert data["ranking_weights"] == DEFAULT_RANKING_WEIGHTS


@pytest.mark.parametrize("status", ["processing", "done", "failed"])
async def test_worker_only_claims_pending_papers(status: str) -> None:
    paper_id = uuid4()
    session = AsyncMock()
    session.get.return_value = PaperModel(id=paper_id, parse_status=status)
    context = AsyncMock()
    context.__aenter__.return_value = session
    with patch("api.services.ingestion_pipeline.async_session_factory", return_value=context):
        await run_ingestion_pipeline(paper_id, "paper.pdf")
    session.get.assert_awaited_once_with(PaperModel, paper_id, with_for_update=True)
    session.commit.assert_not_awaited()
