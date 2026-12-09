import re
from pathlib import PurePosixPath
from uuid import UUID, uuid4

from common.db.models import PaperModel, TopicModel, TopicPaperModel
from common.db.session import get_db_session
from common.schemas.paper import (
    AccessStatus,
    FunnelStats,
    PaperMetadata,
    PaperStatusResponse,
)
from common.storage.s3 import s3_storage
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.services.ingestion_pipeline import run_ingestion_pipeline

router = APIRouter(prefix="/topics/{topic_id}/corpus", tags=["corpus"])

MAX_FILE_SIZE = 50 * 1024 * 1024


@router.get("/funnel", response_model=FunnelStats)
async def get_funnel_stats(
    topic_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> FunnelStats:
    topic = await session.get(TopicModel, topic_id)
    if not topic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Topic not found",
        )

    stmt = (
        select(
            func.count(TopicPaperModel.paper_id).label("total"),
            func.count(TopicPaperModel.paper_id)
            .filter(TopicPaperModel.is_relevant.is_(True))
            .label("relevant"),
            func.count(TopicPaperModel.paper_id)
            .filter(
                TopicPaperModel.is_relevant.is_(True),
                PaperModel.access_status.in_(["full_text", "internal"]),
            )
            .label("with_full_text"),
        )
        .join(PaperModel, TopicPaperModel.paper_id == PaperModel.id)
        .where(TopicPaperModel.topic_id == topic_id)
    )

    result = await session.execute(stmt)
    row = result.one()
    after_dedup = row.total or 0
    relevant = row.relevant or 0
    with_full_text = row.with_full_text or 0
    found_total = max(topic.found_raw_count or 0, after_dedup)

    return FunnelStats(
        found_total=found_total,
        after_dedup=after_dedup,
        relevant=relevant,
        with_full_text=with_full_text,
    )


@router.post("/upload", response_model=PaperMetadata, status_code=status.HTTP_201_CREATED)
async def upload_internal_document(
    topic_id: UUID,
    background_tasks: BackgroundTasks,
    title: str = Form(...),
    is_internal: bool = Form(True),
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_db_session),
) -> PaperMetadata:
    topic = await session.get(TopicModel, topic_id)
    if not topic:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Topic not found",
        )

    raw_name = (file.filename or "doc").strip()
    base_name = PurePosixPath(raw_name).name
    safe_name = re.sub(r"[^\w.\-а-яА-ЯёЁ]", "_", base_name)
    lower_filename = safe_name.lower()
    if not lower_filename.endswith((".pdf", ".docx")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file format. Only PDF and DOCX files are allowed.",
        )

    if file.size is not None and file.size > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="File exceeds maximum allowed size of 50 MB.",
        )

    content = await file.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="File exceeds maximum allowed size of 50 MB.",
        )

    if lower_filename.endswith(".pdf") and not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid PDF file format (invalid magic bytes).",
        )
    elif lower_filename.endswith(".docx") and not content.startswith(b"PK\x03\x04"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid DOCX file format (not a valid zip/OOXML archive).",
        )

    paper_id = uuid4()
    s3_key = f"{topic_id}/{paper_id}/{safe_name}"

    await s3_storage.upload_bytes(
        key=s3_key,
        data=content,
        content_type=file.content_type or "application/octet-stream",
    )

    access_status = AccessStatus.INTERNAL if is_internal else AccessStatus.FULL_TEXT
    paper = PaperModel(
        id=paper_id,
        title=title,
        source="manual_upload",
        access_status=access_status.value,
        s3_key=s3_key,
        parse_status="pending",
        parse_error=None,
    )
    topic_paper = TopicPaperModel(
        topic_id=topic_id,
        paper_id=paper_id,
        is_relevant=True,
        relevance_reason="Added manually by user",
        manual_override=True,
    )
    session.add_all([paper, topic_paper])
    await session.commit()

    background_tasks.add_task(run_ingestion_pipeline, paper_id=paper.id, filename=safe_name)

    return PaperMetadata(
        paper_id=paper.id,
        title=paper.title,
        source=paper.source,
        access_status=access_status,
        s3_key=paper.s3_key,
        is_relevant=True,
        relevance_reason="Added manually by user",
        manual_override=True,
        parse_status=paper.parse_status,
        parse_error=paper.parse_error,
    )


@router.get("/papers/{paper_id}/status", response_model=PaperStatusResponse)
async def get_paper_status(
    topic_id: UUID,
    paper_id: UUID,
    session: AsyncSession = Depends(get_db_session),
) -> PaperStatusResponse:
    stmt = (
        select(PaperModel)
        .join(TopicPaperModel, TopicPaperModel.paper_id == PaperModel.id)
        .where(TopicPaperModel.topic_id == topic_id, PaperModel.id == paper_id)
    )
    paper = (await session.execute(stmt)).scalar_one_or_none()
    if not paper:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Paper not found in topic",
        )
    return PaperStatusResponse(
        paper_id=paper.id,
        parse_status=paper.parse_status,
        parse_error=paper.parse_error,
    )


@router.post("/papers/{paper_id}/reindex", response_model=PaperStatusResponse)
async def reindex_paper(
    topic_id: UUID,
    paper_id: UUID,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_db_session),
) -> PaperStatusResponse:
    stmt = (
        select(PaperModel)
        .join(TopicPaperModel, TopicPaperModel.paper_id == PaperModel.id)
        .where(TopicPaperModel.topic_id == topic_id, PaperModel.id == paper_id)
        .with_for_update(of=PaperModel)
    )
    paper = (await session.execute(stmt)).scalar_one_or_none()
    if not paper:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Paper not found in topic",
        )

    if paper.parse_status == "processing":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Paper is already processing",
        )

    paper.parse_status = "pending"
    paper.parse_error = None
    await session.commit()

    filename = paper.s3_key.split("/")[-1] if paper.s3_key else "document.pdf"
    background_tasks.add_task(run_ingestion_pipeline, paper_id=paper.id, filename=filename)

    return PaperStatusResponse(
        paper_id=paper.id,
        parse_status=paper.parse_status,
        parse_error=paper.parse_error,
    )
