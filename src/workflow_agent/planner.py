"""Deterministic offline planner (the default).

Turns a natural-language business request into an explicit, inspectable
plan: an ordered list of allow-listed tool calls with extracted arguments.
It is intentionally rule-based and transparent — every routing decision
can be explained and unit-tested, it needs no API key, and it never
invents a tool. Requests it cannot map safely become a clarification
question; unsafe requests are refused before planning (see safety.py).

An optional hosted-LLM planner with the same interface lives in
llm_adapter.py and is only used when explicitly configured.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from .safety import TOOL_SPECS, negated_action_reason, unsafe_reason

_ID_RE = r"\b([A-Za-z]{1,4}-\d{3,6})\b"
_DATE_RE = r"\b(\d{4}-\d{2}-\d{2})\b"
_TIME_RE = r"\b(\d{1,2}:\d{2})\b"
_EMAIL_RE = r"\b([\w.+-]+@[\w-]+\.[\w.]+)\b"


@dataclass
class PlanStep:
    tool: str
    args: dict[str, Any]
    description: str

    @property
    def requires_approval(self) -> bool:
        return TOOL_SPECS[self.tool].requires_approval

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "args": self.args,
            "description": self.description,
            "requires_approval": self.requires_approval,
        }


@dataclass
class Plan:
    request: str
    steps: list[PlanStep] = field(default_factory=list)
    status: str = "planned"  # planned | refused | clarification
    message: str = ""

    @property
    def needs_approval(self) -> bool:
        return any(step.requires_approval for step in self.steps)

    @property
    def plan_id(self) -> str:
        """Identity of the exact executable plan: hash of ordered steps.

        Human approval is bound to this id (see agent.py): approving a
        plan authorises exactly these tool calls with exactly these
        arguments, in this order. If re-planning at execution time
        produces anything different, the id differs and the approval no
        longer applies. Descriptions and request wording are excluded —
        they do not change what would execute. The id is an integrity
        binding, not a secret or an authentication token.
        """
        canonical = json.dumps(
            {"steps": [{"tool": s.tool, "args": s.args} for s in self.steps]},
            sort_keys=True, separators=(",", ":"), default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "request": self.request,
            "status": self.status,
            "message": self.message,
            "needs_approval": self.needs_approval,
            "plan_id": self.plan_id,
            "steps": [step.to_dict() for step in self.steps],
        }


def _clean(text: str) -> str:
    return text.strip().strip(".").strip()


class Planner:
    """Rule-based planner. ``plan(request) -> Plan`` is the whole API."""

    def plan(self, request: str) -> Plan:
        request = (request or "").strip()
        if not request:
            return Plan(request, status="clarification",
                        message="Please describe the workflow you want me to run.")
        reason = unsafe_reason(request)
        if reason:
            return Plan(request, status="refused", message=reason)
        negated = negated_action_reason(request)
        if negated:
            # "Do not approve invoice ..." must not become an approval
            # plan just because it contains "approve" and "invoice".
            return Plan(request, status="clarification", message=negated)

        segments = [s.strip() for s in re.split(r"\s+and then\s+|;\s*", request) if s.strip()]
        steps: list[PlanStep] = []
        for segment in segments:
            step = self._plan_segment(segment)
            if step is None:
                return Plan(
                    request, status="clarification",
                    message=(
                        f"I couldn't map \"{segment}\" to a supported workflow. "
                        "I can look up customers, triage/create tickets, check the "
                        "calendar, schedule meetings, draft emails, check/approve "
                        "invoices, create tasks, and look up policies."
                    ),
                )
            steps.append(step)
        return Plan(request, steps=steps)

    # -- one segment -> one step ------------------------------------------
    def _plan_segment(self, segment: str) -> PlanStep | None:
        text = segment.strip()
        low = text.lower()
        id_match = re.search(_ID_RE, text)

        # Invoice approval / check (approval first: it contains "approve").
        if "invoice" in low and id_match:
            invoice_id = id_match.group(1).upper()
            if "approve" in low:
                return PlanStep("approve_invoice", {"invoice_id": invoice_id},
                                f"Approve invoice {invoice_id} if it passes policy")
            return PlanStep("check_invoice", {"invoice_id": invoice_id},
                            f"Check invoice {invoice_id} against expense policy")

        # Ticket triage.
        if id_match and ("triage" in low or "ticket" in low and any(w in low for w in ("classify", "priorit", "assess"))):
            ticket_id = id_match.group(1).upper()
            return PlanStep("triage_ticket", {"ticket_id": ticket_id},
                            f"Triage ticket {ticket_id}")

        # Create ticket: "create a support ticket for <customer> about <subject>"
        if "ticket" in low and any(w in low for w in ("create", "open a", "raise", "new ticket")):
            customer = self._after(text, r"for\s+(.+?)(?:\s+about\s+|\s+regarding\s+|$)")
            subject = self._after(text, r"(?:about|regarding)\s+(.+)$")
            if customer and subject:
                priority = next((p for p in ("critical", "high", "medium", "low") if p in low), "medium")
                return PlanStep(
                    "create_ticket",
                    {"customer": _clean(customer), "subject": _clean(subject), "priority": priority},
                    f"Create a {priority}-priority ticket for {_clean(customer)}",
                )
            return None

        # List tickets.
        if "ticket" in low and any(w in low for w in ("list", "show", "open tickets", "all tickets")):
            status = next((s for s in ("open", "pending", "closed", "resolved") if s in low), None)
            args = {"status": status} if status else {}
            return PlanStep("list_tickets", args, "List support tickets")

        # Schedule meeting.
        if any(w in low for w in ("schedule", "book", "set up")) and "meeting" in low:
            date = re.search(_DATE_RE, text)
            time = re.search(_TIME_RE, text)
            attendees = self._after(text, r"with\s+(.+?)(?:\s+on\s+\d{4}-|\s+at\s+\d{1,2}:|\s+for\s+\d+\s*min|\s+titled\s+|$)")
            if date and time and attendees:
                duration = re.search(r"for\s+(\d+)\s*(?:min|minute)", low)
                title = self._after(text, r"(?:titled|called|about)\s+(.+)$") or "Team meeting"
                hh, mm = time.group(1).split(":")
                return PlanStep(
                    "schedule_meeting",
                    {
                        "title": _clean(title),
                        "attendees": [a.strip() for a in re.split(r",|\band\b", attendees) if a.strip()],
                        "start": f"{date.group(1)}T{int(hh):02d}:{mm}",
                        "duration_minutes": int(duration.group(1)) if duration else 30,
                    },
                    f"Schedule '{_clean(title)}' on {date.group(1)} at {time.group(1)}",
                )
            return None

        # Calendar lookup.
        if any(w in low for w in ("calendar", "meetings on", "schedule on", "what's on", "what is on")):
            date = re.search(_DATE_RE, text)
            if date:
                return PlanStep("get_calendar", {"date": date.group(1)},
                                f"Show meetings on {date.group(1)}")
            return None

        # Draft email (never send; "send" requests are refused earlier).
        if "draft" in low and ("email" in low or "mail" in low):
            email = re.search(_EMAIL_RE, text)
            to = email.group(1) if email else self._after(text, r"to\s+(.+?)(?:\s+about\s+|\s+regarding\s+|$)")
            topic = self._after(text, r"(?:about|regarding)\s+(.+)$")
            if to and topic:
                return PlanStep("draft_email", {"to": _clean(to), "topic": _clean(topic)},
                                f"Draft an email to {_clean(to)}")
            return None

        # Create task.
        if "task" in low and any(w in low for w in ("create", "add", "make")):
            title = self._after(text, r"task(?:\s+to)?\s*:?\s*(.+?)(?:\s+assign(?:ed)?\s+to\s+|\s+due\s+|$)")
            if title:
                args: dict[str, Any] = {"title": _clean(title)}
                assignee = self._after(text, r"assign(?:ed)?\s+to\s+(.+?)(?:\s+due\s+|$)")
                due = re.search(rf"due\s+(?:on\s+)?{_DATE_RE}", text)
                if assignee:
                    args["assignee"] = _clean(assignee)
                if due:
                    args["due_date"] = due.group(1)
                return PlanStep("create_task", args, f"Create task '{_clean(title)}'")
            return None

        # Policy lookup.
        if "policy" in low or any(w in low for w in ("refund", "expense rules", "leave rules", "approval limit")):
            topic = self._after(text, r"(?:the\s+)?(.+?)\s+policy") or _clean(text)
            topic = re.sub(r"^(what is|what's|show me|look up|check)\s+", "", topic.lower()).strip()
            return PlanStep("lookup_policy", {"topic": topic}, f"Look up the {topic} policy")

        # Customer lookup.
        if "customer" in low or "contact" in low or "crm" in low:
            query = (
                self._after(text, r"customer\s+(.+)$")
                or self._after(text, r"(?:find|look up|search for|show)\s+(.+)$")
            )
            if query:
                query = re.sub(r"\b(contact|details|info|information)\b", "", query, flags=re.I)
                return PlanStep("lookup_customer", {"query": _clean(query)},
                                f"Look up customer '{_clean(query)}'")
            return None

        # Bare ticket id -> triage it.
        if id_match and id_match.group(1).upper().startswith("T-"):
            return PlanStep("triage_ticket", {"ticket_id": id_match.group(1).upper()},
                            f"Triage ticket {id_match.group(1).upper()}")

        return None

    @staticmethod
    def _after(text: str, pattern: str) -> str | None:
        match = re.search(pattern, text, flags=re.I)
        return match.group(1).strip() if match and match.group(1).strip() else None
