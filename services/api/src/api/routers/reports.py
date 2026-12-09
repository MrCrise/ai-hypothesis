import asyncio
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Literal
from uuid import UUID
from xml.sax.saxutils import escape

from common.db.models import PaperModel, TopicModel, TopicOverviewModel, TopicPaperModel
from common.db.session import get_db_session
from common.db.topic_results import topic_hypotheses
from common.schemas.hypothesis import HypothesisSchema
from docx import Document
from fastapi import APIRouter, Depends, HTTPException, Response
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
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

_ACCESS_LABELS = {
    "full_text": "Полный текст (full_text)",
    "internal": "Внутренний документ (internal)",
    "abstract_only": "Только аннотация (abstract_only)",
    "metadata_only": "Только метаданные (metadata_only)",
}

_NOVELTY_LABELS = {
    "published": "Опубликовано (published)",
    "partially_studied": "Частично изучено (partially_studied)",
    "no_analogues": "Аналогов не найдено (no_analogues)",
}


@dataclass(frozen=True, slots=True)
class ReportPaper:
    title: str
    access_status: str
    is_relevant: bool


@dataclass(frozen=True, slots=True)
class ReportData:
    topic_id: UUID
    query: str
    generated_at: str
    found_total: int
    after_dedup: int
    relevant_count: int
    full_text_count: int
    overview_summary: str
    hypotheses: list[HypothesisSchema]
    papers: list[ReportPaper]


def _ensure_report_font() -> str:
    if _FONT_NAME in pdfmetrics.getRegisteredFontNames():
        return _FONT_NAME
    with _FONT_LOCK:
        if _FONT_NAME not in pdfmetrics.getRegisteredFontNames():
            font = Path(__file__).resolve().parents[1] / "fonts" / "Roboto-Regular.ttf"
            pdfmetrics.registerFont(TTFont(_FONT_NAME, str(font)))
    return _FONT_NAME


def _pdf_text(value: str) -> str:
    return escape(value).replace("\n", "<br/>")


def render_report(lines: list[str], fmt: Format) -> bytes:
    """Render a plain line-based report (preserved for simple callers and tests)."""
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
        SimpleDocTemplate(output).build([Paragraph(_pdf_text(line), style) for line in lines])
    return output.getvalue()


