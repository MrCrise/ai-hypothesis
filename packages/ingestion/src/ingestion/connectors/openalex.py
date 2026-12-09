"""Коннектор OpenAlex (`api.openalex.org`)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from common.config import settings
from common.schemas.paper import AccessStatus, PaperMetadata

from ingestion.connectors.base import BaseSearchConnector, normalize_doi


def reconstruct_inverted_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    if not inverted_index:
        return None
    positioned = sorted(
        (pos, word) for word, positions in inverted_index.items() for pos in positions
    )
    text = " ".join(word for _, word in positioned).strip()
    return text or None


class OpenAlexConnector(BaseSearchConnector):
    source_name = "openalex"
    base_url = "https://api.openalex.org/works"

    async def search(
        self,
        query: str,
        *,
        limit: int = 10,
        year_from: int | None = None,
        year_to: int | None = None,
        languages: list[str] | None = None,
        publication_types: list[str] | None = None,
    ) -> list[PaperMetadata]:
        params: dict[str, Any] = {
            "search": query,
            "per-page": max(1, min(limit, 100)),
        }
        filters: list[str] = []
        for field, values in (("language", languages), ("type", publication_types)):
            if values:
                if any(not v.replace("-", "").isalnum() for v in values):
                    raise ValueError(f"Invalid OpenAlex {field} filter")
                filters.append(f"{field}:{'|'.join(values)}")
        if year_from is not None and year_to is not None:
            filters.append(f"publication_year:{year_from}-{year_to}")
        elif year_from is not None:
            filters.append(f"publication_year:>{year_from - 1}")
        elif year_to is not None:
            filters.append(f"publication_year:<{year_to + 1}")
        if filters:
            params["filter"] = ",".join(filters)
        if settings.openalex_api_key:
            params["api_key"] = settings.openalex_api_key
        if settings.unpaywall_email:
            params["mailto"] = settings.unpaywall_email

        async with self.get_http_client() as client:
            resp = await self._request(client, "GET", self.base_url, params=params)
        data = resp.json()

        papers: list[PaperMetadata] = []
        for item in data.get("results", []):
            title = (item.get("title") or "").strip()
            if not title:
                continue
            authors = [
                a["author"]["display_name"]
                for a in item.get("authorships", [])
                if isinstance(a, dict)
                and isinstance(a.get("author"), dict)
                and a["author"].get("display_name")
            ]
            oa_loc = item.get("best_oa_location") or {}
            oa_info = item.get("open_access") or {}
            pdf_url = oa_loc.get("pdf_url") or oa_info.get("oa_url")
            abstract = reconstruct_inverted_abstract(item.get("abstract_inverted_index"))
            papers.append(
                PaperMetadata(
                    paper_id=uuid4(),
                    doi=normalize_doi(item.get("doi")),
                    title=title,
                    authors=authors,
                    year=item.get("publication_year"),
                    source=self.source_name,
                    abstract=abstract,
                    access_status=AccessStatus.FULL_TEXT if pdf_url else AccessStatus.ABSTRACT_ONLY,
                    pdf_url=pdf_url,
                )
            )
        return papers
