"""Optional hosted-LLM planner adapter (never required).

The default planner is deterministic and offline. If a deployment wants a
hosted model to *propose* plans, this adapter defines the contract: the
model may only return steps naming allow-listed tools, and every proposed
step still passes the same validation, approval gate and audit trail as a
rule-based plan. The model can never execute anything directly.

Configure via environment (see .env.example):
    WORKFLOW_USE_LLM=1
    LLM_API_KEY=...            (your own key; never commit it)
    LLM_MODEL=gpt-4o-mini
    LLM_BASE_URL=https://api.openai.com/v1

No network call is made unless WORKFLOW_USE_LLM=1 and a key is present;
otherwise the deterministic planner is used and the result says so.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from .config import Settings
from .planner import Plan, PlanStep, Planner
from .safety import TOOL_SPECS, negated_action_reason, unsafe_reason, validate_step

_SYSTEM_PROMPT = (
    "You plan business workflows. Reply with JSON only: "
    '{"steps": [{"tool": "<name>", "args": {...}, "description": "..."}]}. '
    "Allowed tools: " + ", ".join(sorted(TOOL_SPECS)) + ". "
    "If the request cannot be done with these tools, reply "
    '{"steps": [], "clarification": "<question>"}.'
)


class HostedLLMPlanner:
    """Same ``plan(request) -> Plan`` interface as the offline planner."""

    def __init__(self, settings: Settings, fallback: Planner | None = None) -> None:
        self.settings = settings
        self.fallback = fallback or Planner()

    @property
    def enabled(self) -> bool:
        return bool(self.settings.use_llm and self.settings.llm_api_key)

    def plan(self, request: str) -> Plan:
        reason = unsafe_reason(request or "")
        if reason:
            return Plan(request, status="refused", message=reason)
        negated = negated_action_reason(request or "")
        if negated:
            # A negated instruction is never sent to the model to be
            # reinterpreted as the action it forbids.
            return Plan(request, status="clarification", message=negated)
        if not self.enabled:
            plan = self.fallback.plan(request)
            plan.message = (plan.message + " " if plan.message else "") + \
                "[offline deterministic planner: hosted LLM not configured]"
            return plan
        try:
            proposed = self._call_model(request)
        except Exception:
            # Any provider failure degrades to the deterministic planner;
            # the agent never blocks on a hosted service.
            return self.fallback.plan(request)
        steps: list[PlanStep] = []
        for raw in proposed.get("steps", []):
            tool, args = raw.get("tool", ""), raw.get("args", {})
            validate_step(tool, args)  # raises -> caller treats as refusal
            steps.append(PlanStep(tool, args, raw.get("description", tool)))
        if not steps:
            return Plan(request, status="clarification",
                        message=proposed.get("clarification", "Could you clarify the request?"))
        return Plan(request, steps=steps)

    def _call_model(self, request: str) -> dict[str, Any]:
        payload = json.dumps({
            "model": self.settings.llm_model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": request},
            ],
            "temperature": 0,
        }).encode()
        http_request = urllib.request.Request(
            f"{self.settings.llm_base_url.rstrip('/')}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.settings.llm_api_key}",
            },
        )
        with urllib.request.urlopen(http_request, timeout=30) as response:
            body = json.loads(response.read())
        return json.loads(body["choices"][0]["message"]["content"])
