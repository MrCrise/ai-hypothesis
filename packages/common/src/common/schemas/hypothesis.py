from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class HypothesisType(StrEnum):
    PROCESS_PARAMETER = "process_parameter"
    CHEMICAL_COMPOSITION = "chemical_composition"
    THERMAL_TREATMENT = "thermal_treatment"
    KNOWN_MEASURES_COMBO = "known_measures_combo"
    CROSS_DOMAIN_TRANSFER = "cross_domain_transfer"
    CONTRADICTION_RESOLUTION = "contradiction_resolution"
    NEW_MECHANISM = "new_mechanism"


class NoveltyVerdict(StrEnum):
    PUBLISHED = "published"
    PARTIALLY_STUDIED = "partially_studied"
    NO_ANALOGUES = "no_analogues"


class VerificationType(StrEnum):
    CALCULATION = "calculation"
    MODELING = "modeling"
    LAB_EXPERIMENT = "lab_experiment"
    PILOT_HEAT = "pilot_heat"


class VerificationPlan(BaseModel):
    verification_type: VerificationType
    measurable_metric: NonEmptyStr
    estimated_effort: NonEmptyStr


class SourceCitation(BaseModel):
    paper_id: UUID
    chunk_id: UUID
    title: NonEmptyStr
    section_or_page: NonEmptyStr
    section: str | None = None
    page: int | None = None
    quote: NonEmptyStr


class SupportingClaim(BaseModel):
    claim: NonEmptyStr
    citation: SourceCitation


class NearestWork(BaseModel):
    title: NonEmptyStr
    doi_or_patent_id: str | None = None
    difference_explanation: NonEmptyStr


class HypothesisSchema(BaseModel):
    hypothesis_id: UUID
    topic_id: UUID
    statement: NonEmptyStr
    hypothesis_type: HypothesisType
    mechanism: NonEmptyStr
    supporting_claims: list[SupportingClaim] = Field(min_length=2, max_length=5)
    addressed_gap_id: UUID | NonEmptyStr
    verification_method: NonEmptyStr
    verification_plan: VerificationPlan
    verifiability_score: int = Field(ge=1, le=5)
    verifiability_requirements: NonEmptyStr
    novelty_verdict: NoveltyVerdict
    # К-5 / ФТ-20: допускается от 0 до 5 ближайших работ (например, при вердикте no_analogues
    # или ограниченном корпусе); целевой минимум (3 работы) контролируется на уровне
    # бизнес-логики и формирования отчёта.
    nearest_works: list[NearestWork] = Field(default_factory=list, max_length=5)
    expected_effect: NonEmptyStr
    risks_and_limitations: NonEmptyStr
    rank_score: float = 0.0
    score_breakdown: dict[str, float] | None = None
    expert_rejected: bool = False
    expert_comment: str | None = None
