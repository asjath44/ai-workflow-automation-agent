"""AI Workflow Automation Agent.

An offline-first, guardrailed workflow agent: it plans multi-step tool
calls from natural-language business requests, executes only allow-listed
tools with validated arguments, pauses for human approval before any
write/sensitive action, and records every decision in an audit trail.

The default planner is deterministic and rule-based (clearly labelled as
such); an optional hosted-LLM planner can be configured via environment
variables but is never required and no key is committed.
"""

from .agent import AgentResult, WorkflowAgent
from .planner import Plan, PlanStep, Planner

__all__ = ["WorkflowAgent", "AgentResult", "Planner", "Plan", "PlanStep"]
__version__ = "1.0.0"
