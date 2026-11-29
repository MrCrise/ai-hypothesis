"""Коннектор Crossref (`api.crossref.org`)."""

from __future__ import annotations

import re
from typing import Any
from uuid import uuid4

from common.config import settings
from common.schemas.paper import AccessStatus, PaperMetadata

from ingestion.connectors.base import BaseSearchConnector, normalize_doi

_BLOCK_TAG_RE = re.compile(r"</?(?:jats:)?(?:p|sec|title)[^>]*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")


def _clean_jats(raw: str | None) -> str | None:
    if not raw:
        return None
    spaced = _BLOCK_TAG_RE.sub(" ", raw)
    cleaned = " ".join(_TAG_RE.sub("", spaced).split())
    return cleaned or None


def _extract_year(item: dict[str, Any]) -> int | None:
    for key in ("published-print", "published-online", "issued"):
        parts = (item.get(key) or {}).get("date-parts")
        if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
            year = parts[0][0]
            if isinstance(year, int):
                return year
    return None


class CrossrefConnector(BaseSearchConnector):
    source_name = "crossref"
    base_url = "https://api.crossref.org/works"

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
            "rows": max(1, min(limit, 100)),
        }
        filters: list[str] = []
        if year_from is not None:
            filters.append(f"from-pub-date:{year_from}-01-01")
        if year_to is not None:
            filters.append(f"until-pub-date:{year_to}-12-31")
        if filters:
            params["filter"] = ",".join(filters)
        if settings.unpaywall_email:
            params["mailto"] = settings.unpaywall_email

        async with self.get_http_client() as client:
            resp = await self._request(client, "GET", self.base_url, params=params)
        items = (resp.json().get("message") or {}).get("items", [])

        papers: list[PaperMetadata] = []
        for item in items:
            titles = item.get("title") or []
            title = (titles[0] if titles else "").strip()
            if not title:
                continue
            authors: list[str] = []
            for a in item.get("author", []):
                if not isinstance(a, dict):
                    continue
                name = " ".join(p for p in (a.get("given"), a.get("family")) if p).strip()
                if name:
                    authors.append(name)

            pdf_url: str | None = None
            for link in item.get("link", []):
                if (
                    isinstance(link, dict)
                    and link.get("content-type") == "application/pdf"
                    and link.get("URL")
                ):
                    pdf_url = str(link["URL"])
                    break

            papers.append(
                PaperMetadata(
                    paper_id=uuid4(),
                    doi=normalize_doi(item.get("DOI")),
                    title=title,
                    authors=authors,
                    year=_extract_year(item),
                    source=self.source_name,
                    abstract=_clean_jats(item.get("abstract")),
                    access_status=AccessStatus.FULL_TEXT if pdf_url else AccessStatus.ABSTRACT_ONLY,
                    pdf_url=pdf_url,
                )
            )
        return papers
