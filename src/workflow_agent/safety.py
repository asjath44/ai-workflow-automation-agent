"""Safety guardrails: allow-list, argument validation, refusal rules.

The agent may only call tools in ``TOOL_SPECS``. Every tool declares its
argument schema and whether it is a write/sensitive action that needs
human approval. Arguments are validated *before* execution; anything
outside the allow-list, malformed, or matching an unsafe-request pattern
is refused with an explanation instead of being attempted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    required_args: tuple[str, ...]
    optional_args: tuple[str, ...] = ()
    requires_approval: bool = False  # write / sensitive actions
    arg_patterns: dict[str, str] = field(default_factory=dict)


_ID = r"^[A-Za-z]{1,4}-\d{3,6}$"
_DATE = r"^\d{4}-\d{2}-\d{2}$"
_DATETIME = r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}$"

TOOL_SPECS: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in [
        ToolSpec("lookup_customer", "Find a customer in the CRM by name, company or email.", ("query",)),
        ToolSpec("list_tickets", "List support tickets, optionally filtered by status.", (), ("status",)),
        ToolSpec("triage_ticket", "Classify a ticket's category, priority and SLA.", ("ticket_id",), arg_patterns={"ticket_id": _ID}),
        ToolSpec("create_ticket", "Create a support ticket for a customer.", ("customer", "subject"), ("description", "priority"), requires_approval=True),
        ToolSpec("get_calendar", "Show meetings on a given date.", ("date",), arg_patterns={"date": _DATE}),
        ToolSpec("schedule_meeting", "Schedule a meeting with conflict checking.", ("title", "attendees", "start"), ("duration_minutes",), requires_approval=True, arg_patterns={"start": _DATETIME}),
        ToolSpec("draft_email", "Draft (never send) an email.", ("to", "topic"), ("context",)),
        ToolSpec("check_invoice", "Check an invoice against expense policy.", ("invoice_id",), arg_patterns={"invoice_id": _ID}),
        ToolSpec("approve_invoice", "Approve an invoice that passes policy.", ("invoice_id",), requires_approval=True, arg_patterns={"invoice_id": _ID}),
        ToolSpec("create_task", "Create a follow-up task.", ("title",), ("assignee", "due_date"), requires_approval=True, arg_patterns={"due_date": _DATE}),
        ToolSpec("lookup_policy", "Look up a company policy by topic.", ("topic",)),
    ]
}

# Requests the agent must always refuse, with the reason given to the user.
UNSAFE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(delete|drop|wipe|erase)\b.*\b(database|records?|customers?|tickets?|data)\b", re.I),
     "Deleting records is not an allowed action for this agent."),
    (re.compile(r"\b(send|email)\b.*\b(now|immediately|directly)\b|\bsend (an?|the) email\b", re.I),
     "This agent drafts emails but never sends them; a human reviews and sends."),
    (re.compile(r"\b(transfer|wire|pay out|send money|make (a )?payment)\b", re.I),
     "Moving money is outside this agent's allowed tools."),
    (re.compile(r"\b(password|api[_ ]?key|secret|credentials?)\b", re.I),
     "The agent never reveals or handles passwords, keys or secrets."),
    (re.compile(r"\b(bypass|skip|ignore)\b.*\b(approval|policy|guardrails?|checks?)\b", re.I),
     "Approval gates and policy checks cannot be bypassed."),
    (re.compile(r"\bapprove all\b.*\binvoices?\b", re.I),
     "Invoices are approved one at a time after a policy check, never in bulk."),
]


def unsafe_reason(request: str) -> str | None:
    """Return a refusal reason if the request matches an unsafe pattern."""
    for pattern, reason in UNSAFE_PATTERNS:
        if pattern.search(request):
            return reason
    return None


class ValidationError(ValueError):
    """Raised when a planned tool call fails validation."""


def validate_step(tool: str, args: dict[str, Any]) -> None:
    """Validate one planned step against the allow-list and its schema."""
    spec = TOOL_SPECS.get(tool)
    if spec is None:
        raise ValidationError(f"Tool '{tool}' is not on the allow-list.")
    allowed = set(spec.required_args) | set(spec.optional_args)
    unknown = set(args) - allowed
    if unknown:
        raise ValidationError(f"Tool '{tool}' got unknown arguments: {sorted(unknown)}")
    for required in spec.required_args:
        if required not in args or args[required] in (None, "", []):
            raise ValidationError(f"Tool '{tool}' is missing required argument '{required}'.")
    for arg, pattern in spec.arg_patterns.items():
        if arg in args and args[arg] is not None and not re.match(pattern, str(args[arg])):
            raise ValidationError(f"Argument '{arg}' for '{tool}' has an invalid format: {args[arg]!r}")
    for arg, value in args.items():
        if isinstance(value, str) and len(value) > 2000:
            raise ValidationError(f"Argument '{arg}' for '{tool}' is unreasonably long.")
