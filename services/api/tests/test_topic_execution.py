import asyncio
import json
from io import BytesIO
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pypdfium2 as pdfium
import pytest
from api.main import app
from common.config import settings
from common.db.models import HypothesisModel, TopicModel
from common.inference import InferenceClient
from common.inference.schemas import RerankResult
from common.schemas.paper import AccessStatus, PaperMetadata
from docx import Document
from orchestrator.graphs.main_pipeline import (
    Drafts,
    Gap,
    Novelty,
    Overview,
    Scores,
    Selection,
    TopicPipeline,
    Transition,
    build_pipeline_graph,
)
from orchestrator.planning.agent import LLMGeneratedPlan, LLMSearchQueryItem, LLMSubQuestion
from orchestrator.worker import TopicWorker
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def test_worker_recovery_and_report(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = AsyncMock(spec=InferenceClient)
    steps = TopicPipeline(sessions, remote)
    worker = TopicWorker(sessions, build_pipeline_graph(steps))
    local_paper = PaperMetadata(
        paper_id=uuid4(),
        title="Свойства стали",
        abstract="Сталь выдержала нагрузку.",
        source="test",
        access_status=AccessStatus.FULL_TEXT,
        pdf_url="https://publisher.example/steel.pdf",
    )
    without_abstract = local_paper.model_copy(
        update={"paper_id": uuid4(), "title": "Только метаданные", "abstract": None}
    )
    forbidden = httpx.Response(403, request=httpx.Request("GET", "https://publisher.example"))
    download = AsyncMock(
        side_effect=[
            httpx.ProxyError("403 Forbidden"),
            httpx.HTTPStatusError("Forbidden", request=forbidden.request, response=forbidden),
        ]
    )
    monkeypatch.setattr(steps.source, "download_pdf", download)
    independent = local_paper.model_copy(
        update={"title": "Независимое исследование", "doi": "10.1234/test"}
    )
    source = AsyncMock(side_effect=[[without_abstract, local_paper], [local_paper, independent]])
    monkeypatch.setattr(steps.source, "search", source)
    patent_search = AsyncMock(return_value=[])
    monkeypatch.setattr(steps.patents, "find_patents", patent_search)
    monkeypatch.setattr(settings, "offline_mode", False)
    monkeypatch.setattr(settings, "http_proxy", "http://test-proxy")
    remote.embed_documents.return_value = [[1.0] + [0.0] * 1023]
    remote.rerank.return_value = [RerankResult(index=0, relevance_score=1)]

    def generate(
        messages: list[dict[str, str]],
        response_model: type,
        **_kwargs: object,
    ) -> object:
        if response_model is LLMGeneratedPlan:
            return LLMGeneratedPlan(
                sub_questions=[
                    LLMSubQuestion(
                        sub_question=f"Сталь подвопрос {idx}",
                        search_queries=[
                            LLMSearchQueryItem(query=f"steel query {idx}", language="en"),
                            LLMSearchQueryItem(query=f"сталь запрос {idx}", language="ru"),
                        ],
                    )
                    for idx in range(1, 4)
                ]
            )
        json.loads(messages[-1]["content"])
        if response_model is Selection:
            return Selection(relevant_indices=[0, 1])
        if response_model is Overview:
            return Overview(
                summary="Обзор результатов",
                gaps=[Gap(description="Пробел", evidence_ids=[1])],
            )
        if response_model is Drafts:
            return Drafts.model_validate(
                {
                    "hypotheses": [
                        {
                            "gap_id": 1,
                            "statement": "Проверяемая гипотеза",
                            "hypothesis_type": "process_parameter",
                            "mechanism": "Механизм",
                            "supporting_claims": [
                                {"claim": "Первое", "sentence_id": 1},
                                {"claim": "Второе", "sentence_id": 1},
                            ],
                            "verification_method": "Испытание",
                            "verification_plan": {
                                "verification_type": "calculation",
                                "measurable_metric": "Прочность",
                                "estimated_effort": "День",
                            },
                            "verifiability_score": 4,
                            "verifiability_requirements": "Образцы",
                            "novelty_verdict": "partially_studied",
                            "expected_effect": "Упрочнение",
                            "risks_and_limitations": "Размер выборки",
                        }
                    ]
                }
            )
        if response_model is Novelty:
            return Novelty.model_validate(
                {
                    "verdict": "partially_studied",
                    "nearest_works": [{"source_id": 1, "difference_explanation": "Иной режим"}],
                }
            )
        assert response_model is Scores
        return Scores(novelty=0.5, verifiability=0.5, expected_effect=0.5, verification_cost=0.5)

    remote.chat_structured.side_effect = generate
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/"
    ) as api:
        resp = await api.post("topics", json={"query": "Сталь"})
        tid = UUID(resp.json()["topic_id"])
        path = f"topics/{tid}"
        report = path + "/reports/export"
        assert (await api.get(report)).status_code == 409
        assert (await api.get(f"topics/{uuid4()}/reports/export")).status_code == 404
        assert (await api.get(f"topics/{uuid4()}/hypotheses")).status_code == 404
        assert (await api.get(report + "?format=bad")).status_code == 422
        owners = [uuid4(), uuid4()]
        claims = await asyncio.gather(*(worker.claim(o) for o in owners))
        assert sum(t is not None for t in claims) == 1
        stale = next(i for i, t in enumerate(claims) if t is not None)
        async with sessions.begin() as s:
            await s.execute(text("UPDATE topics SET lease_until=now()-interval '1 second'"))
        assert not await worker.finish(claims[stale], owners[stale], Transition("completed", {}))  # type: ignore[arg-type]
        remote.chat_structured.side_effect = TimeoutError()
        assert await worker.run_once()
        assert (await api.get(path)).json()["stage"] == "failed"
        failed_plan_resp = await api.get(path + "/plan")
        assert failed_plan_resp.status_code == 200
        assert failed_plan_resp.json()["error"] is not None
        assert (await api.post(path + "/retry")).status_code == 200
        remote.chat_structured.side_effect = generate
        assert await worker.run_once()
        status = (await api.get(path)).json()
        assert status["stage"] == "awaiting_plan_approval"
        assert not await worker.run_once()
        plan = status["search_plan"]
        plan["approved"] = True
        plan["sub_questions"] = [plan["sub_questions"][0]]
        plan["sub_questions"][0]["search_queries"] = [{"query": "approved query", "language": "en"}]
        assert (await api.put(path + "/plan", json=plan)).status_code == 200
        for _ in range(12):
            if not await worker.run_once():
                break
        status = (await api.get(path)).json()
        assert status["stage"] == "completed", status
        assert download.await_count == 2
        async with sessions() as db:
            skipped = (
                await db.execute(
                    text(
                        "SELECT access_status, parse_status, parse_error FROM papers WHERE title=:title"
                    ),
                    {"title": without_abstract.title},
                )
            ).one()
            assert tuple(skipped) == ("metadata_only", "skipped", "PDF access denied (403)")
        assert (await api.get(path + "/overview")).json()["summary"] == "Обзор результатов"
        assert (await api.put(path + "/plan", json=plan)).status_code == 200
        assert not await worker.run_once()
        assert source.await_args_list[0].args == ("approved query",)
        patent_search.assert_awaited_once_with("approved query")
        assert len((await api.get(path + "/hypotheses")).json()) == 1
        async with sessions.begin() as s:
            other = TopicModel(id=uuid4(), query="Чужая тема", stage="completed")
            s.add(other)
            s.add(
                HypothesisModel(id=uuid4(), topic_id=tid, payload={"statement": "Неполная запись"})
            )
        assert len((await api.get(path + "/hypotheses")).json()) == 1
        empty = await api.get(f"topics/{other.id}/reports/export")
        assert "Подтверждённых гипотез нет." in [
            p.text for p in Document(BytesIO(empty.content)).paragraphs
        ]
        for fmt in ["docx", "pdf"]:
            response = await api.get(report, params={"format": fmt})
            assert response.status_code == 200
            assert f".{fmt}" in response.headers["content-disposition"]
            if fmt == "docx":
                doc = Document(BytesIO(response.content))
                assert len(doc.tables) >= 3
                table_text = [
                    cell.text for tbl in doc.tables for row in tbl.rows for cell in row.cells
                ]
                content = " ".join([*(p.text for p in doc.paragraphs), *table_text])
            else:
                with pdfium.PdfDocument(response.content) as pdf:
                    content = " ".join(page.get_textpage().get_text_bounded() for page in pdf)
            assert "Проверяемая гипотеза" in content and "Свойства стали" in content
            assert "abstract_only" in content and "metadata_only" in content
            assert "Чужая тема" not in content
