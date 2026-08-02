"""Async, retrying Graph API adapter with redacted errors."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import httpx

from .config import Settings
from .tokens import TokenProvider


@dataclass(slots=True)
class GraphApiError(RuntimeError):
    status_code: int | None
    code: str
    retryable: bool

    def __str__(self) -> str:
        return "Facebook Graph API request failed"


class FacebookGraphClient:
    def __init__(
        self, settings: Settings, token_provider: TokenProvider, client: httpx.AsyncClient | None = None
    ) -> None:
        self._settings = settings
        self._token_provider = token_provider
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(settings.timeout_seconds),
            base_url=f"https://graph.facebook.com/{settings.graph_api_version}",
        )
        self._owns_client = client is None

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def list_page_posts(self, page_id: str, limit: int = 25) -> dict[str, Any]:
        return await self._request(
            "GET",
            page_id,
            f"/{page_id}/posts",
            params={"fields": "id,message,created_time,permalink_url", "limit": str(limit)},
        )

    async def get_post_comments(self, page_id: str, post_id: str, limit: int = 50) -> dict[str, Any]:
        return await self._request(
            "GET",
            page_id,
            f"/{post_id}/comments",
            params={"fields": "id,message,from,created_time,like_count,is_hidden", "limit": str(limit)},
        )

    async def check_connection(self, page_id: str) -> dict[str, Any]:
        return await self._request("GET", page_id, f"/{page_id}", params={"fields": "id,name"})

    async def create_text_post(self, page_id: str, message: str) -> dict[str, Any]:
        return await self._request("POST", page_id, f"/{page_id}/feed", data={"message": message})

    async def reply_to_comment(self, page_id: str, comment_id: str, message: str) -> dict[str, Any]:
        return await self._request("POST", page_id, f"/{comment_id}/comments", data={"message": message})

    async def hide_comment(self, page_id: str, comment_id: str) -> dict[str, Any]:
        return await self._request("POST", page_id, f"/{comment_id}", data={"is_hidden": "true"})

    async def delete_resource(self, page_id: str, resource_id: str) -> dict[str, Any]:
        return await self._request("DELETE", page_id, f"/{resource_id}")

    async def _request(
        self,
        method: str,
        page_id: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        page = self._settings.pages.get(page_id)
        if page is None:
            raise GraphApiError(status_code=None, code="page_not_configured", retryable=False)
        headers = {"Authorization": f"Bearer {self._token_provider.get_page_token(page)}"}
        for attempt in range(self._settings.max_retries + 1):
            try:
                response = await self._client.request(method, path, headers=headers, params=params, data=data)
            except httpx.TransportError as error:
                if attempt >= self._settings.max_retries:
                    raise GraphApiError(status_code=None, code="network_error", retryable=True) from error
                await asyncio.sleep(_backoff_delay(attempt))
                continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < self._settings.max_retries:
                    await asyncio.sleep(_retry_after(response, attempt))
                    continue
                raise GraphApiError(
                    status_code=response.status_code,
                    code="rate_limited" if response.status_code == 429 else "upstream_unavailable",
                    retryable=True,
                )
            if response.is_error:
                raise GraphApiError(
                    status_code=response.status_code, code=_safe_graph_error_code(response), retryable=False
                )
            payload = response.json()
            if not isinstance(payload, dict):
                raise GraphApiError(status_code=response.status_code, code="invalid_response", retryable=False)
            return payload
        raise GraphApiError(status_code=None, code="request_failed", retryable=True)


def _backoff_delay(attempt: int) -> float:
    delay: float = 0.25 * float(2**attempt)
    return delay if delay < 4.0 else 4.0


def _retry_after(response: httpx.Response, attempt: int) -> float:
    try:
        retry_after: float = float(response.headers.get("Retry-After", "0"))
        return min(max(retry_after, 0.0), 30.0)
    except ValueError:
        return _backoff_delay(attempt)


def _safe_graph_error_code(response: httpx.Response) -> str:
    try:
        payload = response.json()
        code = payload.get("error", {}).get("code") if isinstance(payload, dict) else None
        return f"graph_{code}" if isinstance(code, int) else "graph_error"
    except ValueError:
        return "graph_error"
