"""Application service: policy, approvals, audit logging, and Graph calls."""

from __future__ import annotations

from typing import Any

from .approvals import Approval, ApprovalStore
from .audit import AuditLogger
from .graph import FacebookGraphClient


class FacebookOperationsService:
    def __init__(self, graph: FacebookGraphClient, approvals: ApprovalStore, audit: AuditLogger) -> None:
        self._graph = graph
        self._approvals = approvals
        self._audit = audit

    async def list_page_posts(self, *, page_id: str, actor: str, limit: int = 25) -> dict[str, Any]:
        result = await self._graph.list_page_posts(page_id, limit)
        await self._audit.record(
            actor=actor, tool="facebook_list_page_posts", target_resource=f"page:{page_id}", result="success"
        )
        return {"page_id": page_id, "posts": result.get("data", []), "paging": result.get("paging", {})}

    async def read_post_comments(self, *, page_id: str, post_id: str, actor: str, limit: int = 50) -> dict[str, Any]:
        result = await self._graph.get_post_comments(page_id, post_id, limit)
        await self._audit.record(
            actor=actor, tool="facebook_read_post_comments", target_resource=f"post:{post_id}", result="success"
        )
        return {
            "page_id": page_id,
            "post_id": post_id,
            "comments": result.get("data", []),
            "paging": result.get("paging", {}),
        }

    async def connection_health(self, *, page_id: str, actor: str) -> dict[str, Any]:
        result = await self._graph.check_connection(page_id)
        await self._audit.record(
            actor=actor, tool="facebook_connection_health", target_resource=f"page:{page_id}", result="success"
        )
        return {"page_id": page_id, "connected": True, "page": result}

    async def draft_text_post(self, *, page_id: str, message: str, actor: str, dry_run: bool = True) -> dict[str, Any]:
        return await self._draft(
            operation="create_text_post",
            page_id=page_id,
            target_resource=f"page:{page_id}/feed",
            payload={"message": message},
            actor=actor,
            dry_run=dry_run,
        )

    async def draft_comment_reply(
        self, *, page_id: str, comment_id: str, message: str, actor: str, dry_run: bool = True
    ) -> dict[str, Any]:
        return await self._draft(
            operation="reply_to_comment",
            page_id=page_id,
            target_resource=f"comment:{comment_id}",
            payload={"comment_id": comment_id, "message": message},
            actor=actor,
            dry_run=dry_run,
        )

    async def draft_hide_comment(
        self, *, page_id: str, comment_id: str, actor: str, dry_run: bool = True
    ) -> dict[str, Any]:
        return await self._draft(
            operation="hide_comment",
            page_id=page_id,
            target_resource=f"comment:{comment_id}",
            payload={"comment_id": comment_id},
            actor=actor,
            dry_run=dry_run,
        )

    async def draft_delete_post(
        self, *, page_id: str, post_id: str, actor: str, dry_run: bool = True
    ) -> dict[str, Any]:
        return await self._draft(
            operation="delete_post",
            page_id=page_id,
            target_resource=f"post:{post_id}",
            payload={"resource_id": post_id},
            actor=actor,
            dry_run=dry_run,
        )

    async def draft_delete_comment(
        self, *, page_id: str, comment_id: str, actor: str, dry_run: bool = True
    ) -> dict[str, Any]:
        return await self._draft(
            operation="delete_comment",
            page_id=page_id,
            target_resource=f"comment:{comment_id}",
            payload={"resource_id": comment_id},
            actor=actor,
            dry_run=dry_run,
        )

    async def approve(self, *, approval_id: str, actor: str, dry_run: bool = True) -> dict[str, Any]:
        approval = await self._approvals.get(approval_id)
        if dry_run:
            await self._audit.record(
                actor=actor, tool="facebook_approve", target_resource=approval.target_resource, result="dry_run"
            )
            return {
                "approval_id": approval.id,
                "status": approval.status,
                "dry_run": True,
                "would_execute": approval.operation,
                "target_resource": approval.target_resource,
            }
        claimed = await self._approvals.claim_for_execution(approval_id)
        try:
            result = await self._execute(claimed)
        except Exception:
            failed = await self._approvals.mark_completed(approval_id, status="FAILED")
            await self._audit.record(
                actor=actor, tool="facebook_approve", target_resource=failed.target_resource, result="failed"
            )
            raise
        approved = await self._approvals.mark_completed(approval_id, status="APPROVED")
        await self._audit.record(
            actor=actor, tool="facebook_approve", target_resource=approved.target_resource, result="success"
        )
        return {"approval_id": approved.id, "status": approved.status, "dry_run": False, "result": result}

    async def _draft(
        self, *, operation: str, page_id: str, target_resource: str, payload: dict[str, str], actor: str, dry_run: bool
    ) -> dict[str, Any]:
        approval = await self._approvals.create(
            operation=operation, page_id=page_id, target_resource=target_resource, payload=payload, actor=actor
        )
        await self._audit.record(
            actor=actor, tool=f"facebook_draft_{operation}", target_resource=target_resource, result="draft_created"
        )
        return {
            "approval_id": approval.id,
            "status": approval.status,
            "dry_run": dry_run,
            "operation": operation,
            "target_resource": target_resource,
            "next_action": (
                "Call facebook_approve with this approval_id. Keep dry_run=true to preview; "
                "use false only after human approval."
            ),
        }

    async def _execute(self, approval: Approval) -> dict[str, Any]:
        if approval.operation == "create_text_post":
            return await self._graph.create_text_post(approval.page_id, approval.payload["message"])
        if approval.operation == "reply_to_comment":
            return await self._graph.reply_to_comment(
                approval.page_id, approval.payload["comment_id"], approval.payload["message"]
            )
        if approval.operation == "hide_comment":
            return await self._graph.hide_comment(approval.page_id, approval.payload["comment_id"])
        if approval.operation in {"delete_post", "delete_comment"}:
            return await self._graph.delete_resource(approval.page_id, approval.payload["resource_id"])
        raise ValueError("Unsupported approval operation")
