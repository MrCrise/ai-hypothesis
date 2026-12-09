"""Коннектор The Lens (`api.lens.org`). Требует LENS_API_KEY."""

from __future__ import annotations

from typing import Any, NamedTuple
from uuid import uuid4

from common.config import settings
from common.schemas.paper import AccessStatus, PaperMetadata

from ingestion.connectors.base import BaseSearchConnector, normalize_doi


class LensConnector(BaseSearchConnector):
    source_name = "lens"
    base_url = "https://api.lens.org/scholarly/search"

    def __init__(self, *, api_key: str | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.api_key = settings.lens_api_key if api_key is None else api_key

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

        must: list[dict[str, Any]] = [{"query_string": {"query": query}}]
        if year_from is not None or year_to is not None:
            year_range: dict[str, int] = {}
            if year_from is not None:
                year_range["gte"] = year_from
            if year_to is not None:
                year_range["lte"] = year_to
            must.append({"range": {"year_published": year_range}})

        payload = {
            "query": {"bool": {"must": must}},
            "size": max(1, min(limit, 100)),
        }
        async with self.get_http_client() as client:
            resp = await self._request(
                client,
                "POST",
                self.base_url,
                json=payload,
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
        data = resp.json()

        papers: list[PaperMetadata] = []
        for item in data.get("data", []):
            title = (item.get("title") or "").strip()
            if not title:
                continue
            doi: str | None = None
            for ext in item.get("external_ids", []) or []:
                if isinstance(ext, dict) and ext.get("type") == "doi":
                    doi = normalize_doi(ext.get("value"))
                    break
            authors = [
                a.get("display_name")
                or " ".join(p for p in (a.get("first_name"), a.get("last_name")) if p).strip()
                for a in item.get("authors", [])
                if isinstance(a, dict)
            ]
            authors = [a for a in authors if a]
            pdf_url: str | None = None
            for src in item.get("source_urls", []) or []:
                if isinstance(src, dict) and src.get("type") == "pdf" and src.get("url"):
                    pdf_url = str(src["url"])
                    break
            papers.append(
                PaperMetadata(
                    paper_id=uuid4(),
                    doi=doi,
                    title=title,
                    authors=authors,
                    year=item.get("year_published"),
                    source=self.source_name,
                    abstract=(item.get("abstract") or "").strip() or None,
                    access_status=AccessStatus.FULL_TEXT if pdf_url else AccessStatus.ABSTRACT_ONLY,
                    pdf_url=pdf_url,
                )
            )
        return papers


class PatentReference(NamedTuple):
    title: str
    identifier: str
    abstract: str


class LensPatentConnector(BaseSearchConnector):
    source_name = "lens-patent"
    base_url = "https://api.lens.org/patent/search"

    async def find_patents(self, query: str) -> list[PatentReference]:
        if not settings.lens_api_key:
            return []
        payload = {
            "query": {
                "bool": {"should": [{"match": {"title": query}}, {"match": {"abstract": query}}]}
            },
            "size": 50,
            "include": ["lens_id", "biblio.invention_title", "abstract"],
        }
        async with self.get_http_client() as client:
            response = await self._request(
                client,
                "POST",
                self.base_url,
                json=payload,
                headers={"Authorization": f"Bearer {settings.lens_api_key}"},
            )
        refs = []
        for record in response.json().get("data") or []:
            if not isinstance(record, dict):
                continue
            biblio = record.get("biblio") or {}
            titles = biblio.get("invention_title") or []
            title = next(
                (
                    entry["text"]
                    for entry in titles
                    if isinstance(entry, dict) and entry.get("text")
                ),
                None,
            )
            if title and record.get("lens_id"):
                abstract_entries = record.get("abstract") or []
                abstract = next(
                    (a["text"] for a in abstract_entries if isinstance(a, dict) and a.get("text")),
                    "",
                )
                refs.append(PatentReference(title, record["lens_id"], abstract))
        return refs