def _render_structured_docx(data: ReportData) -> bytes:
    doc = Document()
    doc.add_heading(data.query, level=0)
    doc.add_paragraph(
        f"Идентификатор темы: {data.topic_id} | Дата отчёта (UTC): {data.generated_at}"
    )

    doc.add_heading("Воронка отбора", level=1)
    funnel_table = doc.add_table(rows=2, cols=4)
    funnel_table.style = "Table Grid"
    headers = ["Найдено", "После дедупликации", "Релевантных", "С полным текстом"]
    values = [
        str(data.found_total),
        str(data.after_dedup),
        str(data.relevant_count),
        str(data.full_text_count),
    ]
    for col, (header, val) in enumerate(zip(headers, values, strict=True)):
        funnel_table.cell(0, col).text = header
        funnel_table.cell(1, col).text = val

    doc.add_heading("Обзор", level=1)
    doc.add_paragraph(data.overview_summary)

    doc.add_heading("Гипотезы", level=1)
    if not data.hypotheses:
        doc.add_paragraph("Подтверждённых гипотез нет.")
    else:
        summary_table = doc.add_table(rows=len(data.hypotheses) + 1, cols=5)
        summary_table.style = "Table Grid"
        for col, header in enumerate(["№", "Формулировка", "Новизна", "Проверяемость", "Ранг"]):
            summary_table.cell(0, col).text = header
        for row_idx, h in enumerate(data.hypotheses, start=1):
            summary_table.cell(row_idx, 0).text = str(row_idx)
            summary_table.cell(row_idx, 1).text = h.statement
            summary_table.cell(row_idx, 2).text = _NOVELTY_LABELS.get(
                h.novelty_verdict.value, h.novelty_verdict.value
            )
            summary_table.cell(row_idx, 3).text = f"{h.verifiability_score}/5"
            summary_table.cell(row_idx, 4).text = f"{h.rank_score:.3f}"

        for idx, h in enumerate(data.hypotheses, start=1):
            doc.add_heading(f"Гипотеза {idx}. {h.statement}", level=2)
            doc.add_paragraph(
                f"Ранг: {h.rank_score:g}. Тип: {h.hypothesis_type.value}. "
                f"Новизна: {_NOVELTY_LABELS.get(h.novelty_verdict.value, h.novelty_verdict.value)}. "
                f"Пробел: {h.addressed_gap_id}."
            )
            doc.add_paragraph(f"Механизм: {h.mechanism}")
            doc.add_paragraph(f"Ожидаемый эффект: {h.expected_effect}")
            doc.add_paragraph(
                f"План проверки ({h.verification_plan.verification_type.value}): "
                f"{h.verification_method}. Метрика: {h.verification_plan.measurable_metric}. "
                f"Трудоёмкость: {h.verification_plan.estimated_effort}. "
                f"Проверяемость: {h.verifiability_score}/5 ({h.verifiability_requirements})."
            )
            doc.add_paragraph(f"Риски и ограничения: {h.risks_and_limitations}")
            if h.nearest_works:
                doc.add_paragraph("Ближайшие работы и аналоги:")
                seen_works: set[tuple[str, str | None]] = set()
                for work in h.nearest_works:
                    key = (work.title, work.doi_or_patent_id)
                    if key in seen_works:
                        continue
                    seen_works.add(key)
                    doc.add_paragraph(
                        f"• {work.title} ({work.doi_or_patent_id or 'без идентификатора'}): "
                        f"{work.difference_explanation}"
                    )
            doc.add_paragraph("Доказательная база и цитаты:")
            for claim in h.supporting_claims:
                c = claim.citation
                doc.add_paragraph(f"• Утверждение: {claim.claim}")
                doc.add_paragraph(
                    f"  Цитата ({c.title}, {c.section_or_page}): «{c.quote}» [{c.chunk_id}]"
                )

    doc.add_heading("Источники", level=1)
    if not data.papers:
        doc.add_paragraph("Источники отсутствуют.")
    else:
        src_table = doc.add_table(rows=len(data.papers) + 1, cols=3)
        src_table.style = "Table Grid"
        for col, header in enumerate(["Название источника", "Статус доступа", "Релевантность"]):
            src_table.cell(0, col).text = header
        for row_idx, p in enumerate(data.papers, start=1):
            src_table.cell(row_idx, 0).text = p.title
            src_table.cell(row_idx, 1).text = _ACCESS_LABELS.get(p.access_status, p.access_status)
            src_table.cell(row_idx, 2).text = "Да" if p.is_relevant else "Нет"

    output = BytesIO()
    doc.save(output)
    return output.getvalue()


