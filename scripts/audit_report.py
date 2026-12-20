#!/usr/bin/env python3
"""Summarise the JSONL audit trail written by agent runs.

    PYTHONPATH=src python scripts/audit_report.py [path/to/audit_log.jsonl]
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from workflow_agent.config import DEFAULT_AUDIT_PATH  # noqa: E402


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_AUDIT_PATH
    if not path.exists():
        print(f"No audit log at {path}. Run scripts/run_agent.py first.")
        return 1
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(f"Audit log: {path} ({len(events)} events)")
    print("\nEvents by type:")
    for event, count in Counter(e["event"] for e in events).most_common():
        print(f"  {event:<26} {count}")
    print("\nTools executed:")
    tools = Counter(e["tool"] for e in events if e["event"] == "tool_executed")
    for tool, count in tools.most_common():
        print(f"  {tool:<26} {count}")
    requests = {e["request_id"] for e in events}
    print(f"\nDistinct requests: {len(requests)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
