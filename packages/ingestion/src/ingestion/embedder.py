import math
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from common.config import settings
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential


def _is_retryable_error(exc: BaseException) -> bool:
    if isinstance(exc, httpx.TransportError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (429, 500, 502, 503, 504)
    return False


class EmbeddingClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
        expected_dim: int | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        raw_url = base_url or settings.embedding_base_url or settings.llm_base_url
        self.base_url = raw_url.rstrip("/")
        self.api_key = api_key or settings.llm_api_key or "EMPTY"
        self.model_name = model_name or settings.embedding_model_name
        self.expected_dim = expected_dim or settings.embedding_dim
        self._external_client = client

    @staticmethod
    def _normalize_l2(vec: list[float]) -> list[float]:
        norm = math.sqrt(sum(x * x for x in vec))
        return [x / norm for x in vec] if norm > 0 else vec

    @asynccontextmanager
    async def _client_ctx(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._external_client is not None:
            yield self._external_client
        else:
            async with httpx.AsyncClient(timeout=60.0, trust_env=False) as client:
                yield client

    async def get_embeddings(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        if not texts:
            return []

        results: list[list[float]] = []
        async with self._client_ctx() as client:
            for i in range(0, len(texts), batch_size):
                results.extend(await self._fetch_batch(client, texts[i : i + batch_size]))
        return results

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        retry=retry_if_exception(_is_retryable_error),
        reraise=True,
    )
    async def _fetch_batch(self, client: httpx.AsyncClient, batch: list[str]) -> list[list[float]]:
        resp = await client.post(
            f"{self.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"input": batch, "model": self.model_name},
        )
        resp.raise_for_status()
        items = sorted(resp.json().get("data", []), key=lambda x: x.get("index", 0))

        if len(items) != len(batch):
            raise ValueError(f"Embedding count mismatch: expected {len(batch)}, got {len(items)}")

        vectors: list[list[float]] = []
        for item in items:
            vec = item.get("embedding", [])
            if len(vec) != self.expected_dim:
                raise ValueError(f"Expected dim {self.expected_dim}, got {len(vec)}")
            vectors.append(self._normalize_l2(vec))
        return vectors
