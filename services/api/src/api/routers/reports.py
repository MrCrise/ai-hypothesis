import asyncio
import threading
from io import BytesIO
from pathlib import Path
from typing import Literal
from uuid import UUID
from xml.sax.saxutils import escape

from common.db.models import PaperModel, TopicModel, TopicOverviewModel, TopicPaperModel
from common.db.session import get_db_session
from common.db.topic_results import topic_hypotheses
from docx import Document
from fastapi import APIRouter, Depends, HTTPException, Response
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/topics/{topic_id}/reports", tags=["reports"])
Format = Literal["docx", "pdf"]
MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}
_FONT_NAME = "ReportRoboto"
_FONT_LOCK = threading.Lock()


def _ensure_report_font() -> str:
    if _FONT_NAME in pdfmetrics.getRegisteredFontNames():
        return _FONT_NAME
    with _FONT_LOCK:
        if _FONT_NAME not in pdfmetrics.getRegisteredFontNames():
            font = Path(__file__).resolve().parents[1] / "fonts" / "Roboto-Regular.ttf"
            pdfmetrics.registerFont(TTFont(_FONT_NAME, str(font)))
    return _FONT_NAME


def render_report(lines: list[str], fmt: Format) -> bytes:
    output = BytesIO()
    if fmt == "docx":
        doc = Document()
        doc.add_heading(lines[0], 0)
        for line in lines[1:]:
            doc.add_paragraph(line)
        doc.save(output)
    else:
        font_name = _ensure_report_font()
        style = ParagraphStyle("body", fontName=font_name, fontSize=11, leading=15, spaceAfter=6)
        SimpleDocTemplate(output).build(
            [Paragraph(escape(line).replace("\n", "<br/>"), style) for line in lines]
        )
    return output.getvalue()


@router.get("/export", response_class=Response)
async def export_report(
    topic_id: UUID, format: Format = "docx", session: AsyncSession = Depends(get_db_session)
) -> Response:
    await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    topic = await session.get(TopicModel, topic_id)
    if topic is None:
        raise HTTPException(404, "Topic not found")
    if topic.stage != "completed":
        raise HTTPException(409, "Topic processing is not complete")
    overview = await session.scalar(
        select(TopicOverviewModel).where(TopicOverviewModel.topic_id == topic_id)
    )
    papers = (
        await session.execute(
            select(PaperModel.title, PaperModel.access_status, TopicPaperModel.is_relevant)
            .join(TopicPaperModel, TopicPaperModel.paper_id == PaperModel.id)
            .where(TopicPaperModel.topic_id == topic_id)
            .order_by(PaperModel.title, PaperModel.id)
        )
    ).all()
    hypotheses = await topic_hypotheses(session, topic_id)
    relevant = [p for p in papers if p.is_relevant]
    full = sum(p.access_status in {"full_text", "internal"} for p in relevant)
    lines = [
        topic.query,
        "Воронка отбора",
        f"Найдено: {max(topic.found_raw_count, len(papers))}. После дедупликации: {len(papers)}. Релевантных: {len(relevant)}. С полным текстом: {full}.",
        "Обзор",
        overview.summary if overview and overview.summary else "Обзор отсутствует.",
        "Гипотезы",
    ]
    if not hypotheses:
        lines.append("Подтверждённых гипотез нет.")
    for h in hypotheses:
        lines.extend(
            [
                h.statement,
                h.mechanism,
                f"Ранг: {h.rank_score:g}. Новизна: {h.novelty_verdict.value}.",
                h.expected_effect,
                f"Тип гипотезы: {h.hypothesis_type.value}. Пробел: {h.addressed_gap_id}.",
                h.verification_method,
                f"Метрика: {h.verification_plan.measurable_metric}. Трудоёмкость: {h.verification_plan.estimated_effort}.",
                f"Проверяемость: {h.verifiability_score}/5. {h.verifiability_requirements}",
                *(
                    f"{work.title} ({work.doi_or_patent_id or 'без идентификатора'}): {work.difference_explanation}"
                    for work in h.nearest_works
                ),
                h.risks_and_limitations,
            ]
        )
        for claim in h.supporting_claims:
            c = claim.citation
            lines.extend(
                [claim.claim, f"{c.title}, {c.section_or_page}: «{c.quote}» [{c.chunk_id}]"]
            )
    lines.extend(["Источники", *(f"{p.title} — {p.access_status}" for p in papers)])
    await session.commit()
    return Response(
        await asyncio.to_thread(render_report, lines, format),
        media_type=MEDIA[format],
        headers={"Content-Disposition": f'attachment; filename="report-{topic_id}.{format}"'},
    )
