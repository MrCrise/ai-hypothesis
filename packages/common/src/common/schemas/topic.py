import re
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from common.schemas.hypothesis import NonEmptyStr

_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")

DEFAULT_RANKING_WEIGHTS: dict[str, float] = {
    "novelty": 0.25,
    "verifiability": 0.25,
    "expected_effect": 0.25,
    "verification_cost": 0.25,
}


class TopicChunkResponse(BaseModel):
    chunk_id: UUID
    paper_id: UUID
    title: str
    section: str
    page: int | None
    content: str


class TaskStage(StrEnum):
    PLANNING = "planning"
    AWAITING_PLAN_APPROVAL = "awaiting_plan_approval"
    SEARCHING = "searching"
    FILTERING = "filtering"
    INGESTING = "ingesting"
    OVERVIEW = "overview"
    HYPOTHESES = "hypotheses"
    NOVELTY_CHECK = "novelty_check"
    RANKING = "ranking"
    COMPLETED = "completed"
    FAILED = "failed"


class RankingWeights(BaseModel):
    novelty: float = Field(default=0.25, ge=0.0)
    verifiability: float = Field(default=0.25, ge=0.0)
    expected_effect: float = Field(default=0.25, ge=0.0)
    verification_cost: float = Field(default=0.25, ge=0.0)


class TopicCreateRequest(BaseModel):
    query: NonEmptyStr
    year_from: int | None = None
    year_to: int | None = None
    languages: list[str] = Field(default_factory=lambda: ["ru", "en"])
    publication_types: list[str] = Field(default_factory=list)
    ranking_weights: dict[str, float] | None = None

    @model_validator(mode="after")
    def _validate_year_range(self) -> Self:
        if (
            self.year_from is not None
            and self.year_to is not None
            and self.year_from > self.year_to
        ):
            raise ValueError("year_from must be less than or equal to year_to")
        return self


class SubQuestionAspect(StrEnum):
    PROCESS_STAGE = "process_stage"
    MECHANISM = "mechanism"
    PROPERTIES_DEFECTS = "properties_defects"
    MATERIALS_CHEMISTRY = "materials_chemistry"
    MODELING_METHODS = "modeling_methods"
    GENERAL = "general"


class SearchQueryItem(BaseModel):
    query: NonEmptyStr
    language: Literal["ru", "en"]

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_string(cls, value: Any) -> Any:
        if isinstance(value, str):
            lang = "ru" if _CYRILLIC_RE.search(value) else "en"
            return {"query": value, "language": lang}
        return value

    @field_validator("language", mode="before")
    @classmethod
    def _normalize_language(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class SteelGradeSource(StrEnum):
    DICTIONARY = "dictionary"
    LLM_INFERRED = "llm_inferred"


class SteelGradeMapping(BaseModel):
    gost_grade: NonEmptyStr
    analogues: list[NonEmptyStr] = Field(min_length=1)
    source: SteelGradeSource
    notes: str | None = None


class SubQuestionPlan(BaseModel):
    sub_question: NonEmptyStr
    aspect: SubQuestionAspect = SubQuestionAspect.GENERAL
    search_queries: list[SearchQueryItem] = Field(min_length=1)


class SearchPlan(BaseModel):
    topic_id: UUID
    sub_questions: list[SubQuestionPlan] = Field(default_factory=list)
    steel_grade_mappings: list[SteelGradeMapping] = Field(default_factory=list)
    approved: bool = False
    error: str | None = None
    generated_at: datetime | None = None


class TopicOverviewSchema(BaseModel):
    overview_id: UUID
    topic_id: UUID
    summary: str | None = None
    subtopics: list[dict[str, Any]] = Field(default_factory=list)
    established_findings: list[dict[str, Any]] = Field(default_factory=list)
    contradictions: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TopicGapSchema(BaseModel):
    gap_id: UUID
    topic_id: UUID
    gap_type: NonEmptyStr
    description: NonEmptyStr
    evidence_chunk_ids: list[UUID] = Field(default_factory=list)
    created_at: datetime | None = None


class TopicStatusResponse(BaseModel):
    search_plan: SearchPlan | None = None
    execution_error: str | None = None
    topic_id: UUID
    query: str
    stage: TaskStage
    created_at: datetime
    year_from: int | None = None
    year_to: int | None = None
    languages: list[str] = Field(default_factory=lambda: ["ru", "en"])
    publication_types: list[str] = Field(default_factory=list)
    found_raw_count: int = 0
    ranking_weights: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_RANKING_WEIGHTS))
