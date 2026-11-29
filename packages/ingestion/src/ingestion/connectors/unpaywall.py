"""Коннектор Unpaywall (`api.unpaywall.org`) для поиска OA PDF по DOI."""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import quote

import httpx
from common.config import settings
from common.schemas.paper import AccessStatus, PaperMetadata

from ingestion.connectors.base import BaseSearchConnector, normalize_doi


class UnpaywallConnector(BaseSearchConnector):
    source_name = "unpaywall"
    base_url = "https://api.unpaywall.org/v2"

    def __init__(self, *, email: str | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.email = settings.unpaywall_email if email is None else email

    async def resolve_pdf_url(self, doi: str) -> str | None:
        norm = normalize_doi(doi)
        if not norm or not self.email:
            return None

        url = f"{self.base_url}/{quote(norm, safe='')}"
        async with self.get_http_client() as client:
            try:
                resp = await self._request(client, "GET", url, params={"email": self.email})
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    return None
                raise
        data = resp.json()
        best = data.get("best_oa_location") or {}
        if isinstance(best, dict) and best.get("url_for_pdf"):
            return str(best["url_for_pdf"])
        for loc in data.get("oa_locations", []) or []:
            if isinstance(loc, dict) and loc.get("url_for_pdf"):
                return str(loc["url_for_pdf"])
        return None

    async def enrich_papers(
        self, papers: list[PaperMetadata], *, concurrency: int = 5
    ) -> list[PaperMetadata]:
        sem = asyncio.Semaphore(concurrency)

        async def enrich_one(paper: PaperMetadata) -> PaperMetadata:
            if paper.pdf_url or not paper.doi or paper.access_status == AccessStatus.INTERNAL:
                return paper
            async with sem:
                try:
                    pdf_url = await self.resolve_pdf_url(paper.doi)
                except Exception:
                    return paper
            if not pdf_url:
                return paper
            return paper.model_copy(
                update={"pdf_url": pdf_url, "access_status": AccessStatus.FULL_TEXT}
            )

        return list(await asyncio.gather(*(enrich_one(p) for p in papers)))
