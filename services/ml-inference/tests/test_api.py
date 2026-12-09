import asyncio
from collections.abc import AsyncGenerator

import httpx
import pytest
from httpx import ASGITransport
from ml_inference.main import app, batcher, engine


@pytest.fixture(autouse=True)
async def lifespan_fixture() -> AsyncGenerator[None, None]:
    orig_loaded = engine.models_loaded
    orig_fallback = engine.allow_fallback
    engine.models_loaded = False
    engine.allow_fallback = False
    batcher.start()
    yield
    await batcher.stop()
    engine.models_loaded = orig_loaded
    engine.allow_fallback = orig_fallback


@pytest.mark.asyncio
async def test_health_endpoint_returns_503_when_models_not_loaded() -> None:
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health")
        assert resp.status_code == 503
        data = resp.json()
        assert data["status"] == "unavailable"
        assert data["models_loaded"] is False
        assert "device" in data


@pytest.mark.asyncio
async def test_health_endpoint_returns_200_when_models_loaded() -> None:
    engine.models_loaded = True
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["models_loaded"] is True
        assert "device" in data


@pytest.mark.asyncio
async def test_embeddings_endpoint_returns_503_when_models_not_loaded() -> None:
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {"input": ["alloy A", "alloy B"], "model": "Qwen3-Embedding"}
        resp = await client.post("/v1/embeddings", json=payload)
        assert resp.status_code == 503


@pytest.mark.asyncio
async def test_rerank_endpoint_returns_503_when_models_not_loaded() -> None:
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "query": "Ti-6Al-4V",
            "documents": ["Paper 1", "Paper 2"],
            "return_documents": True,
            "top_n": 1,
        }
        resp = await client.post("/v1/rerank", json=payload)
        assert resp.status_code == 503


@pytest.mark.asyncio
async def test_embeddings_endpoint_with_explicit_fallback() -> None:
    engine.allow_fallback = True
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {"input": ["alloy A", "alloy B"], "model": "Qwen3-Embedding"}
        resp = await client.post("/v1/embeddings", json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert data["object"] == "list"
        assert len(data["data"]) == 2
        assert len(data["data"][0]["embedding"]) == 1024


@pytest.mark.asyncio
async def test_rerank_endpoint_with_explicit_fallback() -> None:
    engine.allow_fallback = True
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "query": "Ti-6Al-4V",
            "documents": ["Paper 1", "Paper 2"],
            "return_documents": True,
            "top_n": 1,
        }
        resp = await client.post("/v1/rerank", json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert "results" in data
        assert len(data["results"]) == 1
        assert "relevance_score" in data["results"][0]
        assert data["results"][0]["document"] == "Paper 1"


@pytest.mark.asyncio
async def test_batcher_concurrent_requests() -> None:
    engine.allow_fallback = True
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Fire 5 concurrent requests
        async def call(i: int) -> httpx.Response:
            return await client.post("/v1/embeddings", json={"input": [f"query_{i}"]})

        responses = await asyncio.gather(*(call(i) for i in range(5)))
        for r in responses:
            assert r.status_code == 200
            assert len(r.json()["data"]) == 1


async def test_microbatch_caps_text_count_and_keeps_request_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def embed(texts: list[str]) -> list[list[float]]:
        calls.append(texts)
        return [[float(t)] for t in texts]

    monkeypatch.setattr(engine, "compute_embeddings", embed)
    monkeypatch.setattr(batcher, "max_batch_size", 2)
    first, second = await asyncio.gather(
        batcher.enqueue_embed(["1", "2", "3"]), batcher.enqueue_embed(["4", "5"])
    )
    assert all(len(call) <= 2 for call in calls)
    assert first == [[1.0], [2.0], [3.0]]
    assert second == [[4.0], [5.0]]


async def test_rerank_microbatch_caps_documents_and_preserves_indices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from common.inference.schemas import RerankResult

    calls: list[list[str]] = []
    scores = {"d0": 0.2, "d1": 0.9, "d2": 0.5, "d3": 0.8, "d4": 0.95}

    def fake_rerank(
        query: str,
        documents: list[str],
        instruction: str | None = None,
        return_documents: bool = False,
        top_n: int | None = None,
    ) -> list[RerankResult]:
        calls.append(documents)
        return [
            RerankResult(
                index=i,
                relevance_score=scores[doc],
                document=doc if return_documents else None,
            )
            for i, doc in enumerate(documents)
        ]

    monkeypatch.setattr(engine, "compute_rerank", fake_rerank)
    monkeypatch.setattr(batcher, "max_batch_size", 2)
    results = await batcher.enqueue_rerank(
        query="steel",
        documents=["d0", "d1", "d2", "d3", "d4"],
        return_documents=True,
        top_n=3,
    )
    assert all(len(call) <= 2 for call in calls)
    assert len(calls) == 3
    assert [(r.index, r.document, r.relevance_score) for r in results] == [
        (4, "d4", 0.95),
        (1, "d1", 0.9),
        (3, "d3", 0.8),
    ]
