from datetime import UTC, datetime
from uuid import uuid4

import common.schemas as schemas_pkg
import pytest
from common.schemas import (
    SearchPlan,
    SearchQueryItem,
    SteelGradeMapping,
    SteelGradeSource,
    SubQuestionAspect,
    SubQuestionPlan,
)
from pydantic import ValidationError


def test_search_plan_symbols_are_exported_from_common_schemas() -> None:
    expected = {
        "SearchPlan",
        "SearchQueryItem",
        "SteelGradeMapping",
        "SteelGradeSource",
        "SubQuestionAspect",
        "SubQuestionPlan",
    }
    assert expected.issubset(set(schemas_pkg.__all__))


def test_sub_question_aspect_enum_values() -> None:
    assert {member.value for member in SubQuestionAspect} == {
        "process_stage",
        "mechanism",
        "properties_defects",
        "materials_chemistry",
        "modeling_methods",
        "general",
    }


def test_steel_grade_source_enum_values() -> None:
    assert {member.value for member in SteelGradeSource} == {
        "dictionary",
        "llm_inferred",
    }


@pytest.mark.parametrize(
    ("raw_lang", "expected_lang"),
    [
        ("ru", "ru"),
        ("en", "en"),
        (" RU ", "ru"),
        ("  En\t", "en"),
    ],
)
def test_search_query_item_valid_and_normalizes_language_and_query(
    raw_lang: str,
    expected_lang: str,
) -> None:
    item = SearchQueryItem(query="  continuous casting 09G2S crack prevention  ", language=raw_lang)  # type: ignore[arg-type]
    assert item.query == "continuous casting 09G2S crack prevention"
    assert item.language == expected_lang


@pytest.mark.parametrize("bad_query", ["", "   ", "\n\t"])
def test_search_query_item_rejects_blank_query(bad_query: str) -> None:
    with pytest.raises(ValidationError):
        SearchQueryItem(query=bad_query, language="en")


@pytest.mark.parametrize("bad_lang", ["de", "fr", "", "   ", 123, None])
def test_search_query_item_rejects_unsupported_language(bad_lang: object) -> None:
    with pytest.raises(ValidationError):
        SearchQueryItem(query="steel continuous casting", language=bad_lang)  # type: ignore[arg-type]


def test_steel_grade_mapping_valid_dictionary_and_llm_inferred() -> None:
    dict_mapping = SteelGradeMapping(
        gost_grade="  12Х18Н10Т  ",
        analogues=["  AISI 321  ", "EN 1.4541"],
        source=SteelGradeSource.DICTIONARY,
        notes="Austenitic Ti-stabilized stainless steel",
    )
    assert dict_mapping.gost_grade == "12Х18Н10Т"
    assert dict_mapping.analogues == ["AISI 321", "EN 1.4541"]
    assert dict_mapping.source is SteelGradeSource.DICTIONARY
    assert dict_mapping.notes == "Austenitic Ti-stabilized stainless steel"

    inferred_mapping = SteelGradeMapping(
        gost_grade="08Х15Н5Д2Т",
        analogues=["15-5PH"],
        source=SteelGradeSource.LLM_INFERRED,
    )
    assert inferred_mapping.source is SteelGradeSource.LLM_INFERRED
    assert inferred_mapping.notes is None


def test_steel_grade_mapping_rejects_invalid_inputs() -> None:
    with pytest.raises(ValidationError):
        SteelGradeMapping(
            gost_grade="   ",
            analogues=["AISI 321"],
            source=SteelGradeSource.DICTIONARY,
        )

    with pytest.raises(ValidationError):
        SteelGradeMapping(
            gost_grade="09Г2С",
            analogues=[],
            source=SteelGradeSource.DICTIONARY,
        )

    with pytest.raises(ValidationError):
        SteelGradeMapping(
            gost_grade="09Г2С",
            analogues=["   "],
            source=SteelGradeSource.DICTIONARY,
        )

    with pytest.raises(ValidationError):
        SteelGradeMapping(
            gost_grade="09Г2С",
            analogues=["ASTM A572 Gr.50"],
            source="manual",  # type: ignore[arg-type]
        )


