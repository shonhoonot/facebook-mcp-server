"""MCP transport and tool schemas. Tools return JSON, never Python repr strings."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from typing import Any

import mcp.server.stdio
import mcp.types as types
from mcp.server import NotificationOptions, Server
from mcp.server.models import InitializationOptions

from .approvals import ApprovalNotFoundError, ApprovalStore
from .audit import AuditLogger
from .config import ConfigurationError, Settings
from .graph import FacebookGraphClient, GraphApiError
from .service import FacebookOperationsService
from .tokens import EnvironmentTokenProvider, TokenProviderError

logger = logging.getLogger("facebook_mcp_server")


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str]) -> types.Tool:
    return types.Tool(
        name=name,
        description=description,
        inputSchema={"type": "object", "properties": properties, "required": required, "additionalProperties": False},
    )


ACTOR = {
    "type": "string",
    "minLength": 1,
    "description": "Human or service identity initiating the operation; stored in audit log.",
}
PAGE_ID = {"type": "string", "minLength": 1}
DRY_RUN = {"type": "boolean", "default": True, "description": "When true, preview only; no Meta write occurs."}


def read_tools() -> list[types.Tool]:
    return [
        _tool(
            "facebook_list_page_posts",
            "READ ONLY: list posts for a configured Facebook Page.",
            {
                "page_id": PAGE_ID,
                "actor": ACTOR,
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
            },
            ["page_id", "actor"],
        ),
        _tool(
            "facebook_read_post_comments",
            "READ ONLY: read comments for a Page post.",
            {
                "page_id": PAGE_ID,
                "post_id": {"type": "string", "minLength": 1},
                "actor": ACTOR,
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
            },
            ["page_id", "post_id", "actor"],
        ),
        _tool(
            "facebook_connection_health",
            "READ ONLY: verify token and Page permissions without exposing secrets.",
            {"page_id": PAGE_ID, "actor": ACTOR},
            ["page_id", "actor"],
        ),
    ]


def write_tools() -> list[types.Tool]:
    return [
        _tool(
            "facebook_draft_text_post",
            "WRITE (approval required): create a draft for a text post; it does not publish.",
            {
                "page_id": PAGE_ID,
                "message": {"type": "string", "minLength": 1, "maxLength": 5000},
                "actor": ACTOR,
                "dry_run": DRY_RUN,
            },
            ["page_id", "message", "actor"],
        ),
        _tool(
            "facebook_draft_comment_reply",
            "WRITE (approval required): create a draft reply; it does not post publicly.",
            {
                "page_id": PAGE_ID,
                "comment_id": {"type": "string", "minLength": 1},
                "message": {"type": "string", "minLength": 1, "maxLength": 5000},
                "actor": ACTOR,
                "dry_run": DRY_RUN,
            },
            ["page_id", "comment_id", "message", "actor"],
        ),
        _tool(
            "facebook_draft_hide_comment",
            "WRITE (approval required): create a draft to hide a comment; it does not hide it.",
            {"page_id": PAGE_ID, "comment_id": {"type": "string", "minLength": 1}, "actor": ACTOR, "dry_run": DRY_RUN},
            ["page_id", "comment_id", "actor"],
        ),
        _tool(
            "facebook_draft_delete_post",
            "WRITE (approval required): draft a destructive post deletion; it never deletes immediately.",
            {"page_id": PAGE_ID, "post_id": {"type": "string", "minLength": 1}, "actor": ACTOR, "dry_run": DRY_RUN},
            ["page_id", "post_id", "actor"],
        ),
        _tool(
            "facebook_draft_delete_comment",
            "WRITE (approval required): draft a destructive comment deletion; it never deletes immediately.",
            {
                "page_id": PAGE_ID,
                "comment_id": {"type": "string", "minLength": 1},
                "actor": ACTOR,
                "dry_run": DRY_RUN,
            },
            ["page_id", "comment_id", "actor"],
        ),
        _tool(
            "facebook_approve",
            "WRITE (approval required): execute a previously drafted operation. Defaults to dry run.",
            {"approval_id": {"type": "string", "minLength": 1}, "actor": ACTOR, "dry_run": DRY_RUN},
            ["approval_id", "actor"],
        ),
    ]


def json_content(payload: dict[str, Any]) -> list[types.TextContent]:
    return [types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str))]


def _string(arguments: dict[str, Any], name: str) -> str:
    value = arguments.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    return value.strip()


def _limit(arguments: dict[str, Any], default: int) -> int:
    value = arguments.get("limit", default)
    if not isinstance(value, int) or not 1 <= value <= 100:
        raise ValueError("limit must be between 1 and 100")
    return value


async def build_service() -> tuple[FacebookOperationsService, FacebookGraphClient]:
    settings = Settings.from_environment()
    graph = FacebookGraphClient(settings, EnvironmentTokenProvider())
    return FacebookOperationsService(
        graph, ApprovalStore(settings.approval_store_path), AuditLogger(settings.audit_log_path)
    ), graph


async def run_server() -> None:
    if sys.platform == "win32" and getattr(sys.stdout, "reconfigure", None):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        service, graph = await build_service()
    except ConfigurationError as error:
        logger.error("Facebook MCP configuration is invalid: %s", error)
        raise

    server: Any = Server("facebook-operations")

    @server.list_tools()  # type: ignore[untyped-decorator]
    async def handle_list_tools() -> list[types.Tool]:
        return [*read_tools(), *write_tools()]

    @server.call_tool()  # type: ignore[untyped-decorator]
    async def handle_call_tool(name: str, arguments: dict[str, Any] | None) -> list[types.TextContent]:
        args = arguments or {}
        try:
            actor = _string(args, "actor")
            if name == "facebook_list_page_posts":
                result = await service.list_page_posts(
                    page_id=_string(args, "page_id"), actor=actor, limit=_limit(args, 25)
                )
            elif name == "facebook_read_post_comments":
                result = await service.read_post_comments(
                    page_id=_string(args, "page_id"),
                    post_id=_string(args, "post_id"),
                    actor=actor,
                    limit=_limit(args, 50),
                )
            elif name == "facebook_connection_health":
                result = await service.connection_health(page_id=_string(args, "page_id"), actor=actor)
            elif name == "facebook_draft_text_post":
                result = await service.draft_text_post(
                    page_id=_string(args, "page_id"),
                    message=_string(args, "message"),
                    actor=actor,
                    dry_run=bool(args.get("dry_run", True)),
                )
            elif name == "facebook_draft_comment_reply":
                result = await service.draft_comment_reply(
                    page_id=_string(args, "page_id"),
                    comment_id=_string(args, "comment_id"),
                    message=_string(args, "message"),
                    actor=actor,
                    dry_run=bool(args.get("dry_run", True)),
                )
            elif name == "facebook_draft_hide_comment":
                result = await service.draft_hide_comment(
                    page_id=_string(args, "page_id"),
                    comment_id=_string(args, "comment_id"),
                    actor=actor,
                    dry_run=bool(args.get("dry_run", True)),
                )
            elif name == "facebook_draft_delete_post":
                result = await service.draft_delete_post(
                    page_id=_string(args, "page_id"),
                    post_id=_string(args, "post_id"),
                    actor=actor,
                    dry_run=bool(args.get("dry_run", True)),
                )
            elif name == "facebook_draft_delete_comment":
                result = await service.draft_delete_comment(
                    page_id=_string(args, "page_id"),
                    comment_id=_string(args, "comment_id"),
                    actor=actor,
                    dry_run=bool(args.get("dry_run", True)),
                )
            elif name == "facebook_approve":
                result = await service.approve(
                    approval_id=_string(args, "approval_id"), actor=actor, dry_run=bool(args.get("dry_run", True))
                )
            else:
                return json_content({"ok": False, "error": {"code": "unknown_tool", "message": "Unknown tool"}})
            return json_content({"ok": True, "data": result})
        except (GraphApiError, TokenProviderError, ApprovalNotFoundError, ValueError) as error:
            logger.warning("Facebook MCP tool failed: %s", type(error).__name__)
            return json_content(
                {
                    "ok": False,
                    "error": {"code": _error_code(error), "message": "The operation could not be completed safely."},
                }
            )

    try:
        async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
            await server.run(
                read_stream,
                write_stream,
                InitializationOptions(
                    server_name="facebook-operations",
                    server_version="0.2.0",
                    capabilities=server.get_capabilities(
                        notification_options=NotificationOptions(), experimental_capabilities={}
                    ),
                ),
            )
    finally:
        await graph.aclose()


def _error_code(error: Exception) -> str:
    if isinstance(error, GraphApiError):
        return error.code
    if isinstance(error, ApprovalNotFoundError):
        return "approval_not_found"
    if isinstance(error, TokenProviderError):
        return "token_unavailable"
    return "invalid_request"


def main() -> None:
    asyncio.run(run_server())


if __name__ == "__main__":
    main()
