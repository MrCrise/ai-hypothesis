"""Unit tests for SearchPlanAgent (PLAN-1, PLAN-2, PLAN-3, PLAN-4)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from common.config import settings
from common.inference.client import InferenceClientError
from common.schemas.topic import (
    SearchPlan,
    SteelGradeSource,
    SubQuestionAspect,
)
from orchestrator.planning import (
    LLMGeneratedPlan,
    LLMSteelGradeMapping,
    LLMSubQuestion,
    SearchPlanAgent,
    SearchPlanValidationError,
)
from orchestrator.planning.agent import LLMSearchQueryItem


class FakeInferenceClient:
    """Mock InferenceClient recording chat_structured calls."""

    def __init__(self, response: LLMGeneratedPlan | Exception) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def chat_structured(
        self,
        messages: list[dict[str, Any]],
        response_model: type[LLMGeneratedPlan],
        model: str | None = None,
        temperature: float = 0.0,
        enable_thinking: bool = True,
        priority: str = "background",
    ) -> LLMGeneratedPlan:
        self.calls.append(
            {
                "messages": messages,
                "response_model": response_model,
                "model": model,
                "temperature": temperature,
                "enable_thinking": enable_thinking,
                "priority": priority,
            }
        )
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _make_bilingual_subquestions(count: int = 3) -> list[LLMSubQuestion]:
    aspects = [
        SubQuestionAspect.PROCESS_STAGE,
        SubQuestionAspect.MECHANISM,
        SubQuestionAspect.PROPERTIES_DEFECTS,
        SubQuestionAspect.MATERIALS_CHEMISTRY,
        SubQuestionAspect.MODELING_METHODS,
    ]
    return [
        LLMSubQuestion(
            sub_question=f"Sub-question {i + 1} on continuous casting crack reduction",
            aspect=aspects[i % len(aspects)],
            search_queries=[
                LLMSearchQueryItem(
                    query=f"continuous casting crack 09G2S ASTM A516 stage {i + 1}",
                    language="en",
                ),
                LLMSearchQueryItem(
                    query=f"непрерывная разливка трещинообразование 09Г2С этап {i + 1}",
                    language="ru",
                ),
            ],
        )
        for i in range(count)
    ]


async def test_ru_topic_with_dictionary_gost_grade_09g2s() -> None:
    topic_id = uuid4()
    fake_llm_plan = LLMGeneratedPlan(
        sub_questions=_make_bilingual_subquestions(3),
        additional_steel_grade_mappings=[],
    )
    client = FakeInferenceClient(fake_llm_plan)
    agent = SearchPlanAgent(client)  # type: ignore[arg-type]

    plan = await agent.generate(
        topic_id=topic_id,
        query="Снижение трещинообразования при непрерывной разливке стали 09Г2С",
        languages=["ru", "en"],
        year_from=2018,
        year_to=2025,
        publication_types=["journal-article", "conference-paper"],
    )

    assert isinstance(plan, SearchPlan)
    assert plan.topic_id == topic_id
    assert plan.approved is False
    assert plan.error is None
    assert plan.generated_at is not None
    assert plan.generated_at <= datetime.now(UTC)
    assert len(plan.sub_questions) == 3

    # Dictionary grade mapping preserved with DICTIONARY source
    assert len(plan.steel_grade_mappings) == 1
    grade = plan.steel_grade_mappings[0]
    assert grade.gost_grade == "09Г2С"
    assert grade.source == SteelGradeSource.DICTIONARY
    assert "ASTM A516 Grade 70" in grade.analogues
    assert "EN S355J2" in grade.analogues

    # Verify chat_structured parameters & prompt contents
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["response_model"] is LLMGeneratedPlan
    assert call["temperature"] == settings.planner_temperature
    assert call["enable_thinking"] is settings.llm_enable_thinking
    assert call["priority"] == "background"

    user_prompt = call["messages"][1]["content"]
    assert "09Г2С" in user_prompt
    assert "ASTM A516 Grade 70" in user_prompt
    assert "2018..2025" in user_prompt
    assert "journal-article, conference-paper" in user_prompt


async def test_en_topic_without_gost_grades() -> None:
    topic_id = uuid4()
    sub_questions = [
        LLMSubQuestion(
            sub_question=f"Hydrogen trapping mechanisms in dual-phase steels ({i + 1})",
            aspect=SubQuestionAspect.MECHANISM,
            search_queries=[
                LLMSearchQueryItem(
                    query=f"hydrogen embrittlement dual-phase steel mechanism {i + 1}",
                    language="en",
                ),
                LLMSearchQueryItem(
                    query=f"martensite ferrite interface hydrogen trapping DP steel {i + 1}",
                    language="en",
                ),
            ],
        )
        for i in range(3)
    ]
    client = FakeInferenceClient(
        LLMGeneratedPlan(sub_questions=sub_questions, additional_steel_grade_mappings=[])
    )
    agent = SearchPlanAgent(client)  # type: ignore[arg-type]

    plan = await agent.generate(
        topic_id=topic_id,
        query="Hydrogen embrittlement mechanisms in dual-phase high-strength steels",
        languages=["en"],
    )

    assert plan.steel_grade_mappings == []
    assert len(plan.sub_questions) == 3
    for sq in plan.sub_questions:
        assert all(q.language == "en" for q in sq.search_queries)

    user_prompt = client.calls[0]["messages"][1]["content"]
    assert "No dictionary GOST grades were detected" in user_prompt


async def test_rare_gost_grade_llm_fallback_and_dictionary_priority() -> None:
    topic_id = uuid4()
    fake_llm_plan = LLMGeneratedPlan(
        sub_questions=_make_bilingual_subquestions(3),
        additional_steel_grade_mappings=[
            # LLM tries to override dictionary grade 12Х18Н10Т -> must be ignored in favor of dict
            LLMSteelGradeMapping(
                gost_grade="12X18H10T",  # Latin homoglyphs
                analogues=["FAKE-321"],
                notes="LLM override attempt",
            ),
            # Rare grade not in dictionary -> must be preserved with LLM_INFERRED
            LLMSteelGradeMapping(
                gost_grade=" ЭП810 ",
                analogues=["Inconel 718", "UNS N07718", "inconel 718"],
                notes="High-temperature Ni-Cr alloy",
            ),
            # Empty/invalid entry -> must be skipped safely
            LLMSteelGradeMapping(gost_grade="   ", analogues=["AISI 304"]),
        ],
    )
    client = FakeInferenceClient(fake_llm_plan)
    agent = SearchPlanAgent(client)  # type: ignore[arg-type]

    plan = await agent.generate(
        topic_id=topic_id,
        query="Сварка жаропрочного сплава ЭП810 со сталью 12Х18Н10Т",
        languages=["ru", "en"],
    )

    assert len(plan.steel_grade_mappings) == 2
    dict_mapping, llm_mapping = plan.steel_grade_mappings

    assert dict_mapping.gost_grade == "12Х18Н10Т"
    assert dict_mapping.source == SteelGradeSource.DICTIONARY
    assert "AISI 321" in dict_mapping.analogues
    assert "FAKE-321" not in dict_mapping.analogues

    assert llm_mapping.gost_grade == "ЭП810"
    assert llm_mapping.source == SteelGradeSource.LLM_INFERRED
    assert llm_mapping.analogues == ["Inconel 718", "UNS N07718"]


async def test_en_only_language_filtering_and_normalization() -> None:
    topic_id = uuid4()
    sub_questions = [
        LLMSubQuestion(
            sub_question=f"Sub-question {i + 1}",
            aspect=SubQuestionAspect.PROCESS_STAGE,
            search_queries=[
                LLMSearchQueryItem(query=f"непрерывная разливка {i + 1}", language="ru"),
                LLMSearchQueryItem(query=f"continuous casting mold flux {i + 1}", language="EN"),
                LLMSearchQueryItem(query=f"stranggießen stahl {i + 1}", language="de"),
                LLMSearchQueryItem(
                    query=f"secondary cooling oscillation marks {i + 1}", language="en"
                ),
            ],
        )
        for i in range(3)
    ]
    client = FakeInferenceClient(LLMGeneratedPlan(sub_questions=sub_questions))
    agent = SearchPlanAgent(client)  # type: ignore[arg-type]

    plan = await agent.generate(
        topic_id=topic_id,
        query="Continuous casting mold flux lubrication",
        languages=["FR", " EN ", "en"],
    )

    assert len(plan.sub_questions) == 3
    for sq in plan.sub_questions:
        assert len(sq.search_queries) == 2
        assert all(q.language == "en" for q in sq.search_queries)


async def test_case_insensitive_dedup_whitespace_collapse_and_trimming() -> None:
    topic_id = uuid4()
    sub_questions = [
        # Empty sub-question must be dropped
        LLMSubQuestion(
            sub_question="   \n\t ",
            aspect=SubQuestionAspect.GENERAL,
            search_queries=[LLMSearchQueryItem(query="ignored", language="en")],
        ),
        LLMSubQuestion(
            sub_question="  First   sub-question \n with   spaces ",
            aspect=SubQuestionAspect.PROCESS_STAGE,
            search_queries=[
                LLMSearchQueryItem(query="  BOF   desulfurization  kinetics ", language="en"),
                # Case-insensitive & whitespace duplicate within same sub-question
                LLMSearchQueryItem(query="bof desulfurization kinetics", language="en"),
                LLMSearchQueryItem(query="hot metal desulfurization CaO Mg", language="en"),
                LLMSearchQueryItem(query="extra query 3", language="en"),
                LLMSearchQueryItem(query="extra query 4", language="en"),
                # Exceeds max_queries_per_subquestion=3 (custom), must be trimmed
                LLMSearchQueryItem(query="trimmed query 5", language="en"),
            ],
        ),
        LLMSubQuestion(
            sub_question="Second sub-question",
            aspect=SubQuestionAspect.MECHANISM,
            search_queries=[
                # Cross-subquestion duplicate of query in first sub-question -> dropped
                LLMSearchQueryItem(query="HOT METAL DESULFURIZATION CAO MG", language="en"),
                LLMSearchQueryItem(query="slag basicity sulfur partition ratio", language="en"),
                LLMSearchQueryItem(query="thermodynamics CaS formation slag", language="en"),
            ],
        ),
        LLMSubQuestion(
            sub_question="Third sub-question",
            aspect=SubQuestionAspect.MODELING_METHODS,
            search_queries=[
                LLMSearchQueryItem(query="CFD modeling ladle desulfurization", language="en"),
                LLMSearchQueryItem(query="kinetic model sulfur removal steel", language="en"),
            ],
        ),
        # Exceeds max_sub_questions=3 -> trimmed
        LLMSubQuestion(
            sub_question="Fourth sub-question trimmed",
            aspect=SubQuestionAspect.GENERAL,
            search_queries=[
                LLMSearchQueryItem(query="q4 a", language="en"),
                LLMSearchQueryItem(query="q4 b", language="en"),
            ],
        ),
    ]
    client = FakeInferenceClient(LLMGeneratedPlan(sub_questions=sub_questions))
    agent = SearchPlanAgent(
        client,  # type: ignore[arg-type]
        temperature=0.0,
        min_sub_questions=3,
        max_sub_questions=3,
        min_queries_per_subquestion=2,
        max_queries_per_subquestion=3,
    )

    plan = await agent.generate(
        topic_id=topic_id,
        query="Hot metal desulfurization kinetics",
        languages=["en"],
    )

    assert client.calls[0]["temperature"] == 0.0
    assert len(plan.sub_questions) == 3
    assert plan.sub_questions[0].sub_question == "First sub-question with spaces"
    assert [q.query for q in plan.sub_questions[0].search_queries] == [
        "BOF desulfurization kinetics",
        "hot metal desulfurization CaO Mg",
        "extra query 3",
    ]
    assert [q.query for q in plan.sub_questions[1].search_queries] == [
        "slag basicity sulfur partition ratio",
        "thermodynamics CaS formation slag",
    ]


async def test_validation_error_on_empty_query() -> None:
    client = FakeInferenceClient(LLMGeneratedPlan(sub_questions=[]))
    agent = SearchPlanAgent(client)  # type: ignore[arg-type]

    with pytest.raises(SearchPlanValidationError, match="empty"):
        await agent.generate(topic_id=uuid4(), query="   \n  ")
    assert client.calls == []


async def test_validation_error_on_too_few_sub_questions() -> None:
    client = FakeInferenceClient(LLMGeneratedPlan(sub_questions=_make_bilingual_subquestions(2)))
    agent = SearchPlanAgent(client)  # type: ignore[arg-type]

    with pytest.raises(SearchPlanValidationError, match="at least 3"):
        await agent.generate(topic_id=uuid4(), query="Continuous casting of steel 09Г2С")


async def test_validation_error_on_too_few_queries_after_dedup_and_filtering() -> None:
    sub_questions = _make_bilingual_subquestions(2)
    sub_questions.append(
        LLMSubQuestion(
            sub_question="Third sub-question collapsing below min queries",
            aspect=SubQuestionAspect.MECHANISM,
            search_queries=[
                LLMSearchQueryItem(query="Duplicate Query", language="en"),
                LLMSearchQueryItem(query="duplicate query", language="en"),
                LLMSearchQueryItem(query="russian filtered out", language="ru"),
            ],
        )
    )
    client = FakeInferenceClient(LLMGeneratedPlan(sub_questions=sub_questions))
    agent = SearchPlanAgent(client)  # type: ignore[arg-type]

    with pytest.raises(SearchPlanValidationError, match="minimum required is 2"):
        await agent.generate(
            topic_id=uuid4(),
            query="Continuous casting crack reduction",
            languages=["en"],
        )


async def test_validation_error_when_bilingual_missing_one_language() -> None:
    sub_questions = [
        LLMSubQuestion(
            sub_question=f"English-only sub-question {i + 1}",
            aspect=SubQuestionAspect.MECHANISM,
            search_queries=[
                LLMSearchQueryItem(query=f"query one {i + 1}", language="en"),
                LLMSearchQueryItem(query=f"query two {i + 1}", language="en"),
            ],
        )
        for i in range(3)
    ]
    client = FakeInferenceClient(LLMGeneratedPlan(sub_questions=sub_questions))
    agent = SearchPlanAgent(client)  # type: ignore[arg-type]

    with pytest.raises(SearchPlanValidationError, match="missing required query language"):
        await agent.generate(
            topic_id=uuid4(),
            query="Термообработка стали 40Х",
            languages=["ru", "en"],
        )


async def test_inference_client_error_propagates() -> None:
    client = FakeInferenceClient(InferenceClientError("LLM unavailable"))
    agent = SearchPlanAgent(client)  # type: ignore[arg-type]

    with pytest.raises(InferenceClientError, match="LLM unavailable"):
        await agent.generate(topic_id=uuid4(), query="Steel 40Х quenching cracks")


def test_invalid_agent_bounds_raise_validation_error() -> None:
    client = FakeInferenceClient(LLMGeneratedPlan())

    with pytest.raises(SearchPlanValidationError):
        SearchPlanAgent(client, min_sub_questions=5, max_sub_questions=3)  # type: ignore[arg-type]

    with pytest.raises(SearchPlanValidationError):
        SearchPlanAgent(
            client,  # type: ignore[arg-type]
            min_queries_per_subquestion=0,
            max_queries_per_subquestion=3,
        )
