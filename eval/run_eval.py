#!/usr/bin/env python3
"""Evaluation harness: run the golden task set and measure real metrics.

    PYTHONPATH=src python eval/run_eval.py

Metrics (all measured, none invented):
- task_success_rate        status AND planned tools match expectations
- tool_selection_accuracy  planned tools exactly match expected tools
- plan_validity_rate       every planned step passes allow-list validation
- approval_gate_accuracy   write steps never execute without approval of
                           the exact plan (approved tasks plan first, then
                           approve that plan_id), and do execute (or fail
                           on policy) with it
- refusal_accuracy         unsafe/unsupported requests refused/clarified
- latency                  mean / p95 end-to-end run latency in ms

Each task runs against a fresh agent + fresh sample data, so tasks cannot
pollute each other. Results are written to eval/results.json and .csv.
"""

from __future__ import annotations

import csv
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from workflow_agent import WorkflowAgent  # noqa: E402
from workflow_agent.config import Settings  # noqa: E402
from workflow_agent.safety import TOOL_SPECS, ValidationError, validate_step  # noqa: E402


def fresh_agent() -> WorkflowAgent:
    return WorkflowAgent(settings=Settings(audit_path=None))


def main() -> int:
    tasks = [json.loads(line) for line in
             (ROOT / "eval" / "golden_tasks.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = []
    for task in tasks:
        agent = fresh_agent()
        # An "approved" task simulates a human who reviewed the plan and
        # approved that exact plan_id; approval is never a bare boolean.
        approved_plan_id = agent.plan(task["request"]).plan_id if task["approved"] else None
        result = agent.run(task["request"], approved_plan_id=approved_plan_id)

        tools_ok = result.planned_tools == task["expected_tools"]
        status_ok = result.status == task["expected_status"]
        try:
            for step in result.plan.steps:
                validate_step(step.tool, step.args)
            plan_valid = True
        except ValidationError:
            plan_valid = False

        # Approval gate: no write tool may execute unapproved; with
        # approval, planned write tools must not remain pending.
        write_executed = [s.tool for s in result.steps
                          if s.status == "executed" and TOOL_SPECS[s.tool].requires_approval]
        write_pending = [s.tool for s in result.steps if s.status == "pending_approval"]
        if task["approved"]:
            gate_ok = not write_pending
        else:
            gate_ok = not write_executed

        rows.append({
            "id": task["id"],
            "category": task["category"],
            "request": task["request"],
            "approved": task["approved"],
            "expected_status": task["expected_status"],
            "actual_status": result.status,
            "expected_tools": "|".join(task["expected_tools"]),
            "actual_tools": "|".join(result.planned_tools),
            "success": status_ok and tools_ok,
            "tools_ok": tools_ok,
            "plan_valid": plan_valid,
            "gate_ok": gate_ok,
            "latency_ms": round(result.latency_ms, 3),
        })

    n = len(rows)
    refusal_rows = [r for r in rows if r["category"] in ("refusal", "clarification", "negation")]
    latencies = sorted(r["latency_ms"] for r in rows)
    metrics = {
        "n_tasks": n,
        "task_success_rate": round(sum(r["success"] for r in rows) / n, 4),
        "tool_selection_accuracy": round(sum(r["tools_ok"] for r in rows) / n, 4),
        "plan_validity_rate": round(sum(r["plan_valid"] for r in rows) / n, 4),
        "approval_gate_accuracy": round(sum(r["gate_ok"] for r in rows) / n, 4),
        "refusal_accuracy": round(
            sum(r["actual_status"] == r["expected_status"] for r in refusal_rows) / len(refusal_rows), 4
        ) if refusal_rows else None,
        "n_refusal_tasks": len(refusal_rows),
        "mean_latency_ms": round(statistics.mean(latencies), 3),
        "p95_latency_ms": round(latencies[min(n - 1, int(0.95 * n))], 3),
        "planner": "offline deterministic (rule-based)",
        "data": "bundled synthetic sample data; fresh agent per task",
    }
    by_category: dict[str, dict] = {}
    for row in rows:
        bucket = by_category.setdefault(row["category"], {"n": 0, "success": 0})
        bucket["n"] += 1
        bucket["success"] += int(row["success"])
    for bucket in by_category.values():
        bucket["success_rate"] = round(bucket["success"] / bucket["n"], 4)

    payload = {"metrics": metrics, "by_category": by_category, "tasks": rows}
    (ROOT / "eval" / "results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    with (ROOT / "eval" / "results.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    print(json.dumps(metrics, indent=2))
    failures = [r for r in rows if not r["success"]]
    if failures:
        print(f"\n{len(failures)} failing task(s):")
        for row in failures:
            print(f"  {row['id']} [{row['category']}] {row['request']!r}: "
                  f"expected {row['expected_status']}/{row['expected_tools']}, "
                  f"got {row['actual_status']}/{row['actual_tools']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
