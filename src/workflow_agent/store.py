"""Data store over the bundled synthetic sample data.

Loads customers, tickets, calendar events, invoices, policies and tasks
from JSON files into memory. Write tools mutate this in-memory copy only
(the bundled files on disk are never modified), which makes every run
reproducible and safe to demo. Idempotency keys for created records are
tracked here so a retried request cannot create duplicates.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

COLLECTIONS = ("customers", "tickets", "calendar", "invoices", "policies", "tasks")


class DataStore:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data: dict[str, list[dict[str, Any]]] = {}
        for name in COLLECTIONS:
            path = self.data_dir / f"{name}.json"
            self.data[name] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        self._idempotency: dict[str, dict[str, Any]] = {}
        self._counters: dict[str, int] = {}

    # -- lookups ---------------------------------------------------------
    def all(self, collection: str) -> list[dict[str, Any]]:
        return copy.deepcopy(self.data[collection])

    def find(self, collection: str, record_id: str) -> dict[str, Any] | None:
        for record in self.data[collection]:
            if str(record.get("id", "")).lower() == record_id.lower():
                return copy.deepcopy(record)
        return None

    def search_customers(self, query: str) -> list[dict[str, Any]]:
        q = query.strip().lower()
        hits = []
        for customer in self.data["customers"]:
            haystack = " ".join(
                str(customer.get(field, ""))
                for field in ("id", "name", "company", "email", "industry")
            ).lower()
            if q in haystack or any(word in haystack for word in q.split() if len(word) > 2):
                hits.append(copy.deepcopy(customer))
        return hits

    # -- writes (in-memory only) -----------------------------------------
    def next_id(self, prefix: str, collection: str) -> str:
        existing = [str(r.get("id", "")) for r in self.data[collection]]
        numbers = [int(e.split("-")[-1]) for e in existing if e.split("-")[-1].isdigit()]
        start = max(numbers, default=1000)
        self._counters[prefix] = max(self._counters.get(prefix, start), start) + 1
        return f"{prefix}-{self._counters[prefix]}"

    def add(self, collection: str, record: dict[str, Any]) -> dict[str, Any]:
        self.data[collection].append(copy.deepcopy(record))
        return copy.deepcopy(record)

    def update(self, collection: str, record_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        for record in self.data[collection]:
            if str(record.get("id", "")).lower() == record_id.lower():
                record.update(changes)
                return copy.deepcopy(record)
        return None

    # -- idempotency -------------------------------------------------------
    def seen(self, key: str) -> dict[str, Any] | None:
        result = self._idempotency.get(key)
        return copy.deepcopy(result) if result else None

    def remember(self, key: str, result: dict[str, Any]) -> None:
        self._idempotency[key] = copy.deepcopy(result)
