from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from common.db.models import (
    DEFAULT_RANKING_WEIGHTS,
    Base,
    ChunkModel,
    HypothesisModel,
    TopicGapModel,
    TopicModel,
    TopicOverviewModel,
)
from common.schemas import (
    ChatRequest,
    ChatResponse,
    HypothesisSchema,
    HypothesisType,
    NearestWork,
    NoveltyVerdict,
    SourceCitation,
    TaskStage,
    TopicCreateRequest,
    TopicGapSchema,
    TopicOverviewSchema,
    TopicStatusResponse,
    VerificationPlan,
    VerificationType,
)
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex


def _make_citation(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "paper_id": uuid4(),
        "chunk_id": uuid4(),
        "title": "Влияние микролегирования Nb на хладостойкость стали 09Г2С",
        "section_or_page": "Раздел 3.2, стр. 45",
        "section": "3.2 Механические свойства",
        "page": 45,
        "quote": "Добавка 0.03% Nb снижает порог хладноломкости на 18 °C.",
    }
    data.update(overrides)
    return data


def _make_verification_plan(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "verification_type": VerificationType.LAB_EXPERIMENT,
        "measurable_metric": "Ударная вязкость KCV при -60 °C (Дж/см²)",
        "estimated_effort": "2 лабораторные плавки по 50 кг, 3 недели",
    }
    data.update(overrides)
    return data


def _make_hypothesis_payload(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "hypothesis_id": uuid4(),
        "topic_id": uuid4(),
        "statement": "Комбинированное микролегирование 0.03% Nb и 0.015% Ti повышает KCV_-60.",
        "hypothesis_type": HypothesisType.CHEMICAL_COMPOSITION,
        "mechanism": "Измельчение зерна аустенита за счёт дисперсных карбонитридов (Nb,Ti)(C,N).",
        "supporting_claims": [
            {"claim": "Nb тормозит рекристаллизацию аустенита.", "citation": _make_citation()},
            {"claim": "Ti связывает азот в устойчивые нитриды.", "citation": _make_citation()},
        ],
        "addressed_gap_id": uuid4(),
        "verification_method": "Серия лабораторных плавок с контролируемой прокаткой и испытаниями Шарпи.",
        "verification_plan": _make_verification_plan(),
        "verifiability_score": 4,
        "verifiability_requirements": "Вакуумная индукционная печь, прокатный стан, копер Шарпи.",
        "novelty_verdict": NoveltyVerdict.PARTIALLY_STUDIED,
        "nearest_works": [
            {
                "title": "Microalloying of HSLA steels with Nb",
                "doi_or_patent_id": "10.1000/hsla.1",
                "difference_explanation": "Рассмотрен только Nb без совместного добавления Ti.",
            },
            {
                "title": "TiN precipitation in low-carbon steels",
                "doi_or_patent_id": "10.1000/hsla.2",
                "difference_explanation": "Не исследовано влияние на KCV при -60 °C.",
            },
            {
                "title": "Controlled rolling of 09G2S",
                "doi_or_patent_id": None,
                "difference_explanation": "Другой температурный режим конца прокатки.",
            },
        ],
        "expected_effect": "Повышение KCV_-60 на 15-20% без потери предела текучести.",
        "risks_and_limitations": "Риск образования крупных первичных TiN при избытке титана.",
        "rank_score": 0.84,
        "score_breakdown": {
            "novelty": 0.85,
            "verifiability": 0.80,
            "expected_effect": 0.90,
            "verification_cost": 0.80,
        },
    }
    data.update(overrides)
    return data


def test_source_citation_requires_chunk_id_and_supports_optional_page_section() -> None:
    citation = SourceCitation(**_make_citation())
    assert citation.chunk_id is not None
    assert citation.section == "3.2 Механические свойства"
    assert citation.page == 45
    assert citation.section_or_page == "Раздел 3.2, стр. 45"

    # Optional page and section default to None
    minimal = SourceCitation(
        paper_id=uuid4(),
        chunk_id=uuid4(),
        title="  Статья  ",
        section_or_page="  стр. 12  ",
        quote="  Цитата  ",
    )
    assert minimal.title == "Статья"
    assert minimal.section_or_page == "стр. 12"
    assert minimal.quote == "Цитата"
    assert minimal.page is None
    assert minimal.section is None

    # Missing chunk_id must fail (ФТ-15)
    without_chunk = _make_citation()
    del without_chunk["chunk_id"]
    with pytest.raises(ValidationError):
        SourceCitation(**without_chunk)


