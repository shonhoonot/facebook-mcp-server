"""Persistent local approval queue for all public-write requests."""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


class ApprovalNotFoundError(KeyError):
    pass


@dataclass(slots=True)
class Approval:
    id: str
    operation: str
    page_id: str
    target_resource: str
    payload: dict[str, str]
    requested_by: str
    status: str
    created_at: str


class ApprovalStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()

    async def create(
        self, *, operation: str, page_id: str, target_resource: str, payload: dict[str, str], actor: str
    ) -> Approval:
        approval = Approval(
            id=str(uuid4()),
            operation=operation,
            page_id=page_id,
            target_resource=target_resource,
            payload=payload,
            requested_by=actor,
            status="DRAFT",
            created_at=datetime.now(UTC).isoformat(),
        )
        async with self._lock:
            records = await asyncio.to_thread(self._read)
            records.append(approval)
            await asyncio.to_thread(self._write, records)
        return approval

    async def get(self, approval_id: str) -> Approval:
        async with self._lock:
            records = await asyncio.to_thread(self._read)
        for record in records:
            if record.id == approval_id:
                return record
        raise ApprovalNotFoundError(approval_id)

    async def claim_for_execution(self, approval_id: str) -> Approval:
        async with self._lock:
            records = await asyncio.to_thread(self._read)
            for record in records:
                if record.id == approval_id:
                    if record.status != "DRAFT":
                        raise ValueError("Approval is no longer pending")
                    record.status = "EXECUTING"
                    await asyncio.to_thread(self._write, records)
                    return record
        raise ApprovalNotFoundError(approval_id)

    async def mark_completed(self, approval_id: str, *, status: str) -> Approval:
        if status not in {"APPROVED", "FAILED"}:
            raise ValueError("Invalid completion status")
        async with self._lock:
            records = await asyncio.to_thread(self._read)
            for record in records:
                if record.id == approval_id:
                    if record.status != "EXECUTING":
                        raise ValueError("Approval is not executing")
                    record.status = status
                    await asyncio.to_thread(self._write, records)
                    return record
        raise ApprovalNotFoundError(approval_id)

    def _read(self) -> list[Approval]:
        if not self._path.exists():
            return []
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise RuntimeError("Approval store is corrupt") from error
        return [Approval(**item) for item in raw]

    def _write(self, records: list[Approval]) -> None:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps([asdict(record) for record in records], ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.chmod(0o600)
        temporary.replace(self._path)
