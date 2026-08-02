"""Append-only local audit events; no secrets or message body are recorded."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class AuditLogger:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()

    async def record(self, *, actor: str, tool: str, target_resource: str, result: str) -> None:
        event = {
            "actor": actor,
            "tool": tool,
            "target_resource": target_resource,
            "timestamp": datetime.now(UTC).isoformat(),
            "result": result,
        }
        async with self._lock:
            await asyncio.to_thread(self._append, event)

    def _append(self, event: dict[str, Any]) -> None:
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
        self._path.chmod(0o600)
