"""Индексация разобранных документов: нарезка на чанки, получение эмбеддингов и запись в БД (ФТ-12)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from common.config import settings
from common.db.models import ChunkModel, PaperModel
from common.inference import InferenceClient
from common.schemas.parsed import ParsedChunk, ParsedDocument
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from ingestion.parser.chunker import chunk_document


def build_rag_chunks(doc: ParsedDocument) -> list[ParsedChunk]:
    """Нарезка документа для векторного и полнотекстового индекса."""
    return chunk_document(
        doc,
        max_chars=settings.chunk_max_chars,
        overlap_chars=settings.chunk_overlap_chars,
        split_oversized=True,
        max_table_chars=settings.chunk_max_table_chars,
        use_section_path=True,
        default_section="Без раздела",
    )


async def index_parsed_document(
    session: AsyncSession,
    paper: PaperModel,
    doc: ParsedDocument,
    inference_client: InferenceClient | None = None,
) -> int:
    chunks = build_rag_chunks(doc)
    if not chunks:
        await session.execute(delete(ChunkModel).where(ChunkModel.paper_id == paper.id))
        return 0

    embed_inputs = [
        f"Title: {paper.title or ''}\nSection: {c.section}\n\n{c.content}" for c in chunks
    ]
    if inference_client is not None:
        embeddings = await inference_client.embed_documents(embed_inputs)
    else:
        async with InferenceClient() as client:
            embeddings = await client.embed_documents(embed_inputs)

    for emb in embeddings:
        if len(emb) != settings.embedding_dim:
            raise ValueError(
                f"Expected embedding dimension {settings.embedding_dim}, got {len(emb)}"
            )

    await session.execute(delete(ChunkModel).where(ChunkModel.paper_id == paper.id))

    chunk_models = [
        ChunkModel(
            paper_id=paper.id,
            section=c.section.replace("\x00", ""),
            page=c.page,
            content=c.content.replace("\x00", ""),
            embedding=emb,
        )
        for c, emb in zip(chunks, embeddings, strict=True)
    ]
    session.add_all(chunk_models)
    await session.flush()
    return len(chunk_models)


async def index_paper_chunks(
    session: AsyncSession,
    paper_id: UUID,
    parsed_doc: dict[str, Any],
    inference_client: InferenceClient | None = None,
) -> int:
    paper = await session.get(PaperModel, paper_id)
    if not paper:
        raise ValueError(f"Paper {paper_id} not found")

    doc = ParsedDocument.model_validate(parsed_doc)
    return await index_parsed_document(session, paper, doc, inference_client=inference_client)
