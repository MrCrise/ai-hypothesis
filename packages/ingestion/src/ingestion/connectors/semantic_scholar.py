"""Коннектор Semantic Scholar (`api.semanticscholar.org`)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from common.config import settings
from common.schemas.paper import AccessStatus, PaperMetadata

from ingestion.connectors.base import BaseSearchConnector, normalize_doi


class SemanticScholarConnector(BaseSearchConnector):
    source_name = "semantic_scholar"
    base_url = "https://api.semanticscholar.org/graph/v1/paper/search"

    async def search(
        self,
        query: str,
        *,
        limit: int = 10,
        year_from: int | None = None,
        year_to: int | None = None,
    ) -> list[PaperMetadata]:
        params: dict[str, Any] = {
            "query": query,
            "limit": max(1, min(limit, 100)),
            "fields": "title,abstract,year,authors,externalIds,openAccessPdf",
        }
        if year_from is not None or year_to is not None:
            params["year"] = f"{year_from or ''}-{year_to or ''}"

        headers: dict[str, str] = {}
        if settings.semantic_scholar_api_key:
            headers["x-api-key"] = settings.semantic_scholar_api_key

        async with self.get_http_client() as client:
            resp = await self._request(client, "GET", self.base_url, params=params, headers=headers)
        data = resp.json()

        papers: list[PaperMetadata] = []
        for item in data.get("data", []):
            title = (item.get("title") or "").strip()
            if not title:
                continue
            ext_ids = item.get("externalIds") or {}
            oa_pdf = item.get("openAccessPdf") or {}
            pdf_url = oa_pdf.get("url") if isinstance(oa_pdf, dict) else None
            authors = [
                a["name"] for a in item.get("authors", []) if isinstance(a, dict) and a.get("name")
            ]
            papers.append(
                PaperMetadata(
                    paper_id=uuid4(),
                    doi=normalize_doi(ext_ids.get("DOI") if isinstance(ext_ids, dict) else None),
                    title=title,
                    authors=authors,
                    year=item.get("year"),
                    source=self.source_name,
                    abstract=(item.get("abstract") or "").strip() or None,
                    access_status=AccessStatus.FULL_TEXT if pdf_url else AccessStatus.ABSTRACT_ONLY,
                    pdf_url=pdf_url,
                )
            )
        return papers
