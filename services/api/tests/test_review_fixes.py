import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pypdfium2 as pdfium
import pytest
from api.main import app
from api.routers.chat import get_inference_client
from api.routers.reports import _FONT_NAME, render_report
from api.routers.topics import _parse_search_plan
from api.services.corpus_search import _build_search_terms
from common.config import settings
from common.db.models import TopicModel
from common.db.session import get_db_session
from common.inference import InferenceClient
from common.schemas.hypothesis import NoveltyVerdict
from common.schemas.paper import AccessStatus, PaperMetadata
from orchestrator.graphs.main_pipeline import Drafts, Novelty, TopicPipeline
from orchestrator.worker import TopicWorker, format_execution_error
from pydantic import ValidationError
from reportlab.pdfbase import pdfmetrics
from sqlalchemy.dialects import postgresql


async def test_render_report_pdf_thread_safe_and_preserves_newlines() -> None:
    lines = ["Сталь 09Г2С <тест & проверка>", "Первая строка\nВторая строка"]
    blobs = await asyncio.gather(
        *(asyncio.to_thread(render_report, lines, "pdf") for _ in range(6))
    )
    assert _FONT_NAME in pdfmetrics.getRegisteredFontNames()
    for blob in blobs:
        assert blob.startswith(b"%PDF-")
        with pdfium.PdfDocument(blob) as pdf:
            extracted = " ".join(page.get_textpage().get_text_bounded() for page in pdf)
        assert "Сталь 09Г2С <тест & проверка>" in extracted
        assert "Первая строка" in extracted and "Вторая строка" in extracted


async def test_chat_uses_shared_lifespan_client_and_narrow_error_handling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shared = MagicMock(spec=InferenceClient)
    app.state.inference_client = shared
    seen_clients: list[object] = []

    async def fake_answer(req: object, session: object, client: object) -> object:
        seen_clients.append(client)
        raise json.JSONDecodeError("private secret", "{", 1)

    fake_session = AsyncMock()

    async def fake_db():
        yield fake_session

    monkeypatch.setattr("api.routers.chat.answer_question", fake_answer)
    app.dependency_overrides[get_db_session] = fake_db
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=True),
            base_url="http://test/api/v1/",
        ) as api:
            resp = await api.post("chat", json={"topic_id": str(uuid4()), "question": "Вопрос?"})
            assert resp.status_code == 502
            assert "private secret" not in resp.text
            assert seen_clients == [shared]

            async def bug_answer(req: object, session: object, client: object) -> object:
                raise AttributeError("unexpected internal bug")

            monkeypatch.setattr("api.routers.chat.answer_question", bug_answer)
            with pytest.raises(AttributeError, match="unexpected internal bug"):
                await api.post("chat", json={"topic_id": str(uuid4()), "question": "Вопрос?"})

            # Unknown topic on hypotheses endpoint returns 404.
            fake_session.get.return_value = None
            hyp_resp = await api.get(f"topics/{uuid4()}/hypotheses")
            assert hyp_resp.status_code == 404
    finally:
        app.dependency_overrides.pop(get_db_session, None)
        app.dependency_overrides.pop(get_inference_client, None)
        app.state.inference_client = None


def test_parse_search_plan_returns_none_for_malformed_payload() -> None:
    from api.routers.topics import _parse_task_stage
    from common.schemas.topic import TaskStage
    from orchestrator.graphs.main_pipeline import Scores

    topic = TopicModel(id=uuid4(), query="Steel", search_plan={"broken": True})
    assert _parse_search_plan(topic) is None
    assert _parse_task_stage("analysis") == TaskStage.OVERVIEW
    assert _parse_task_stage("unknown_legacy") == TaskStage.FAILED

    normalized = Scores.model_validate(
        {"novelty": 0.8, "verifiability": 3.0, "expected_effect": 80, "verification_cost": 10.0}
    )
    assert normalized.novelty == 0.8
    assert normalized.verifiability == 0.6
    assert normalized.expected_effect == 0.8
    assert normalized.verification_cost == 1.0


def test_build_search_terms_routes_scripts_for_multiterm_queries() -> None:
    expr = _build_search_terms("Где подаётся газ в 09Г2С steel ladle?")
    compiled = str(expr.compile(dialect=postgresql.dialect()))
    assert "plainto_tsquery('russian'" in compiled
    assert "plainto_tsquery('english'" in compiled
    assert "plainto_tsquery('simple'" in compiled
    assert "fts_tok_" in compiled


def test_format_execution_error_redacts_urls_and_keeps_reason() -> None:
    req = httpx.Request("GET", "https://api.lens.org/patent?api_key=secret123")
    http_err = httpx.HTTPStatusError("err", request=req, response=httpx.Response(502, request=req))
    assert format_execution_error("novelty_check", http_err) == (
        "novelty_check: HTTPStatusError: HTTP 502"
    )
    val_err = ValueError("Failed fetching https://secret.example/token=abc\nnext line")
    formatted = format_execution_error("ingesting", val_err)
    assert "secret.example" not in formatted
    assert "<url>" in formatted
    assert "\n" not in formatted
    assert format_execution_error("planning", TimeoutError()) == "planning: TimeoutError"


async def test_worker_heartbeat_survives_transient_db_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import timedelta

    from orchestrator import worker as worker_mod

    monkeypatch.setattr(worker_mod, "LEASE", timedelta(seconds=0.03))
    attempts = 0

    class FlakySessions:
        @asynccontextmanager
        async def begin(self):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("transient db blip")
            session = AsyncMock()
            session.scalar.return_value = None  # Lease expired on second tick.
            yield session

    worker = TopicWorker(FlakySessions(), None)  # type: ignore[arg-type]
    await asyncio.wait_for(worker.heartbeat(uuid4(), uuid4()), timeout=1.0)
    assert attempts == 2