@pytest.mark.parametrize(
    "verification_type",
    [
        VerificationType.CALCULATION,
        VerificationType.MODELING,
        VerificationType.LAB_EXPERIMENT,
        VerificationType.PILOT_HEAT,
    ],
)
def test_verification_plan_accepts_all_allowed_types(verification_type: VerificationType) -> None:
    plan = VerificationPlan(
        verification_type=verification_type,
        measurable_metric="  Предел текучести, МПа  ",
        estimated_effort="  2 недели  ",
    )
    assert plan.verification_type == verification_type
    assert plan.measurable_metric == "Предел текучести, МПа"
    assert plan.estimated_effort == "2 недели"


def test_verification_plan_rejects_invalid_type_and_blank_fields() -> None:
    with pytest.raises(ValidationError):
        VerificationPlan(
            verification_type="guessing",  # type: ignore[arg-type]
            measurable_metric="KCV",
            estimated_effort="1 week",
        )

    with pytest.raises(ValidationError):
        VerificationPlan(
            verification_type=VerificationType.CALCULATION,
            measurable_metric="   ",
            estimated_effort="1 day",
        )

    with pytest.raises(ValidationError):
        VerificationPlan(
            verification_type=VerificationType.MODELING,
            measurable_metric="Размер зерна",
            estimated_effort="",
        )


def test_hypothesis_schema_validates_all_ten_fields_and_strips_whitespace() -> None:
    payload = _make_hypothesis_payload(
        statement="  Формулировка гипотезы  ",
        mechanism="  Металлургический механизм  ",
        addressed_gap_id="  gap-42  ",
    )
    hyp = HypothesisSchema(**payload)

    assert hyp.statement == "Формулировка гипотезы"
    assert hyp.mechanism == "Металлургический механизм"
    assert hyp.addressed_gap_id == "gap-42"
    assert hyp.verification_plan.verification_type == VerificationType.LAB_EXPERIMENT
    assert hyp.score_breakdown is not None
    assert set(hyp.score_breakdown.keys()) == {
        "novelty",
        "verifiability",
        "expected_effect",
        "verification_cost",
    }


@pytest.mark.parametrize(
    "field_name",
    [
        "statement",
        "mechanism",
        "addressed_gap_id",
        "verification_method",
        "verifiability_requirements",
        "expected_effect",
        "risks_and_limitations",
    ],
)
@pytest.mark.parametrize("bad_value", ["", "   ", "\n\t  "])
def test_hypothesis_rejects_empty_or_whitespace_strings(
    field_name: str,
    bad_value: str,
) -> None:
    payload = _make_hypothesis_payload(**{field_name: bad_value})
    with pytest.raises(ValidationError):
        HypothesisSchema(**payload)


def test_hypothesis_rejects_blank_nested_claim_citation_and_nearest_work() -> None:
    # Blank claim text
    bad_claims = [
        {"claim": "   ", "citation": _make_citation()},
        {"claim": "Valid claim", "citation": _make_citation()},
    ]
    with pytest.raises(ValidationError):
        HypothesisSchema(**_make_hypothesis_payload(supporting_claims=bad_claims))

    # Blank citation quote
    bad_quote_claims = [
        {"claim": "Valid claim 1", "citation": _make_citation(quote="   ")},
        {"claim": "Valid claim 2", "citation": _make_citation()},
    ]
    with pytest.raises(ValidationError):
        HypothesisSchema(**_make_hypothesis_payload(supporting_claims=bad_quote_claims))

    # Blank nearest work difference explanation
    with pytest.raises(ValidationError):
        NearestWork(title="Some paper", difference_explanation="  ")

    # Fewer than 2 supporting claims
    with pytest.raises(ValidationError):
        HypothesisSchema(
            **_make_hypothesis_payload(
                supporting_claims=[{"claim": "Only one", "citation": _make_citation()}]
            )
        )


