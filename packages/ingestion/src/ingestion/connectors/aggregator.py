"""Агрегатор поиска по всем научным коннекторам с дедупликацией и обогащением Unpaywall."""

from __future__ import annotations

import asyncio
import logging

from common.schemas.paper import PaperMetadata

from ingestion.connectors.arxiv import ArxivConnector
from ingestion.connectors.base import BaseSearchConnector
from ingestion.connectors.core_api import CoreConnector
from ingestion.connectors.crossref import CrossrefConnector
from ingestion.connectors.jstage import JStageConnector
from ingestion.connectors.lens import LensConnector
from ingestion.connectors.openalex import OpenAlexConnector
from ingestion.connectors.semantic_scholar import SemanticScholarConnector
from ingestion.connectors.unpaywall import UnpaywallConnector
from ingestion.deduplicator import deduplicate_papers

logger = logging.getLogger(__name__)


class AcademicSearchAggregator:
    def __init__(
        self,
        connectors: list[BaseSearchConnector] | None = None,
        unpaywall: UnpaywallConnector | None = None,
    ) -> None:
        self.connectors: list[BaseSearchConnector] = (
            connectors
            if connectors is not None
            else [
                OpenAlexConnector(),
                SemanticScholarConnector(),
                CrossrefConnector(),
                ArxivConnector(),
                JStageConnector(),
                CoreConnector(),
                LensConnector(),
            ]
        )
        self.unpaywall = unpaywall

    async def search(
        self,
        query: str,
        *,
        limit_per_source: int = 10,
        year_from: int | None = None,
        year_to: int | None = None,
        enrich_unpaywall: bool = True,
    ) -> list[PaperMetadata]:
        tasks = [
            conn.search(query, limit=limit_per_source, year_from=year_from, year_to=year_to)
            for conn in self.connectors
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        collected: list[PaperMetadata] = []
        for conn, res in zip(self.connectors, results, strict=True):
            if isinstance(res, BaseException):
                logger.warning("Connector %s failed for query %r: %s", conn.source_name, query, res)
                continue
            collected.extend(res)

        unique = deduplicate_papers(collected)
        if enrich_unpaywall and unique:
            resolver = self.unpaywall or UnpaywallConnector()
            unique = await resolver.enrich_papers(unique)
        return unique
