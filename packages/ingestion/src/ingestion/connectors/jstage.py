"""Коннектор J-Stage (`api.jstage.jst.go.jp`, ISIJ International и др.)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any
from uuid import uuid4

from common.schemas.paper import AccessStatus, PaperMetadata

from ingestion.connectors.base import BaseSearchConnector, normalize_doi

_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "prism": "http://prismstandard.org/namespaces/basic/2.0/",
    "dc": "http://purl.org/dc/elements/1.1/",
}


class JStageConnector(BaseSearchConnector):
    source_name = "jstage"
    base_url = "https://api.jstage.jst.go.jp/searchapi/do"

    async def search(
        self,
        query: str,
        *,
        limit: int = 10,
        year_from: int | None = None,
        year_to: int | None = None,
    ) -> list[PaperMetadata]:
        params: dict[str, Any] = {
            "service": 3,
            "text": query,
            "count": max(1, min(limit, 100)),
        }
        if year_from is not None:
            params["pubyearfrom"] = year_from
        if year_to is not None:
            params["pubyearto"] = year_to

        async with self.get_http_client() as client:
            resp = await self._request(client, "GET", self.base_url, params=params)

        root = ET.fromstring(resp.text)
        papers: list[PaperMetadata] = []
        for entry in root.findall("atom:entry", _NS):
            title = (
                entry.findtext("atom:title", default="", namespaces=_NS)
                or entry.findtext("dc:title", default="", namespaces=_NS)
            ).strip()
            if not title:
                continue
            doi = normalize_doi(entry.findtext("prism:doi", default="", namespaces=_NS))
            pub_date = entry.findtext("prism:publicationDate", default="", namespaces=_NS)
            if not pub_date:
                pub_date = entry.findtext("atom:updated", default="", namespaces=_NS)
            year = int(pub_date[:4]) if len(pub_date) >= 4 and pub_date[:4].isdigit() else None

            authors = [
                name
                for a in entry.findall("atom:author", _NS)
                if (name := (a.findtext("atom:name", default="", namespaces=_NS)).strip())
            ]
            pdf_url: str | None = None
            for link in entry.findall("atom:link", _NS):
                href = link.attrib.get("href", "")
                if href.endswith("/_pdf") or link.attrib.get("type") == "application/pdf":
                    pdf_url = href
                    break
            if not pdf_url:
                alt = entry.find("atom:link[@rel='alternate']", _NS)
                if alt is not None and alt.attrib.get("href", "").startswith(
                    "https://www.jstage.jst.go.jp/article/"
                ):
                    article_url = alt.attrib["href"].split("?")[0].rstrip("/")
                    if article_url.endswith("/_article"):
                        pdf_url = article_url[: -len("/_article")] + "/_pdf"

            papers.append(
                PaperMetadata(
                    paper_id=uuid4(),
                    doi=doi,
                    title=title,
                    authors=authors,
                    year=year,
                    source=self.source_name,
                    abstract=None,
                    access_status=AccessStatus.FULL_TEXT if pdf_url else AccessStatus.ABSTRACT_ONLY,
                    pdf_url=pdf_url,
                )
            )
        return papers
