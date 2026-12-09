"""Базовый HTTP-клиент научных коннекторов с явной маршрутизацией через Egress Gateway."""

from __future__ import annotations

from typing import Any

import httpx
from common.config import settings
from common.schemas.paper import PaperMetadata
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

_UNSET = object()
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
MAX_PDF_BYTES = 50 * 1024 * 1024


def normalize_doi(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if cleaned.lower().startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
    return cleaned.lower() or None


_NON_RETRYABLE_PDF_STATUSES = frozenset({401, 404, 410, 451})


def is_access_denied(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 403
    # httpx exposes the CONNECT response status only in the ProxyError message.
    if not isinstance(exc, httpx.ProxyError):
        return False
    tokens = str(exc).split()
    return bool(tokens) and (tokens[0] == "403" or "403 Forbidden" in str(exc))


def pdf_skip_reason(exc: BaseException) -> str | None:
    if is_access_denied(exc):
        return "PDF access denied (403)"
    if isinstance(exc, httpx.HTTPStatusError):
        if exc.response.status_code in _NON_RETRYABLE_PDF_STATUSES:
            return f"PDF unavailable (HTTP {exc.response.status_code})"
        return None
    if isinstance(exc, ValueError):
        return "Invalid PDF response"
    return None


def _is_retryable(exc: BaseException) -> bool:
    if is_access_denied(exc):
        return False
    if isinstance(exc, httpx.TransportError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in _RETRYABLE_STATUS_CODES
    return False


class BaseSearchConnector:
    source_name: str = "base"

    def __init__(
        self,
        *,
        proxy: str | None | object = _UNSET,
        timeout: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        attempts: int = 3,
    ) -> None:
        self.proxy: str | None = (
            settings.http_proxy if proxy is _UNSET else proxy  # type: ignore[assignment]
        )
        self.timeout = timeout if timeout is not None else settings.egress_timeout
        self.transport = transport
        self.attempts = attempts

    def get_http_client(self) -> httpx.AsyncClient:
        # В тестах MockTransport передаётся напрямую без proxy, в рантайме используется self.proxy.
        return httpx.AsyncClient(
            proxy=self.proxy if self.transport is None else None,
            timeout=self.timeout,
            transport=self.transport,
            trust_env=False,
        )

    async def _request(
        self, client: httpx.AsyncClient, method: str, url: str, **kw: Any
    ) -> httpx.Response:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(self.attempts),
            wait=wait_exponential(multiplier=0.5, min=0.5, max=8.0),
            retry=retry_if_exception(_is_retryable),
            reraise=True,
        ):
            with attempt:
                resp = await client.request(method, url, **kw)
                resp.raise_for_status()
                return resp
        raise AssertionError("unreachable")  # pragma: no cover

    async def search(
        self,
        query: str,
        *,
        limit: int = 10,
        year_from: int | None = None,
        year_to: int | None = None,
    ) -> list[PaperMetadata]:
        raise NotImplementedError

    async def download_pdf(self, url: str, *, max_bytes: int = MAX_PDF_BYTES) -> bytes:
        async with self.get_http_client() as client:
            resp = await self._request(client, "GET", url, follow_redirects=True)
        content = resp.content
        if len(content) > max_bytes:
            raise ValueError(f"PDF exceeds max allowed size ({len(content)} > {max_bytes} bytes)")
        if not content.startswith(b"%PDF-"):
            raise ValueError(f"URL {url} did not return a valid PDF (%PDF- header missing)")
        return content
