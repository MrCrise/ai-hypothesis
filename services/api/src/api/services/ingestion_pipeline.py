"""Фоновый пайплайн разбора и индексации документов (upload/reindex -> S3 -> docling-serve -> DB)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID

from common.db.models import PaperModel
from common.db.session import async_session_factory
from common.schemas.parsed import ParsedDocument
from common.storage.s3 import s3_storage
from ingestion.indexer import index_parsed_document
from ingestion.parser import parse_document
from pydantic import ValidationError

logger = logging.getLogger(__name__)

docling_semaphore = asyncio.Semaphore(2)


def _clean_null_bytes(data: Any) -> Any:
    if isinstance(data, str):
        return data.replace("\x00", "")
    if isinstance(data, dict):
        return {_clean_null_bytes(k): _clean_null_bytes(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_clean_null_bytes(item) for item in data]
    return data


async def run_ingestion_pipeline(paper_id: UUID, filename: str) -> None:
    async with async_session_factory() as session:
        paper = await session.get(PaperModel, paper_id)
        if not paper:
            logger.warning("Paper %s not found for background ingestion", paper_id)
            return

        paper.parse_status = "processing"
        paper.parse_error = None
        await session.commit()

        try:
            if not paper.s3_key:
                raise ValueError("Paper does not have s3_key")

            parsed_doc: ParsedDocument | None = None
            if paper.parsed_structure is not None:
                try:
                    parsed_doc = ParsedDocument.model_validate(paper.parsed_structure)
                except ValidationError:
                    logger.warning(
                        "Stored parsed_structure for paper %s is outdated; re-parsing",
                        paper_id,
                    )

            if parsed_doc is None:
                file_bytes = await s3_storage.download_bytes(paper.s3_key)
                async with docling_semaphore:
                    parsed_doc = await parse_document(file_bytes, filename)
                clean_structure = _clean_null_bytes(parsed_doc.model_dump(mode="json"))
                paper.parsed_structure = clean_structure
                parsed_doc = ParsedDocument.model_validate(clean_structure)
                await session.commit()

            await index_parsed_document(session, paper, parsed_doc)
            paper.parse_status = "done"
            paper.parse_error = None
            await session.commit()
        except Exception as exc:
            logger.exception("Background ingestion failed for paper %s", paper_id)
            await session.rollback()
            paper = await session.get(PaperModel, paper_id)
            if paper is not None:
                paper.parse_status = "failed"
                paper.parse_error = str(exc)[:1000]
                await session.commit()
