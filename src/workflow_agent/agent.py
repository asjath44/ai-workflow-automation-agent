"""The workflow agent: plan -> validate -> approve -> execute -> audit.

Execution model
---------------
1. The planner turns the request into an explicit plan (or a refusal /
   clarification). Nothing executes during planning.
2. Every step is validated against the tool allow-list and its argument
   schema. An invalid plan executes nothing.
3. Read-only steps run immediately. Write/sensitive steps (creating
   records, approving invoices) pause the run with
   ``status="pending_approval"`` unless the caller passes
   ``approved_plan_id`` matching the ``plan_id`` of the plan produced
   for this run — the human-in-the-loop gate. Approval is therefore
   bound to the exact steps a human reviewed: a bare ``approved=True``
   boolean authorises nothing, and if re-planning at execution time
   yields different steps than the ones approved, the id mismatch
   pauses the writes again instead of executing an unreviewed plan.
4. Tools run with bounded retries on transient failures, idempotency
   keys on record creation, and structured per-step results.
5. Every event is written to the audit trail.
"""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from .audit import AuditLog
from .config import Settings
from .llm_adapter import HostedLLMPlanner
from .planner import Plan, PlanStep, Planner
from .safety import ValidationError, negated_action_reason, validate_step
from .store import DataStore
from .tools import TOOL_FUNCTIONS, ToolError, TransientToolError

_IDEMPOTENT_TOOLS = {"create_ticket", "schedule_meeting", "create_task"}


@dataclass
class StepResult:
    tool: str
    description: str
    status: str  # executed | pending_approval | failed | skipped
    output: dict[str, Any] | None = None
    error: str | None = None
    attempts: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "description": self.description,
            "status": self.status,
            "output": self.output,
            "error": self.error,
            "attempts": self.attempts,
        }


@dataclass
class AgentResult:
    request_id: str
    request: str
    status: str  # completed | pending_approval | refused | clarification | failed
    plan: Plan
    steps: list[StepResult] = field(default_factory=list)
    message: str = ""
    latency_ms: float = 0.0

    @property
    def executed_tools(self) -> list[str]:
        return [s.tool for s in self.steps if s.status == "executed"]

    @property
    def planned_tools(self) -> list[str]:
        return [s.tool for s in self.plan.steps]

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "request": self.request,
            "status": self.status,
            "message": self.message,
            "latency_ms": round(self.latency_ms, 3),
            "plan": self.plan.to_dict(),
            "steps": [s.to_dict() for s in self.steps],
        }


