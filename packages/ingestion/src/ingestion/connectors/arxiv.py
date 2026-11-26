"""Коннектор ArXiv (`export.arxiv.org`)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from uuid import uuid4

from common.schemas.paper import AccessStatus, PaperMetadata

from ingestion.connectors.base import BaseSearchConnector, normalize_doi

_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}


class ArxivConnector(BaseSearchConnector):
    source_name = "arxiv"
    base_url = "https://export.arxiv.org/api/query"

    async def search(
        self,
        query: str,
        *,
        limit: int = 10,
        year_from: int | None = None,
        year_to: int | None = None,
    ) -> list[PaperMetadata]:
        params = {
            "search_query": f"all:{query}",
            "start": 0,
            "max_results": max(1, min(limit, 100)),
        }
        async with self.get_http_client() as client:
            resp = await self._request(client, "GET", self.base_url, params=params)

        root = ET.fromstring(resp.text)
        papers: list[PaperMetadata] = []
        for entry in root.findall("atom:entry", _NS):
            title = " ".join((entry.findtext("atom:title", default="", namespaces=_NS)).split())
            if not title:
                continue
            published = entry.findtext("atom:published", default="", namespaces=_NS)
            year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
            if year is not None:
                if year_from is not None and year < year_from:
                    continue
                if year_to is not None and year > year_to:
                    continue

            abstract = " ".join(
                (entry.findtext("atom:summary", default="", namespaces=_NS)).split()
            )
            authors = [
                name
                for a in entry.findall("atom:author", _NS)
                if (name := (a.findtext("atom:name", default="", namespaces=_NS)).strip())
            ]
            doi = normalize_doi(entry.findtext("arxiv:doi", default="", namespaces=_NS))

            pdf_url: str | None = None
            for link in entry.findall("atom:link", _NS):
                if (
                    link.attrib.get("title") == "pdf"
                    or link.attrib.get("type") == "application/pdf"
                ):
                    pdf_url = link.attrib.get("href")
                    break
            if not pdf_url:
                entry_id = (entry.findtext("atom:id", default="", namespaces=_NS)).strip()
                if "/abs/" in entry_id:
                    pdf_url = entry_id.replace("/abs/", "/pdf/")

            papers.append(
                PaperMetadata(
                    paper_id=uuid4(),
                    doi=doi,
                    title=title,
                    authors=authors,
                    year=year,
                    source=self.source_name,
                    abstract=abstract or None,
                    access_status=AccessStatus.FULL_TEXT if pdf_url else AccessStatus.ABSTRACT_ONLY,
                    pdf_url=pdf_url,
                )
            )
        return papers
