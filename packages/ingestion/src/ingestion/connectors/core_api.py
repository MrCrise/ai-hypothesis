"""Коннектор CORE (`api.core.ac.uk`). Требует CORE_API_KEY."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from common.config import settings
from common.schemas.paper import AccessStatus, PaperMetadata

from ingestion.connectors.base import BaseSearchConnector, normalize_doi


class CoreConnector(BaseSearchConnector):
    source_name = "core"
    base_url = "https://api.core.ac.uk/v3/search/works"

    def __init__(self, *, api_key: str | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.api_key = settings.core_api_key if api_key is None else api_key

    async def search(
        self,
        query: str,
        *,
        limit: int = 10,
        year_from: int | None = None,
        year_to: int | None = None,
    ) -> list[PaperMetadata]:
        if not self.api_key:
            return []

        q = query
        if year_from is not None and year_to is not None:
            q = f"({query}) AND yearPublished>={year_from} AND yearPublished<={year_to}"
        elif year_from is not None:
            q = f"({query}) AND yearPublished>={year_from}"
        elif year_to is not None:
            q = f"({query}) AND yearPublished<={year_to}"

        async with self.get_http_client() as client:
            resp = await self._request(
                client,
                "GET",
                self.base_url,
                params={"q": q, "limit": max(1, min(limit, 100))},
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
        data = resp.json()

        papers: list[PaperMetadata] = []
        for item in data.get("results", []):
            title = (item.get("title") or "").strip()
            if not title:
                continue
            authors = [
                a["name"] for a in item.get("authors", []) if isinstance(a, dict) and a.get("name")
            ]
            pdf_url = item.get("downloadUrl")
            if not pdf_url:
                for u in item.get("sourceFulltextUrls", []) or []:
                    if isinstance(u, str) and u.lower().endswith(".pdf"):
                        pdf_url = u
                        break
            papers.append(
                PaperMetadata(
                    paper_id=uuid4(),
                    doi=normalize_doi(item.get("doi")),
                    title=title,
                    authors=authors,
                    year=item.get("yearPublished"),
                    source=self.source_name,
                    abstract=(item.get("abstract") or "").strip() or None,
                    access_status=AccessStatus.FULL_TEXT if pdf_url else AccessStatus.ABSTRACT_ONLY,
                    pdf_url=pdf_url,
                )
            )
        return papers
