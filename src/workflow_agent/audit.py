"""Append-only JSONL audit trail.

Every request, plan, approval decision, tool execution, refusal and error
is recorded as one JSON object per line, so a human can reconstruct exactly
what the agent did and why. The audit log is the agent's accountability
mechanism: no action happens off the record.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class AuditLog:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else None
        self.events: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def record(self, event: str, request_id: str, **details: Any) -> dict[str, Any]:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "request_id": request_id,
            "event": event,
            **details,
        }
        with self._lock:
            self.events.append(entry)
            if self.path is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, default=str) + "\n")
        return entry

    def summary(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entry in self.events:
            counts[entry["event"]] = counts.get(entry["event"], 0) + 1
        return counts