def test_hypothesis_nearest_works_supports_k5_no_analogues_and_caps_at_five() -> None:
    # 0 nearest works is valid for NO_ANALOGUES (К-5)
    hyp_no_analogues = HypothesisSchema(
        **_make_hypothesis_payload(
            novelty_verdict=NoveltyVerdict.NO_ANALOGUES,
            nearest_works=[],
        )
    )
    assert hyp_no_analogues.nearest_works == []

    # More than 5 nearest works must fail
    six_works = [{"title": f"Work {i}", "difference_explanation": f"Diff {i}"} for i in range(6)]
    with pytest.raises(ValidationError):
        HypothesisSchema(**_make_hypothesis_payload(nearest_works=six_works))


def test_topic_and_chat_schemas_validation() -> None:
    req = TopicCreateRequest(
        query="  Снижение трещинообразования при НЛЗ  ",
        year_from=2018,
        year_to=2026,
        languages=["ru", "en"],
        publication_types=["journal-article", "patent"],
    )
    assert req.query == "Снижение трещинообразования при НЛЗ"

    with pytest.raises(ValidationError):
        TopicCreateRequest(query="   ")

    with pytest.raises(ValidationError):
        TopicCreateRequest(query="Valid query", year_from=2025, year_to=2020)

    status_resp = TopicStatusResponse(
        topic_id=uuid4(),
        query=req.query,
        stage=TaskStage.PLANNING,
        created_at=datetime.now(UTC),
    )
    assert status_resp.found_raw_count == 0
    assert status_resp.ranking_weights == DEFAULT_RANKING_WEIGHTS

    gap = TopicGapSchema(
        gap_id=uuid4(),
        topic_id=status_resp.topic_id,
        gap_type="unstudied_parameter_range",
        description="Не изучена скорость охлаждения выше 40 °C/с.",
        evidence_chunk_ids=[uuid4()],
    )
    assert len(gap.evidence_chunk_ids) == 1

    overview = TopicOverviewSchema(
        overview_id=uuid4(),
        topic_id=status_resp.topic_id,
        subtopics=[{"name": "Микролегирование"}],
    )
    assert overview.established_findings == []

    chat_req = ChatRequest(topic_id=status_resp.topic_id, question="  Каков порог KCV?  ")
    assert chat_req.question == "Каков порог KCV?"

    chat_resp = ChatResponse(
        answer="Порог снижается на 18 °C.",
        has_answer_in_corpus=True,
        citations=[SourceCitation(**_make_citation())],
    )
    assert chat_resp.citations[0].chunk_id is not None


def test_db_models_contain_required_tables_columns_and_multilingual_fts_index() -> None:
    expected_tables = {
        "users",
        "topics",
        "papers",
        "topic_papers",
        "chunks",
        "topic_overviews",
        "topic_gaps",
        "hypotheses",
        "audit_logs",
    }
    assert expected_tables.issubset(set(Base.metadata.tables.keys()))

    topic_cols = set(TopicModel.__table__.columns.keys())
    assert {
        "year_from",
        "year_to",
        "languages",
        "publication_types",
        "found_raw_count",
        "ranking_weights",
    }.issubset(topic_cols)

    hyp_cols = set(HypothesisModel.__table__.columns.keys())
    assert {"addressed_gap_id", "score_breakdown"}.issubset(hyp_cols)

    overview_cols = set(TopicOverviewModel.__table__.columns.keys())
    assert {"topic_id", "subtopics", "established_findings", "contradictions"}.issubset(
        overview_cols
    )

    gap_cols = set(TopicGapModel.__table__.columns.keys())
    assert {"id", "topic_id", "gap_type", "description", "evidence_chunk_ids"}.issubset(gap_cols)

    gin_index = next(
        idx
        for idx in Base.metadata.tables[ChunkModel.__tablename__].indexes
        if idx.name == "ix_chunks_content_tsvector_gin"
    )
    ddl = str(CreateIndex(gin_index).compile(dialect=postgresql.dialect()))
    assert "USING gin" in ddl
    assert "to_tsvector('russian', content)" in ddl
    assert "to_tsvector('english', content)" in ddl
    assert "to_tsvector('simple', content)" in ddl
    assert "||" in ddl