class WorkflowAgent:
    def __init__(
        self,
        settings: Settings | None = None,
        store: DataStore | None = None,
        planner: Planner | HostedLLMPlanner | None = None,
        audit: AuditLog | None = None,
        tool_functions: dict[str, Callable[..., dict[str, Any]]] | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.store = store or DataStore(self.settings.data_dir)
        self.planner = planner or HostedLLMPlanner(self.settings)
        self.audit = audit if audit is not None else AuditLog(self.settings.audit_path)
        self.tool_functions = tool_functions or TOOL_FUNCTIONS

    # -- public API --------------------------------------------------------
    def plan(self, request: str) -> Plan:
        """Dry-run: return the plan without executing anything."""
        return self.planner.plan(request)

    def run(
        self,
        request: str,
        approved: bool = False,
        approved_plan_id: str | None = None,
    ) -> AgentResult:
        """Plan, then execute read-only steps plus any approved writes.

        Write/sensitive steps execute only when ``approved_plan_id``
        equals the ``plan_id`` of the plan produced for this run — i.e.
        a human reviewed that exact plan (via :meth:`plan`) and approved
        it. ``approved`` is kept for call compatibility only: a bare
        boolean no longer authorises writes, because it is not bound to
        any reviewed plan and re-planning could produce different steps
        than the ones the human saw.
        """
        started = time.perf_counter()
        request_id = uuid.uuid4().hex[:12]
        self.audit.record(
            "request_received", request_id, request=request,
            approved=approved, approved_plan_id=approved_plan_id,
        )

        plan = self.planner.plan(request)
        self.audit.record(
            "plan_created", request_id, plan_status=plan.status,
            plan_id=plan.plan_id,
            tools=plan.to_dict()["steps"], needs_approval=plan.needs_approval,
        )
        if plan.status in ("refused", "clarification"):
            self.audit.record(plan.status, request_id, message=plan.message)
            return self._finish(request_id, request, plan.status, plan, [], plan.message, started)

        # Defence in depth: even if a planner (custom or hosted) turned a
        # negated instruction into steps, never execute them.
        negated = negated_action_reason(request)
        if negated:
            self.audit.record("negated_action_blocked", request_id, message=negated)
            return self._finish(request_id, request, "clarification", plan, [], negated, started)

        approval_bound = approved_plan_id is not None and hmac.compare_digest(
            str(approved_plan_id).encode("utf-8"), plan.plan_id.encode("utf-8")
        )
        approval_mismatch = approved_plan_id is not None and not approval_bound
        if approval_mismatch and plan.needs_approval:
            self.audit.record(
                "approval_plan_mismatch", request_id,
                approved_plan_id=approved_plan_id, plan_id=plan.plan_id,
            )

        # Validate the whole plan before executing any of it.
        try:
            for step in plan.steps:
                validate_step(step.tool, step.args)
        except ValidationError as exc:
            self.audit.record("plan_invalid", request_id, error=str(exc))
            return self._finish(request_id, request, "failed", plan, [],
                                f"Plan failed validation: {exc}", started)

        results: list[StepResult] = []
        pending = False
        failed = False
        for step in plan.steps:
            if step.requires_approval and not approval_bound:
                pending = True
                results.append(StepResult(step.tool, step.description, "pending_approval"))
                self.audit.record("approval_required", request_id, tool=step.tool,
                                  args=step.args, plan_id=plan.plan_id)
                continue
            result = self._execute(request_id, request, step)
            results.append(result)
            if result.status == "failed":
                failed = True
                # Stop the workflow: later steps may depend on this one.
                for remaining in plan.steps[len(results):]:
                    results.append(StepResult(remaining.tool, remaining.description, "skipped"))
                break

        if pending:
            status = "pending_approval"
            if approval_mismatch:
                message = ("Approval was given for a different plan than the one "
                           "produced now, so write/sensitive steps are paused and "
                           "nothing unreviewed was executed. Review the current "
                           "plan and re-run with approved_plan_id set to its plan_id.")
            else:
                message = ("Read-only steps are done. Write/sensitive steps are paused "
                           "for human approval of this exact plan — review it and "
                           "re-run with approved_plan_id set to its plan_id "
                           "(a bare approved=true is not enough).")
        elif failed:
            status, message = "failed", "A step failed; see per-step errors. Remaining steps were skipped."
        else:
            status, message = "completed", "Workflow completed."
        self.audit.record("run_finished", request_id, status=status)
        return self._finish(request_id, request, status, plan, results, message, started)

    # -- internals ---------------------------------------------------------
    def _execute(self, request_id: str, request: str, step: PlanStep) -> StepResult:
        func = self.tool_functions.get(step.tool)
        if func is None:  # allow-listed in spec but not implemented: fail safe
            self.audit.record("tool_missing", request_id, tool=step.tool)
            return StepResult(step.tool, step.description, "failed",
                              error=f"Tool '{step.tool}' is not implemented.")
        kwargs = dict(step.args)
        if step.tool in _IDEMPOTENT_TOOLS:
            kwargs["idempotency_key"] = hashlib.sha256(
                f"{request}|{step.tool}|{sorted(step.args.items())}".encode()
            ).hexdigest()[:24]
        attempts = 0
        while True:
            attempts += 1
            try:
                output = func(self.store, **kwargs)
                self.audit.record("tool_executed", request_id, tool=step.tool,
                                  args=step.args, attempts=attempts)
                return StepResult(step.tool, step.description, "executed", output, attempts=attempts)
            except TransientToolError as exc:
                self.audit.record("tool_transient_failure", request_id, tool=step.tool,
                                  attempt=attempts, error=str(exc))
                if attempts > self.settings.max_tool_retries:
                    return StepResult(step.tool, step.description, "failed",
                                      error=f"Transient failure after {attempts} attempts: {exc}",
                                      attempts=attempts)
                time.sleep(0.01 * attempts)  # tiny backoff; demo-scale
            except ToolError as exc:
                self.audit.record("tool_failed", request_id, tool=step.tool, error=str(exc))
                return StepResult(step.tool, step.description, "failed", error=str(exc), attempts=attempts)
            except Exception as exc:  # never crash the caller on a tool bug
                self.audit.record("tool_error", request_id, tool=step.tool, error=repr(exc))
                return StepResult(step.tool, step.description, "failed",
                                  error=f"Unexpected tool error: {exc}", attempts=attempts)

    def _finish(self, request_id, request, status, plan, steps, message, started) -> AgentResult:
        return AgentResult(
            request_id=request_id, request=request, status=status, plan=plan,
            steps=steps, message=message,
            latency_ms=(time.perf_counter() - started) * 1000,
        )
