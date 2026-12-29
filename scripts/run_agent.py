#!/usr/bin/env python3
"""CLI: run one workflow request.

Write/sensitive steps need approval of the exact plan. Either approve
interactively (the plan is shown first, then you confirm it) or do it in
two steps with the plan_id from a dry run:

Examples:
    PYTHONPATH=src python scripts/run_agent.py "Triage ticket T-1001"
    PYTHONPATH=src python scripts/run_agent.py --plan-only "Approve invoice INV-3001"
    PYTHONPATH=src python scripts/run_agent.py --approve "Approve invoice INV-3001"
    PYTHONPATH=src python scripts/run_agent.py --approve-plan-id <plan_id> "Approve invoice INV-3001"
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
                        help="Show the plan, then ask to approve that exact plan "
                             "(human-in-the-loop gate)")
    parser.add_argument("--approve-plan-id", metavar="PLAN_ID", default=None,
                        help="Approve the exact plan with this plan_id "
                             "(from a previous --plan-only run)")
    parser.add_argument("--plan-only", action="store_true",
                        help="Show the plan without executing anything")
    args = parser.parse_args()

    agent = WorkflowAgent()
    if args.plan_only:
        print(json.dumps(agent.plan(args.request).to_dict(), indent=2))
        return 0

    approved_plan_id = args.approve_plan_id
    if args.approve and approved_plan_id is None:
        plan = agent.plan(args.request)
        print(json.dumps(plan.to_dict(), indent=2))
        if plan.needs_approval:
            answer = input(f"Approve exactly this plan ({plan.plan_id})? [y/N] ")
            if answer.strip().lower() in ("y", "yes"):
                approved_plan_id = plan.plan_id
    result = agent.run(args.request, approved_plan_id=approved_plan_id)
    print(json.dumps(result.to_dict(), indent=2, default=str))
    return 0 if result.status in ("completed", "pending_approval") else 1


if __name__ == "__main__":
    raise SystemExit(main())
