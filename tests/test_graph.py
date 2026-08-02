from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from facebook_mcp_server.config import Settings
from facebook_mcp_server.graph import FacebookGraphClient, GraphApiError
from facebook_mcp_server.tokens import EnvironmentTokenProvider


def settings(tmp_path: Path) -> Settings:
    return Settings.from_environment(
        {
            "FACEBOOK_GRAPH_API_VERSION": "v23.0",
            "FACEBOOK_PAGES_JSON": json.dumps([{"page_id": "page-1", "token_env": "FACEBOOK_PAGE_TOKEN_MAIN"}]),
            "FACEBOOK_PAGE_TOKEN_MAIN": "secret-token",
            "FACEBOOK_APPROVAL_STORE_PATH": str(tmp_path / "approvals.json"),
            "FACEBOOK_AUDIT_LOG_PATH": str(tmp_path / "audit.jsonl"),
        }
    )


@pytest.mark.asyncio
async def test_list_posts_uses_bearer_token_not_query_string(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACEBOOK_PAGE_TOKEN_MAIN", "secret-token")
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": [{"id": "post-1"}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://graph.facebook.com/v23.0")
    graph = FacebookGraphClient(settings(tmp_path), EnvironmentTokenProvider(), client)
    result = await graph.list_page_posts("page-1")
    assert result == {"data": [{"id": "post-1"}]}
    assert requests[0].headers["Authorization"] == "Bearer secret-token"
    assert "secret-token" not in str(requests[0].url)
    await client.aclose()


@pytest.mark.asyncio
async def test_rate_limit_retries_before_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACEBOOK_PAGE_TOKEN_MAIN", "secret-token")
    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return (
            httpx.Response(429, headers={"Retry-After": "0"})
            if attempts == 1
            else httpx.Response(200, json={"id": "page-1", "name": "Shop"})
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://graph.facebook.com/v23.0")
    graph = FacebookGraphClient(settings(tmp_path), EnvironmentTokenProvider(), client)
    assert await graph.check_connection("page-1") == {"id": "page-1", "name": "Shop"}
    assert attempts == 2
    await client.aclose()


@pytest.mark.asyncio
async def test_graph_errors_do_not_expose_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACEBOOK_PAGE_TOKEN_MAIN", "secret-token")

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"code": 190, "message": "secret-token must never leak"}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://graph.facebook.com/v23.0")
    graph = FacebookGraphClient(settings(tmp_path), EnvironmentTokenProvider(), client)
    with pytest.raises(GraphApiError) as raised:
        await graph.check_connection("page-1")
    assert "secret-token" not in str(raised.value)
    assert raised.value.code == "graph_190"
    await client.aclose()
