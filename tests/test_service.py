from __future__ import annotations

from pathlib import Path

import pytest

from facebook_mcp_server.approvals import ApprovalStore
from facebook_mcp_server.audit import AuditLogger
from facebook_mcp_server.service import FacebookOperationsService


class FakeGraph:
    async def create_text_post(self, page_id: str, message: str) -> dict[str, str]:
        return {"id": "new-post", "page_id": page_id, "message": message}


@pytest.mark.asyncio
async def test_draft_requires_explicit_non_dry_run_approval(tmp_path: Path) -> None:
    service = FacebookOperationsService(
        FakeGraph(), ApprovalStore(tmp_path / "approvals.json"), AuditLogger(tmp_path / "audit.jsonl")
    )  # type: ignore[arg-type]
    draft = await service.draft_text_post(page_id="page-1", message="Sain uu", actor="sales-agent")
    assert draft["status"] == "DRAFT"
    preview = await service.approve(approval_id=draft["approval_id"], actor="manager")
    assert preview["dry_run"] is True
    assert preview["status"] == "DRAFT"
    executed = await service.approve(approval_id=draft["approval_id"], actor="manager", dry_run=False)
    assert executed["status"] == "APPROVED"
    assert executed["result"]["id"] == "new-post"
    audit = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "sales-agent" in audit and "manager" in audit