def test_sub_question_plan_defaults_and_validation() -> None:
    plan_default_aspect = SubQuestionPlan(
        sub_question="  Влияние вторичного охлаждения на поперечные трещины  ",
        search_queries=[
            SearchQueryItem(query="secondary cooling transverse cracks slab", language="en"),
        ],
    )
    assert plan_default_aspect.sub_question == "Влияние вторичного охлаждения на поперечные трещины"
    assert plan_default_aspect.aspect is SubQuestionAspect.GENERAL
    assert len(plan_default_aspect.search_queries) == 1

    plan_explicit_aspect = SubQuestionPlan(
        sub_question="Физико-химические механизмы выделения карбонитридов Nb/Ti",
        aspect=SubQuestionAspect.MECHANISM,
        search_queries=[
            SearchQueryItem(query="Nb Ti carbonitride precipitation austenite", language="en"),
            SearchQueryItem(query="выделение карбонитридов ниобия титана аустенит", language="ru"),
        ],
    )
    assert plan_explicit_aspect.aspect is SubQuestionAspect.MECHANISM
    assert len(plan_explicit_aspect.search_queries) == 2

    with pytest.raises(ValidationError):
        SubQuestionPlan(
            sub_question="   ",
            search_queries=[SearchQueryItem(query="query", language="en")],
        )

    with pytest.raises(ValidationError):
        SubQuestionPlan(
            sub_question="Valid sub-question",
            search_queries=[],
        )

    with pytest.raises(ValidationError):
        SubQuestionPlan(
            sub_question="Valid sub-question",
            aspect="unknown_aspect",  # type: ignore[arg-type]
            search_queries=[SearchQueryItem(query="query", language="en")],
        )


def test_search_plan_defaults_and_failed_state() -> None:
    topic_id = uuid4()
    empty_plan = SearchPlan(topic_id=topic_id)
    assert empty_plan.topic_id == topic_id
    assert empty_plan.sub_questions == []
    assert empty_plan.steel_grade_mappings == []
    assert empty_plan.approved is False
    assert empty_plan.error is None
    assert empty_plan.generated_at is None

    failed_plan = SearchPlan(
        topic_id=topic_id,
        error="LLM inference timed out after 3 retries",
    )
    assert failed_plan.sub_questions == []
    assert failed_plan.approved is False
    assert failed_plan.error == "LLM inference timed out after 3 retries"


def test_search_plan_full_roundtrip_json_serialization() -> None:
    topic_id = uuid4()
    generated_at = datetime(2026, 4, 15, 10, 30, 0, tzinfo=UTC)
    plan = SearchPlan(
        topic_id=topic_id,
        sub_questions=[
            SubQuestionPlan(
                sub_question="Влияние скорости разливки на образование трещин в 09Г2С",
                aspect=SubQuestionAspect.PROCESS_STAGE,
                search_queries=[
                    SearchQueryItem(
                        query="continuous casting speed crack formation ASTM A572",
                        language="en",
                    ),
                    SearchQueryItem(
                        query="скорость непрерывной разливки трещины 09Г2С",
                        language="ru",
                    ),
                ],
            ),
            SubQuestionPlan(
                sub_question="Термомеханическое моделирование напряжений в кристаллизаторе",
                aspect=SubQuestionAspect.MODELING_METHODS,
                search_queries=[
                    SearchQueryItem(
                        query="thermomechanical FEM mold thermal stress continuous casting",
                        language="en",
                    ),
                ],
            ),
        ],
        steel_grade_mappings=[
            SteelGradeMapping(
                gost_grade="09Г2С",
                analogues=["ASTM A572 Gr.50", "EN S355J2"],
                source=SteelGradeSource.DICTIONARY,
                notes="Low-alloy structural steel",
            )
        ],
        approved=True,
        generated_at=generated_at,
    )

    dumped = plan.model_dump(mode="json")
    restored = SearchPlan.model_validate(dumped)
    assert restored == plan

    restored_from_json = SearchPlan.model_validate_json(plan.model_dump_json())
    assert restored_from_json == plan


def test_search_plan_coerces_legacy_string_queries() -> None:
    topic_id = uuid4()
    legacy_payload = {
        "topic_id": str(topic_id),
        "sub_questions": [
            {
                "sub_question": "Продувка аргоном в ковше",
                "search_queries": ["argon stirring ladle", "продувка аргоном сталь 09Г2С"],
                "steel_grade_analogues": ["S355"],
            }
        ],
        "approved": True,
    }
    plan = SearchPlan.model_validate(legacy_payload)
    assert len(plan.sub_questions) == 1
    assert plan.sub_questions[0].search_queries == [
        SearchQueryItem(query="argon stirring ladle", language="en"),
        SearchQueryItem(query="продувка аргоном сталь 09Г2С", language="ru"),
    ]