async def test_pipeline_offline_novelty_check_completes_without_claiming_no_analogues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "offline_mode", True)
    remote = AsyncMock(spec=InferenceClient)

    class EmptySessions:
        @asynccontextmanager
        async def __call__(self):
            session = AsyncMock()
            result = MagicMock()
            result.all.return_value = []
            session.execute.return_value = result
            yield session

    pipeline = TopicPipeline(EmptySessions(), remote)  # type: ignore[arg-type]
    topic = TopicModel(
        id=uuid4(),
        query="Steel",
        stage="novelty_check",
        execution_data={
            "hypotheses": [
                {
                    "statement": "Hypothesis 1",
                    "novelty_verdict": NoveltyVerdict.NO_ANALOGUES.value,
                    "nearest_works": [],
                    "risks_and_limitations": "Ограниченная выборка.",
                }
            ]
        },
    )
    transition = await pipeline.novelty_check(topic)
    assert transition.stage == "ranking"
    item = transition.checkpoint["hypotheses"][0]
    assert item["novelty_verdict"] == NoveltyVerdict.PARTIALLY_STUDIED.value
    assert item["nearest_works"] == []
    assert "OFFLINE_MODE=true" in item["risks_and_limitations"]
    remote.rerank.assert_not_awaited()


async def test_pipeline_ingesting_skips_404_and_invalid_pdf_and_cleans_nul(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "offline_mode", False)
    monkeypatch.setattr(settings, "http_proxy", "http://egress:3128")
    remote = AsyncMock(spec=InferenceClient)

    class LookupSessions:
        @asynccontextmanager
        async def __call__(self):
            session = AsyncMock()
            res = MagicMock()
            res.one_or_none.return_value = None
            session.execute.return_value = res
            yield session

    pipeline = TopicPipeline(LookupSessions(), remote)  # type: ignore[arg-type]
    req = httpx.Request("GET", "https://repo.example/missing.pdf")
    err_404 = httpx.HTTPStatusError("404", request=req, response=httpx.Response(404, request=req))
    monkeypatch.setattr(pipeline.source, "download_pdf", AsyncMock(side_effect=err_404))

    paper = PaperMetadata(
        paper_id=uuid4(),
        title="Broken\x00 URL Paper",
        abstract=None,
        source="openalex",
        access_status=AccessStatus.FULL_TEXT,
        pdf_url="https://repo.example/missing.pdf",
        is_relevant=True,
    )
    topic = TopicModel(
        id=uuid4(),
        query="Steel",
        stage="ingesting",
        execution_data={"papers": [paper.model_dump(mode="json")]},
    )
    transition = await pipeline.ingesting(topic)
    assert transition.stage == "ingesting"
    assert transition.checkpoint["papers"] == []
    assert transition.persist is not None

    saved_paper = SimpleNamespace(
        id=uuid4(),
        access_status="full_text",
        abstract=None,
        s3_key=None,
        parsed_structure=None,
        parse_error=None,
        parse_status="pending",
    )
    write_session = AsyncMock()
    scalars_result = MagicMock()
    scalars_result.one.return_value = saved_paper
    write_session.scalars.return_value = scalars_result
    write_session.scalar.return_value = None
    await transition.persist(write_session, topic)
    assert saved_paper.access_status == "metadata_only"
    assert saved_paper.parse_status == "skipped"
    assert saved_paper.parse_error == "PDF unavailable (HTTP 404)"


async def test_pipeline_hypotheses_and_novelty_reject_invalid_numeric_ids() -> None:
    remote = AsyncMock(spec=InferenceClient)
    pipeline = TopicPipeline(MagicMock(), remote)
    gap_id = str(uuid4())
    chunk_id = uuid4()
    paper_id = uuid4()
    pipeline.evidence = AsyncMock(  # type: ignore[method-assign]
        return_value=[
            {
                "chunk_id": chunk_id,
                "paper_id": paper_id,
                "title": "Paper",
                "section": "Methods",
                "page": 1,
                "content": "Valid sentence one. Valid sentence two.",
            }
        ]
    )
    remote.chat_structured.return_value = Drafts.model_validate(
        {
            "hypotheses": [
                {
                    "gap_id": 1,
                    "statement": "Invalid sentence ref",
                    "hypothesis_type": "process_parameter",
                    "mechanism": "Mech",
                    "supporting_claims": [
                        {"claim": "C1", "sentence_id": 1},
                        {"claim": "C2", "sentence_id": 99},
                    ],
                    "verification_method": "Test",
                    "verification_plan": {
                        "verification_type": "calculation",
                        "measurable_metric": "M",
                        "estimated_effort": "1d",
                    },
                    "verifiability_score": 4,
                    "verifiability_requirements": "Lab",
                    "novelty_verdict": "partially_studied",
                    "expected_effect": "Effect",
                    "risks_and_limitations": "Risk",
                }
            ]
        }
    )
    topic = TopicModel(id=uuid4(), query="Steel", execution_data={"gaps": {gap_id: "Gap desc"}})
    transition = await pipeline.hypotheses(topic)
    assert transition.stage == "novelty_check"
    assert transition.checkpoint["hypotheses"] == []

    # Verify ValidationError on invalid source_id=0 in Novelty schema.
    with pytest.raises(ValidationError):
        Novelty.model_validate(
            {
                "verdict": "partially_studied",
                "nearest_works": [{"source_id": 0, "difference_explanation": "Bad"}],
            }
        )