def _render_structured_pdf(data: ReportData) -> bytes:
    font_name = _ensure_report_font()
    styles = {
        "title": ParagraphStyle(
            "title",
            fontName=font_name,
            fontSize=16,
            leading=20,
            spaceAfter=6,
            textColor=colors.HexColor("#0f172a"),
        ),
        "meta": ParagraphStyle(
            "meta",
            fontName=font_name,
            fontSize=8.5,
            leading=11,
            spaceAfter=10,
            textColor=colors.HexColor("#475569"),
        ),
        "h1": ParagraphStyle(
            "h1",
            fontName=font_name,
            fontSize=13,
            leading=16,
            spaceBefore=10,
            spaceAfter=6,
            textColor=colors.HexColor("#1e3a8a"),
        ),
        "h2": ParagraphStyle(
            "h2",
            fontName=font_name,
            fontSize=11,
            leading=14,
            spaceBefore=8,
            spaceAfter=4,
            textColor=colors.HexColor("#0f172a"),
        ),
        "body": ParagraphStyle("body", fontName=font_name, fontSize=9.5, leading=13, spaceAfter=4),
        "cell": ParagraphStyle("cell", fontName=font_name, fontSize=8.5, leading=11),
        "cell_hdr": ParagraphStyle(
            "cell_hdr",
            fontName=font_name,
            fontSize=8.5,
            leading=11,
            textColor=colors.HexColor("#0f172a"),
        ),
        "quote": ParagraphStyle(
            "quote",
            fontName=font_name,
            fontSize=8.5,
            leading=11.5,
            leftIndent=8,
            spaceAfter=4,
            textColor=colors.HexColor("#334155"),
            backColor=colors.HexColor("#f1f5f9"),
            borderPadding=4,
        ),
    }

    table_style = TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]
    )

    story: list[Any] = [
        Paragraph(_pdf_text(data.query), styles["title"]),
        Paragraph(
            _pdf_text(
                f"Идентификатор темы: {data.topic_id} | Дата отчёта (UTC): {data.generated_at}"
            ),
            styles["meta"],
        ),
        Paragraph("Воронка отбора", styles["h1"]),
    ]

    funnel_rows = [
        [
            Paragraph(h, styles["cell_hdr"])
            for h in ("Найдено", "После дедупликации", "Релевантных", "С полным текстом")
        ],
        [
            Paragraph(str(v), styles["cell"])
            for v in (data.found_total, data.after_dedup, data.relevant_count, data.full_text_count)
        ],
    ]
    funnel_tbl = Table(funnel_rows, colWidths=[42 * mm, 44 * mm, 42 * mm, 42 * mm])
    funnel_tbl.setStyle(table_style)
    story.extend([funnel_tbl, Spacer(1, 6)])

    story.append(Paragraph("Обзор", styles["h1"]))
    story.append(Paragraph(_pdf_text(data.overview_summary), styles["body"]))

    story.append(Paragraph("Гипотезы", styles["h1"]))
    if not data.hypotheses:
        story.append(Paragraph("Подтверждённых гипотез нет.", styles["body"]))
    else:
        sum_rows = [
            [
                Paragraph(h, styles["cell_hdr"])
                for h in ("№", "Формулировка", "Новизна", "Проверяемость", "Ранг")
            ]
        ]
        for idx, h in enumerate(data.hypotheses, start=1):
            sum_rows.append(
                [
                    Paragraph(str(idx), styles["cell"]),
                    Paragraph(_pdf_text(h.statement), styles["cell"]),
                    Paragraph(
                        _pdf_text(
                            _NOVELTY_LABELS.get(h.novelty_verdict.value, h.novelty_verdict.value)
                        ),
                        styles["cell"],
                    ),
                    Paragraph(f"{h.verifiability_score}/5", styles["cell"]),
                    Paragraph(f"{h.rank_score:.3f}", styles["cell"]),
                ]
            )
        sum_tbl = Table(
            sum_rows, colWidths=[10 * mm, 78 * mm, 38 * mm, 26 * mm, 18 * mm], repeatRows=1
        )
        sum_tbl.setStyle(table_style)
        story.extend([sum_tbl, Spacer(1, 6)])

        for idx, h in enumerate(data.hypotheses, start=1):
            story.append(Paragraph(_pdf_text(f"Гипотеза {idx}. {h.statement}"), styles["h2"]))
            story.append(
                Paragraph(
                    _pdf_text(
                        f"Ранг: {h.rank_score:g}. Тип: {h.hypothesis_type.value}. "
                        f"Новизна: {_NOVELTY_LABELS.get(h.novelty_verdict.value, h.novelty_verdict.value)}. "
                        f"Пробел: {h.addressed_gap_id}."
                    ),
                    styles["body"],
                )
            )
            story.append(Paragraph(_pdf_text(f"Механизм: {h.mechanism}"), styles["body"]))
            story.append(
                Paragraph(_pdf_text(f"Ожидаемый эффект: {h.expected_effect}"), styles["body"])
            )
            story.append(
                Paragraph(
                    _pdf_text(
                        f"План проверки ({h.verification_plan.verification_type.value}): "
                        f"{h.verification_method}. Метрика: {h.verification_plan.measurable_metric}. "
                        f"Трудоёмкость: {h.verification_plan.estimated_effort}. "
                        f"Проверяемость: {h.verifiability_score}/5 ({h.verifiability_requirements})."
                    ),
                    styles["body"],
                )
            )
            story.append(
                Paragraph(
                    _pdf_text(f"Риски и ограничения: {h.risks_and_limitations}"), styles["body"]
                )
            )
            if h.nearest_works:
                seen_works_pdf: set[tuple[str, str | None]] = set()
                for work in h.nearest_works:
                    key = (work.title, work.doi_or_patent_id)
                    if key in seen_works_pdf:
                        continue
                    seen_works_pdf.add(key)
                    story.append(
                        Paragraph(
                            _pdf_text(
                                f"Ближайшая работа: {work.title} "
                                f"({work.doi_or_patent_id or 'без идентификатора'}): "
                                f"{work.difference_explanation}"
                            ),
                            styles["body"],
                        )
                    )
            for claim in h.supporting_claims:
                c = claim.citation
                story.append(Paragraph(_pdf_text(f"Обоснование: {claim.claim}"), styles["body"]))
                story.append(
                    Paragraph(
                        _pdf_text(f"{c.title}, {c.section_or_page}: «{c.quote}» [{c.chunk_id}]"),
                        styles["quote"],
                    )
                )

    story.append(Paragraph("Источники", styles["h1"]))
    if not data.papers:
        story.append(Paragraph("Источники отсутствуют.", styles["body"]))
    else:
        src_rows = [
            [
                Paragraph(h, styles["cell_hdr"])
                for h in ("Название источника", "Статус доступа", "Релевантность")
            ]
        ]
        for p in data.papers:
            src_rows.append(
                [
                    Paragraph(_pdf_text(p.title), styles["cell"]),
                    Paragraph(
                        _pdf_text(_ACCESS_LABELS.get(p.access_status, p.access_status)),
                        styles["cell"],
                    ),
                    Paragraph("Да" if p.is_relevant else "Нет", styles["cell"]),
                ]
            )
        src_tbl = Table(src_rows, colWidths=[96 * mm, 52 * mm, 22 * mm], repeatRows=1)
        src_tbl.setStyle(table_style)
        story.append(src_tbl)

    output = BytesIO()
    SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
    ).build(story)
    return output.getvalue()


