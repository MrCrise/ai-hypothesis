"""Тесты научных коннекторов, ретраев через Egress proxy, Unpaywall и дедупликации (ФТ-5..ФТ-7, ФТ-10)."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest
from common.schemas.paper import AccessStatus, PaperMetadata
from ingestion.connectors import (
    AcademicSearchAggregator,
    ArxivConnector,
    BaseSearchConnector,
    CoreConnector,
    CrossrefConnector,
    JStageConnector,
    LensConnector,
    OpenAlexConnector,
    SemanticScholarConnector,
    UnpaywallConnector,
    normalize_doi,
)
from ingestion.deduplicator import deduplicate_papers


def test_normalize_doi() -> None:
    assert normalize_doi("https://doi.org/10.2355/ISIJ.46.1421 ") == "10.2355/isij.46.1421"
    assert normalize_doi("doi:10.1000/ABC") == "10.1000/abc"
    assert normalize_doi("  ") is None


def test_base_connector_uses_configured_proxy() -> None:
    conn = BaseSearchConnector(proxy="http://egress-gateway:3128")
    assert conn.proxy == "http://egress-gateway:3128"


async def test_openalex_reconstructs_abstract_and_retries_429() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Non-metallic inclusions in 09G2S steel",
                        "doi": "https://doi.org/10.1016/j.steel.2025.01",
                        "publication_year": 2025,
                        "authorships": [{"author": {"display_name": "Ivanov I."}}],
                        "best_oa_location": {"pdf_url": "https://arxiv.org/pdf/2501.00001"},
                        "abstract_inverted_index": {
                            "Steel": [0],
                            "cleanliness": [1],
                            "improves": [2],
                        },
                    }
                ]
            },
        )

    conn = OpenAlexConnector(transport=httpx.MockTransport(handler))
    papers = await conn.search("09G2S inclusions", year_from=2020, year_to=2026)

    assert calls == 2
    assert len(papers) == 1
    p = papers[0]
    assert p.doi == "10.1016/j.steel.2025.01"
    assert p.abstract == "Steel cleanliness improves"
    assert p.authors == ["Ivanov I."]
    assert p.access_status == AccessStatus.FULL_TEXT
    assert p.pdf_url == "https://arxiv.org/pdf/2501.00001"


async def test_semantic_scholar_connector() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "title": "Tundish Argon Purging",
                        "abstract": "Argon reduces oxide inclusions.",
                        "year": 2024,
                        "authors": [{"name": "Zhang Q."}],
                        "externalIds": {"DOI": "10.2355/ISIJ.2024"},
                        "openAccessPdf": {"url": "https://www.jstage.jst.go.jp/article/a/_pdf"},
                    }
                ]
            },
        )

    conn = SemanticScholarConnector(transport=httpx.MockTransport(handler))
    papers = await conn.search("tundish argon")
    assert len(papers) == 1
    assert papers[0].doi == "10.2355/isij.2024"
    assert papers[0].access_status == AccessStatus.FULL_TEXT


async def test_crossref_strips_jats_and_finds_pdf() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "message": {
                    "items": [
                        {
                            "title": ["Continuous Casting Mold Flux"],
                            "DOI": "10.1007/s11663-024",
                            "author": [{"given": "Artem", "family": "Petrik"}],
                            "published-print": {"date-parts": [[2024, 5]]},
                            "abstract": "<jats:p>Slag entrapment <jats:italic>analysis</jats:italic>.</jats:p>",
                            "link": [
                                {
                                    "content-type": "application/pdf",
                                    "URL": "https://arxiv.org/pdf/2401.12345",
                                }
                            ],
                        }
                    ]
                }
            },
        )

    conn = CrossrefConnector(transport=httpx.MockTransport(handler))
    papers = await conn.search("mold flux")
    assert len(papers) == 1
    assert papers[0].abstract == "Slag entrapment analysis."
    assert papers[0].authors == ["Artem Petrik"]
    assert papers[0].year == 2024
    assert papers[0].pdf_url == "https://arxiv.org/pdf/2401.12345"


async def test_arxiv_and_jstage_xml_connectors() -> None:
    arxiv_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/abs/2405.0001v1</id>
        <published>2024-05-01T00:00:00Z</published>
        <title>Ladle Metallurgy Modeling</title>
        <summary>CFD simulation of inclusion flotation.</summary>
        <author><name>Li W.</name></author>
        <arxiv:doi>10.1234/arxiv.2024</arxiv:doi>
        <link href="https://arxiv.org/pdf/2405.0001v1" rel="related" type="application/pdf" title="pdf"/>
      </entry>
    </feed>"""

    jstage_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom"
          xmlns:prism="http://prismstandard.org/namespaces/basic/2.0/"
          xmlns:dc="http://purl.org/dc/elements/1.1/">
      <entry>
        <title>Deoxidation of IF Steel</title>
        <prism:doi>10.2355/isijinternational.46.1421</prism:doi>
        <prism:publicationDate>2006-10-15</prism:publicationDate>
        <author><name>Zhang Q.</name></author>
        <link rel="alternate" href="https://www.jstage.jst.go.jp/article/isij/46/10/46_10_1421/_article"/>
      </entry>
    </feed>"""

    arxiv = ArxivConnector(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text=arxiv_xml))
    )
    jstage = JStageConnector(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text=jstage_xml))
    )

    a_papers = await arxiv.search("ladle", year_from=2023)
    j_papers = await jstage.search("IF steel")

    assert len(a_papers) == 1 and a_papers[0].pdf_url == "https://arxiv.org/pdf/2405.0001v1"
    assert len(j_papers) == 1
    assert j_papers[0].year == 2006
    assert j_papers[0].pdf_url == "https://www.jstage.jst.go.jp/article/isij/46/10/46_10_1421/_pdf"


async def test_core_and_lens_skip_without_key_and_parse_with_key() -> None:
    called = False

    def spy(req: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    assert await CoreConnector(api_key="", transport=httpx.MockTransport(spy)).search("steel") == []
    assert await LensConnector(api_key="", transport=httpx.MockTransport(spy)).search("steel") == []
    assert called is False

    core = CoreConnector(
        api_key="core-key",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Core Steel Study",
                            "doi": "10.5555/core1",
                            "yearPublished": 2023,
                            "authors": [{"name": "Smith J."}],
                            "downloadUrl": "https://core.ac.uk/download/1.pdf",
                        }
                    ]
                },
            )
        ),
    )
    lens = LensConnector(
        api_key="lens-key",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "title": "Lens Patent & Paper",
                            "year_published": 2022,
                            "external_ids": [{"type": "doi", "value": "10.5555/lens1"}],
                            "authors": [{"first_name": "A.", "last_name": "Kovalev"}],
                            "source_urls": [{"type": "pdf", "url": "https://arxiv.org/pdf/2201.1"}],
                        }
                    ]
                },
            )
        ),
    )
    assert (await core.search("steel"))[0].access_status == AccessStatus.FULL_TEXT
    assert (await lens.search("steel"))[0].authors == ["A. Kovalev"]


async def test_deduplicate_merges_and_aggregator_isolates_failures() -> None:
    p_crossref = PaperMetadata(
        paper_id=uuid4(),
        doi="10.2355/ISIJ.1",
        title="Casting Speed Variation",
        source="crossref",
        abstract="Detailed abstract from Crossref.",
        access_status=AccessStatus.ABSTRACT_ONLY,
    )
    p_openalex = PaperMetadata(
        paper_id=uuid4(),
        doi="10.2355/isij.1",
        title="Casting Speed Variation",
        source="openalex",
        access_status=AccessStatus.FULL_TEXT,
        pdf_url="https://www.jstage.jst.go.jp/article/a/_pdf",
    )
    p_needs_unpaywall = PaperMetadata(
        paper_id=uuid4(),
        doi="10.1000/oa-paper",
        title="Unpaywall Enriched Steel",
        source="crossref",
        access_status=AccessStatus.ABSTRACT_ONLY,
    )

    merged = deduplicate_papers([p_crossref, p_openalex])
    assert len(merged) == 1
    assert merged[0].access_status == AccessStatus.FULL_TEXT
    assert merged[0].abstract == "Detailed abstract from Crossref."
    assert merged[0].pdf_url == "https://www.jstage.jst.go.jp/article/a/_pdf"

    class BrokenConnector(BaseSearchConnector):
        source_name = "broken"

        async def search(self, query: str, **kw: object) -> list[PaperMetadata]:
            raise RuntimeError("500 upstream error")

    class StaticConnector(BaseSearchConnector):
        source_name = "static"

        def __init__(self, items: list[PaperMetadata]) -> None:
            super().__init__(proxy=None)
            self.items = items

        async def search(self, query: str, **kw: object) -> list[PaperMetadata]:
            return self.items

    unpaywall = UnpaywallConnector(
        email="rd@example.com",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={"best_oa_location": {"url_for_pdf": "https://arxiv.org/pdf/2400.999"}},
            )
        ),
    )

    agg = AcademicSearchAggregator(
        connectors=[
            BrokenConnector(proxy=None),
            StaticConnector([p_crossref, p_openalex, p_needs_unpaywall]),
        ],
        unpaywall=unpaywall,
    )
    results = await agg.search("casting speed")
    assert len(results) == 2
    assert all(r.access_status == AccessStatus.FULL_TEXT and r.pdf_url for r in results)


async def test_download_pdf_validates_magic_bytes() -> None:
    good = BaseSearchConnector(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"%PDF-1.7 data"))
    )
    bad = BaseSearchConnector(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"<html>403</html>"))
    )
    assert (await good.download_pdf("https://arxiv.org/pdf/1")).startswith(b"%PDF-")
    with pytest.raises(ValueError, match="PDF"):
        await bad.download_pdf("https://arxiv.org/pdf/bad")


async def test_patent_reference_preserves_identifier_and_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from common.config import settings
    from ingestion.connectors.lens import LensPatentConnector, PatentReference

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/patent/search"
        assert request.headers["Authorization"] == "Bearer test"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "lens_id": "patent-id",
                        "biblio": {"invention_title": [{"text": "Steel"}]},
                        "abstract": [{"text": "Abstract"}],
                    }
                ]
            },
        )

    source = LensPatentConnector(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(settings, "lens_api_key", "")
    assert await source.find_patents("steel") == []
    monkeypatch.setattr(settings, "lens_api_key", "test")
    assert await source.find_patents("steel") == [PatentReference("Steel", "patent-id", "Abstract")]


async def test_patent_connector_handles_empty_or_null_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from common.config import settings
    from ingestion.connectors.lens import LensPatentConnector

    monkeypatch.setattr(settings, "lens_api_key", "test")
    for payload in ({"total": 0}, {"data": None}, {"data": [{"lens_id": "x", "biblio": None}]}):
        source = LensPatentConnector(
            transport=httpx.MockTransport(lambda req, p=payload: httpx.Response(200, json=p))
        )
        assert await source.find_patents("steel") == []


def test_pdf_skip_reason_distinguishes_permanent_and_transient_errors() -> None:
    from ingestion.connectors.base import pdf_skip_reason

    req = httpx.Request("GET", "https://example.org/paper.pdf")
    err_403 = httpx.HTTPStatusError("403", request=req, response=httpx.Response(403, request=req))
    err_404 = httpx.HTTPStatusError("404", request=req, response=httpx.Response(404, request=req))
    err_503 = httpx.HTTPStatusError("503", request=req, response=httpx.Response(503, request=req))

    assert pdf_skip_reason(err_403) == "PDF access denied (403)"
    assert pdf_skip_reason(httpx.ProxyError("403 Forbidden")) == "PDF access denied (403)"
    assert (
        pdf_skip_reason(httpx.ProxyError("Proxy error: 403 Forbidden")) == "PDF access denied (403)"
    )
    assert pdf_skip_reason(err_404) == "PDF unavailable (HTTP 404)"
    assert pdf_skip_reason(ValueError("not a pdf")) == "Invalid PDF response"
    assert pdf_skip_reason(err_503) is None
    assert pdf_skip_reason(httpx.ProxyError("502 Bad Gateway")) is None
