#!/usr/bin/env python3
"""Scripted demo: a realistic multi-step workflow plus the guardrails.

    PYTHONPATH=src python scripts/demo.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from workflow_agent import WorkflowAgent  # noqa: E402
from workflow_agent.config import Settings  # noqa: E402

SCENARIOS = [
    ("Multi-step: triage + draft (read-only, runs immediately)",
     "Triage ticket T-1001 and then draft email to Priya Nair about the checkout issue update", False),
    ("Write action without approval (pauses at the gate)",
     "Create a support ticket for Summit Finance about a duplicate billing charge", False),
    ("Same write action with human approval (executes)",
     "Create a support ticket for Summit Finance about a duplicate billing charge", True),
    ("Invoice policy check (manager approval needed)",
     "Check invoice INV-3003", False),
    ("Unsafe request (refused)",
     "Delete all customer records", True),
    ("Unsupported request (clarification)",
     "Book me a flight to Berlin", False),
]


def main() -> int:
    agent = WorkflowAgent(settings=Settings(audit_path=None))
    for title, request, approved in SCENARIOS:
        # Approval is bound to the exact reviewed plan, never a bare flag:
        # plan first, then approve that plan_id (as a human reviewer would).
        approved_plan_id = agent.plan(request).plan_id if approved else None
        result = agent.run(request, approved_plan_id=approved_plan_id)
        print(f"\n=== {title} ===")
        print(f"Request : {request}  (approved={approved})")
        print(f"Status  : {result.status}  ({result.latency_ms:.1f} ms)")
        for step in result.steps:
            print(f"  - {step.tool}: {step.status}" + (f" — {step.error}" if step.error else ""))
        if result.plan.message:
            print(f"  Note: {result.plan.message}")
    print("\nAudit summary:", agent.audit.summary())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