def render_structured_report(data: ReportData, fmt: Format) -> bytes:
    if fmt == "docx":
        return _render_structured_docx(data)
    return _render_structured_pdf(data)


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
    papers_rows = (
        await session.execute(
            select(PaperModel.title, PaperModel.access_status, TopicPaperModel.is_relevant)
            .join(TopicPaperModel, TopicPaperModel.paper_id == PaperModel.id)
            .where(TopicPaperModel.topic_id == topic_id)
            .order_by(PaperModel.title, PaperModel.id)
        )
    ).all()
    hypotheses = await topic_hypotheses(session, topic_id)
    papers = [
        ReportPaper(title=p.title, access_status=p.access_status, is_relevant=bool(p.is_relevant))
        for p in papers_rows
    ]
    relevant = [p for p in papers if p.is_relevant]
    full = sum(p.access_status in {"full_text", "internal"} for p in relevant)
    report = ReportData(
        topic_id=topic.id,
        query=topic.query,
        generated_at=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        found_total=max(topic.found_raw_count, len(papers)),
        after_dedup=len(papers),
        relevant_count=len(relevant),
        full_text_count=full,
        overview_summary=(
            overview.summary if overview and overview.summary else "Обзор отсутствует."
        ),
        hypotheses=hypotheses,
        papers=papers,
    )
    await session.commit()
    return Response(
        await asyncio.to_thread(render_structured_report, report, format),
        media_type=MEDIA[format],
        headers={"Content-Disposition": f'attachment; filename="report-{topic_id}.{format}"'},
    )
