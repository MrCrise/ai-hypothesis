from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field


class AccessStatus(StrEnum):
    METADATA_ONLY = "metadata_only"
    FULL_TEXT = "full_text"
    ABSTRACT_ONLY = "abstract_only"
    INTERNAL = "internal"


class PaperMetadata(BaseModel):
    paper_id: UUID
    doi: str | None = None
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    source: str
    abstract: str | None = None
    access_status: AccessStatus
    pdf_url: str | None = None
    s3_key: str | None = None
    is_relevant: bool | None = None
    relevance_reason: str | None = None
    manual_override: bool = False
    parse_status: str = "pending"
    parse_error: str | None = None


class PaperStatusResponse(BaseModel):
    paper_id: UUID
    parse_status: str
    parse_error: str | None = None


class FunnelStats(BaseModel):
    found_total: int
    after_dedup: int
    relevant: int
    with_full_text: int
