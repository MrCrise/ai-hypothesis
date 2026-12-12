"""SearchPlanAgent for metallurgical topic decomposition and multilingual query planning."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal, cast
from uuid import UUID

from common.config import settings
from common.inference.client import InferenceClient, InferenceClientError
from common.schemas.topic import (
    SearchPlan,
    SearchQueryItem,
    SteelGradeMapping,
    SteelGradeSource,
    SubQuestionAspect,
    SubQuestionPlan,
)
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from orchestrator.planning.gost_grades import extract_gost_grades, merge_steel_grade_mappings

_SUPPORTED_LANGUAGES: tuple[str, ...] = ("ru", "en")
_SUPPORTED_LANGUAGE_SET: frozenset[str] = frozenset(_SUPPORTED_LANGUAGES)
_WHITESPACE_RE = re.compile(r"\s+")


class SearchPlanValidationError(ValueError):
    """Raised when input topic parameters or generated search plan violate invariants."""


class LLMSearchQueryItem(BaseModel):
    """Internal LLM output schema for a single academic search query."""

    model_config = ConfigDict(from_attributes=True)

    query: str = Field(description="Concise academic search query string.")
    language: str = Field(description="Query language code: 'ru' or 'en'.")

    @field_validator("language", mode="before")
    @classmethod
    def _normalize_language(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class LLMSubQuestion(BaseModel):
    """Internal LLM output schema for a single decomposed sub-question."""

    model_config = ConfigDict(from_attributes=True)

    sub_question: str = Field(description="Focused metallurgical sub-question.")
    aspect: SubQuestionAspect = Field(
        default=SubQuestionAspect.GENERAL,
        description="Aspect category covered by this sub-question.",
    )
    search_queries: list[LLMSearchQueryItem] = Field(
        default_factory=list,
        description="Academic search queries for this sub-question.",
    )


class LLMSteelGradeMapping(BaseModel):
    """Internal LLM output schema for additional GOST steel/alloy grades not in dictionary."""

    model_config = ConfigDict(from_attributes=True)

    gost_grade: str = Field(description="GOST steel or alloy grade designation found in topic.")
    analogues: list[str] = Field(
        default_factory=list,
        description="Closest international analogues (AISI/ASTM, EN/DIN, JIS, UNS).",
    )
    notes: str | None = Field(
        default=None,
        description="Brief metallurgical equivalence note.",
    )


class LLMGeneratedPlan(BaseModel):
    """Internal LLM structured output schema containing only LLM-generated plan fields."""

    model_config = ConfigDict(from_attributes=True)

    sub_questions: list[LLMSubQuestion] = Field(
        default_factory=list,
        description="Complementary sub-questions decomposing the research topic.",
    )
    additional_steel_grade_mappings: list[LLMSteelGradeMapping] = Field(
        default_factory=list,
        description="Additional GOST grades from topic not already listed in dictionary hints.",
    )


def _collapse_whitespace(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def _normalize_languages(languages: list[str] | None) -> list[str]:
    if not languages:
        return list(_SUPPORTED_LANGUAGES)

    normalized: list[str] = []
    seen: set[str] = set()
    for lang in languages:
        code = lang.strip().lower()
        if code in _SUPPORTED_LANGUAGE_SET and code not in seen:
            seen.add(code)
            normalized.append(code)

    return normalized or list(_SUPPORTED_LANGUAGES)


def _convert_llm_grade_mappings(
    raw_mappings: list[LLMSteelGradeMapping],
) -> list[SteelGradeMapping]:
    converted: list[SteelGradeMapping] = []
    for item in raw_mappings:
        grade = _collapse_whitespace(item.gost_grade)
        if not grade:
            continue
        analogues = [_collapse_whitespace(a) for a in item.analogues]
        analogues = [a for a in analogues if a]
        if not analogues:
            continue
        notes = _collapse_whitespace(item.notes) if item.notes else None
        converted.append(
            SteelGradeMapping(
                gost_grade=grade,
                analogues=analogues,
                source=SteelGradeSource.LLM_INFERRED,
                notes=notes or None,
            )
        )
    return converted


class SearchPlanAgent:
    """Decomposes a metallurgy research topic into a validated multilingual SearchPlan."""

    def __init__(
        self,
        inference_client: InferenceClient,
        *,
        temperature: float | None = None,
        enable_thinking: bool | None = None,
        min_sub_questions: int | None = None,
        max_sub_questions: int | None = None,
        min_queries_per_subquestion: int | None = None,
        max_queries_per_subquestion: int | None = None,
    ) -> None:
        self.inference_client = inference_client
        self.temperature = settings.planner_temperature if temperature is None else temperature
        self.enable_thinking = (
            settings.llm_enable_thinking if enable_thinking is None else enable_thinking
        )
        self.min_sub_questions = (
            settings.planner_min_sub_questions if min_sub_questions is None else min_sub_questions
        )
        self.max_sub_questions = (
            settings.planner_max_sub_questions if max_sub_questions is None else max_sub_questions
        )
        self.min_queries_per_subquestion = (
            settings.planner_min_queries_per_subquestion
            if min_queries_per_subquestion is None
            else min_queries_per_subquestion
        )
        self.max_queries_per_subquestion = (
            settings.planner_max_queries_per_subquestion
            if max_queries_per_subquestion is None
            else max_queries_per_subquestion
        )

        if self.min_sub_questions < 1 or self.min_sub_questions > self.max_sub_questions:
            raise SearchPlanValidationError(
                "Invalid sub-question bounds: "
                f"min={self.min_sub_questions}, max={self.max_sub_questions}"
            )
        if (
            self.min_queries_per_subquestion < 1
            or self.min_queries_per_subquestion > self.max_queries_per_subquestion
        ):
            raise SearchPlanValidationError(
                "Invalid queries-per-subquestion bounds: "
                f"min={self.min_queries_per_subquestion}, max={self.max_queries_per_subquestion}"
            )

    def _build_messages(
        self,
        *,
        query: str,
        languages: list[str],
        dictionary_mappings: list[SteelGradeMapping],
        year_from: int | None,
        year_to: int | None,
        publication_types: list[str] | None,
    ) -> list[dict[str, str]]:
        aspects_list = ", ".join(aspect.value for aspect in SubQuestionAspect)
        lang_desc = ", ".join(languages)

        if languages == ["en"]:
            language_rule = (
                "Generate search queries STRICTLY in English ('en') only. "
                "Do NOT produce Russian ('ru') queries."
            )
        elif languages == ["ru"]:
            language_rule = (
                "Generate search queries STRICTLY in Russian ('ru') only. "
                "Do NOT produce English ('en') queries."
            )
        else:
            language_rule = (
                "Generate academic search queries covering BOTH Russian ('ru') and English ('en'). "
                "Each sub-question should include complementary queries in both 'ru' and 'en'."
            )

        system_prompt = (
            "You are a senior metallurgical R&D strategist and scientific literature search planner.\n"
            "Your task is to decompose a metallurgy research topic into complementary, testable "
            "sub-questions and formulate precise academic search queries.\n\n"
            "Rules:\n"
            f"1. Produce between {self.min_sub_questions} and {self.max_sub_questions} complementary "
            "sub-questions covering distinct metallurgical aspects: process stages, physico-chemical "
            f"mechanisms, defects/properties, materials/chemistry, and modeling methods ({aspects_list}).\n"
            f"2. For each sub-question, generate between {self.min_queries_per_subquestion} and "
            f"{self.max_queries_per_subquestion} concise, high-precision academic search queries "
            "suitable for scientific databases (OpenAlex, Semantic Scholar, Crossref, ArXiv).\n"
            f"3. Allowed query languages: [{lang_desc}]. {language_rule}\n"
            "4. Never duplicate search queries within a sub-question or across sub-questions.\n"
            "5. When verified GOST steel/alloy grade analogues are provided in the prompt, use those "
            "exact international analogues (AISI/ASTM, EN/DIN, JIS, UNS) in English search queries, "
            "and do NOT repeat those verified grades in additional_steel_grade_mappings.\n"
            "6. Only populate additional_steel_grade_mappings if the topic explicitly mentions a rare "
            "GOST grade not covered by the verified dictionary hints. If no GOST grades appear in the "
            "topic, return an empty list [] and do NOT invent steel grades."
        )

        user_lines: list[str] = [
            f"Research topic: {query}",
            f"Allowed languages: {lang_desc}",
        ]

        if year_from is not None or year_to is not None:
            from_str = str(year_from) if year_from is not None else "open"
            to_str = str(year_to) if year_to is not None else "present"
            user_lines.append(f"Target publication year window: {from_str}..{to_str}")

        if publication_types:
            cleaned_types = [_collapse_whitespace(t) for t in publication_types if t.strip()]
            if cleaned_types:
                user_lines.append(f"Target publication types: {', '.join(cleaned_types)}")

        if dictionary_mappings:
            user_lines.append(
                "\nVerified GOST steel/alloy grade mappings from dictionary "
                "(use these exact analogues in English search queries):"
            )
            for mapping in dictionary_mappings:
                analogues_str = ", ".join(mapping.analogues)
                note_suffix = f" ({mapping.notes})" if mapping.notes else ""
                user_lines.append(f"- {mapping.gost_grade} -> {analogues_str}{note_suffix}")
        else:
            user_lines.append(
                "\nNo dictionary GOST grades were detected in the topic. "
                "Add entries to additional_steel_grade_mappings ONLY if the topic explicitly "
                "mentions a rare GOST grade; otherwise return []."
            )

        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "\n".join(user_lines)},
        ]

    def _post_process_sub_questions(
        self,
        raw_sub_questions: list[LLMSubQuestion],
        allowed_languages: list[str],
    ) -> list[SubQuestionPlan]:
        allowed_set = set(allowed_languages)
        non_empty_raw = [sq for sq in raw_sub_questions if _collapse_whitespace(sq.sub_question)][
            : self.max_sub_questions
        ]

        if len(non_empty_raw) < self.min_sub_questions:
            raise SearchPlanValidationError(
                f"Expected at least {self.min_sub_questions} non-empty sub-questions, "
                f"got {len(non_empty_raw)}"
            )

        global_seen_queries: set[str] = set()
        cleaned_sub_questions: list[SubQuestionPlan] = []

        for raw_sq in non_empty_raw:
            sq_text = _collapse_whitespace(raw_sq.sub_question)
            cleaned_queries: list[SearchQueryItem] = []

            for raw_q in raw_sq.search_queries:
                q_text = _collapse_whitespace(raw_q.query)
                if not q_text:
                    continue
                lang = raw_q.language.strip().lower()
                if lang not in allowed_set:
                    continue
                dedup_key = q_text.casefold()
                if dedup_key in global_seen_queries:
                    continue

                global_seen_queries.add(dedup_key)
                cleaned_queries.append(
                    SearchQueryItem(
                        query=q_text,
                        language=cast(Literal["ru", "en"], lang),
                    )
                )
                if len(cleaned_queries) >= self.max_queries_per_subquestion:
                    break

            if len(cleaned_queries) < self.min_queries_per_subquestion:
                raise SearchPlanValidationError(
                    f"Sub-question '{sq_text}' has {len(cleaned_queries)} valid queries after "
                    f"language filtering and deduplication; minimum required is "
                    f"{self.min_queries_per_subquestion}"
                )

            cleaned_sub_questions.append(
                SubQuestionPlan(
                    sub_question=sq_text,
                    aspect=raw_sq.aspect,
                    search_queries=cleaned_queries,
                )
            )

        present_languages = {
            item.language for sq in cleaned_sub_questions for item in sq.search_queries
        }
        missing_languages = [lang for lang in allowed_languages if lang not in present_languages]
        if missing_languages:
            raise SearchPlanValidationError(
                "Generated plan is missing required query language(s): "
                f"{', '.join(missing_languages)}"
            )

        return cleaned_sub_questions

    async def generate(
        self,
        *,
        topic_id: UUID,
        query: str,
        languages: list[str] | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        publication_types: list[str] | None = None,
    ) -> SearchPlan:
        """Generate and validate a structured SearchPlan for a metallurgical topic."""
        cleaned_query = _collapse_whitespace(query)
        if not cleaned_query:
            raise SearchPlanValidationError("Topic query must not be empty")

        normalized_languages = _normalize_languages(languages)
        dictionary_mappings = extract_gost_grades(cleaned_query)

        messages = self._build_messages(
            query=cleaned_query,
            languages=normalized_languages,
            dictionary_mappings=dictionary_mappings,
            year_from=year_from,
            year_to=year_to,
            publication_types=publication_types,
        )

        try:
            llm_plan = await self.inference_client.chat_structured(
                messages=messages,
                response_model=LLMGeneratedPlan,
                temperature=self.temperature,
                enable_thinking=self.enable_thinking,
                priority="background",
            )
        except InferenceClientError:
            raise
        except ValidationError as exc:
            raise SearchPlanValidationError(
                f"LLM returned invalid search plan structure: {exc}"
            ) from exc

        cleaned_sub_questions = self._post_process_sub_questions(
            llm_plan.sub_questions,
            normalized_languages,
        )
        llm_grade_mappings = _convert_llm_grade_mappings(llm_plan.additional_steel_grade_mappings)
        merged_grade_mappings = merge_steel_grade_mappings(dictionary_mappings, llm_grade_mappings)

        return SearchPlan(
            topic_id=topic_id,
            sub_questions=cleaned_sub_questions,
            steel_grade_mappings=merged_grade_mappings,
            approved=False,
            error=None,
            generated_at=datetime.now(UTC),
        )
