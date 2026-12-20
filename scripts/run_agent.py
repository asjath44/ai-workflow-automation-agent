#!/usr/bin/env python3
"""CLI: run one workflow request.

Examples:
    PYTHONPATH=src python scripts/run_agent.py "Triage ticket T-1001"
    PYTHONPATH=src python scripts/run_agent.py --plan-only "Check invoice INV-3003"
    PYTHONPATH=src python scripts/run_agent.py --approve "Approve invoice INV-3001"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from workflow_agent import WorkflowAgent  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", help="Natural-language workflow request")
    parser.add_argument("--approve", action="store_true",
                        help="Approve write/sensitive steps (human-in-the-loop gate)")
    parser.add_argument("--plan-only", action="store_true",
                        help="Show the plan without executing anything")
    args = parser.parse_args()

    agent = WorkflowAgent()
    if args.plan_only:
        print(json.dumps(agent.plan(args.request).to_dict(), indent=2))
        return 0
    result = agent.run(args.request, approved=args.approve)
    print(json.dumps(result.to_dict(), indent=2, default=str))
    return 0 if result.status in ("completed", "pending_approval") else 1


if __name__ == "__main__":
    raise SystemExit(main())
