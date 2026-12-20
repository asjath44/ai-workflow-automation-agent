"""Allow-listed business tools over the bundled sample data.

Each tool is a small, validated function returning a structured dict.
Read tools never mutate state. Write tools (ticket/task/meeting creation,
invoice approval) are only reached after the approval gate in the agent,
and record-creating tools are idempotent: the same idempotency key always
returns the originally created record instead of a duplicate.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

from .store import DataStore


class ToolError(Exception):
    """A tool failed in a way the user should see (not a crash)."""


class TransientToolError(ToolError):
    """A retryable failure (e.g. a flaky downstream service)."""


# --------------------------------------------------------------------------
# Read tools
# --------------------------------------------------------------------------

def lookup_customer(store: DataStore, query: str) -> dict[str, Any]:
    hits = store.search_customers(query)
    if not hits:
        return {"found": False, "query": query, "message": f"No customer matches '{query}'."}
    return {"found": True, "count": len(hits), "customers": hits}


def list_tickets(store: DataStore, status: str | None = None) -> dict[str, Any]:
    tickets = store.all("tickets")
    if status:
        tickets = [t for t in tickets if t["status"].lower() == status.lower()]
    return {"count": len(tickets), "tickets": tickets}


_CATEGORY_KEYWORDS = {
    "billing": ("invoice", "billing", "charge", "refund", "payment"),
    "account_access": ("login", "password reset", "locked", "sign in", "access"),
    "technical": ("error", "crash", "bug", "down", "outage", "broken", "slow"),
    "feature_request": ("feature", "request", "add support", "would like"),
}
_PRIORITY_KEYWORDS = {
    "critical": ("outage", "down for all", "data loss", "security breach"),
    "high": ("urgent", "blocked", "cannot work", "deadline today"),
    "low": ("question", "how do i", "when you can", "minor"),
}
_SLA_HOURS = {"critical": 4, "high": 8, "medium": 24, "low": 72}


def triage_ticket(store: DataStore, ticket_id: str) -> dict[str, Any]:
    ticket = store.find("tickets", ticket_id)
    if ticket is None:
        raise ToolError(f"Ticket {ticket_id} does not exist.")
    text = f"{ticket['subject']} {ticket.get('description', '')}".lower()
    category = next(
        (name for name, words in _CATEGORY_KEYWORDS.items() if any(w in text for w in words)),
        "general",
    )
    priority = next(
        (name for name, words in _PRIORITY_KEYWORDS.items() if any(w in text for w in words)),
        ticket.get("priority", "medium"),
    )
    return {
        "ticket_id": ticket["id"],
        "subject": ticket["subject"],
        "customer": ticket.get("customer"),
        "status": ticket["status"],
        "category": category,
        "priority": priority,
        "sla_hours": _SLA_HOURS[priority],
        "recommended_action": {
            "critical": "Page the on-call engineer and notify the account owner.",
            "high": "Assign to a senior agent today and update the customer.",
            "medium": "Queue for the next support rotation.",
            "low": "Answer from the help centre or queue for batch handling.",
        }[priority],
    }


def get_calendar(store: DataStore, date: str) -> dict[str, Any]:
    events = [e for e in store.all("calendar") if e["start"].startswith(date)]
    events.sort(key=lambda e: e["start"])
    return {"date": date, "count": len(events), "events": events}


def draft_email(store: DataStore, to: str, topic: str, context: str | None = None) -> dict[str, Any]:
    """Draft only. This tool has no sending capability by design."""
    recipient = to.strip()
    matches = store.search_customers(recipient)
    greeting_name = matches[0]["name"].split()[0] if matches else recipient.split("@")[0].title()
    subject = topic.strip().rstrip(".")
    body_lines = [
        f"Hi {greeting_name},",
        "",
        f"I'm writing about {subject[0].lower() + subject[1:] if subject else 'your request'}.",
    ]
    if context:
        body_lines += ["", context.strip()]
    body_lines += [
        "",
        "Please let me know if you need anything else, and I'll follow up promptly.",
        "",
        "Best regards,",
        "Support Team",
    ]
    return {
        "status": "draft_only_not_sent",
        "to": matches[0]["email"] if matches else recipient,
        "subject": subject[:1].upper() + subject[1:],
        "body": "\n".join(body_lines),
        "note": "Draft created for human review. The agent never sends email.",
    }


def check_invoice(store: DataStore, invoice_id: str) -> dict[str, Any]:
    invoice = store.find("invoices", invoice_id)
    if invoice is None:
        raise ToolError(f"Invoice {invoice_id} does not exist.")
    policy = next((p for p in store.all("policies") if p["id"] == "POL-EXPENSE"), {})
    auto_limit = policy.get("auto_approve_limit", 5000)
    manager_limit = policy.get("manager_approve_limit", 25000)
    approved_vendors = {v.lower() for v in policy.get("approved_vendors", [])}
    reasons: list[str] = []
    if invoice["vendor"].lower() not in approved_vendors:
        reasons.append(f"Vendor '{invoice['vendor']}' is not on the approved vendor list.")
    if invoice.get("duplicate_of"):
        reasons.append(f"Possible duplicate of {invoice['duplicate_of']}.")
    if invoice["status"] != "pending":
        reasons.append(f"Invoice status is '{invoice['status']}', not 'pending'.")
    amount = float(invoice["amount"])
    if reasons:
        decision = "blocked"
    elif amount <= auto_limit:
        decision = "approvable"
    elif amount <= manager_limit:
        decision = "needs_manager_approval"
        reasons.append(f"Amount {amount:,.2f} exceeds the auto-approve limit of {auto_limit:,.2f}.")
    else:
        decision = "blocked"
        reasons.append(f"Amount {amount:,.2f} exceeds the manager limit of {manager_limit:,.2f}; finance review required.")
    return {
        "invoice_id": invoice["id"],
        "vendor": invoice["vendor"],
        "amount": amount,
        "currency": invoice.get("currency", "USD"),
        "decision": decision,
        "reasons": reasons,
        "policy": "POL-EXPENSE",
    }


def lookup_policy(store: DataStore, topic: str) -> dict[str, Any]:
    q = topic.lower()
    hits = [
        p for p in store.all("policies")
        if q in p["title"].lower() or q in p["summary"].lower()
        or any(word in (p["title"] + " " + p["summary"]).lower() for word in q.split() if len(word) > 3)
    ]
    if not hits:
        return {"found": False, "topic": topic, "message": f"No policy matches '{topic}'."}
    return {"found": True, "policies": hits}


# --------------------------------------------------------------------------
# Write tools (approval-gated by the agent; idempotent where creating)
# --------------------------------------------------------------------------

def create_ticket(store: DataStore, customer: str, subject: str,
                  description: str | None = None, priority: str = "medium",
                  idempotency_key: str | None = None) -> dict[str, Any]:
    if idempotency_key and (existing := store.seen(idempotency_key)):
        return {**existing, "idempotent_replay": True}
    matches = store.search_customers(customer)
    if not matches:
        raise ToolError(f"Cannot create ticket: no customer matches '{customer}'.")
    if priority not in _SLA_HOURS:
        raise ToolError(f"Invalid priority '{priority}'. Use one of {sorted(_SLA_HOURS)}.")
    record = {
        "id": store.next_id("T", "tickets"),
        "customer": matches[0]["company"],
        "subject": subject.strip(),
        "description": (description or subject).strip(),
        "status": "open",
        "priority": priority,
    }
    store.add("tickets", record)
    result = {"created": True, "ticket": record}
    if idempotency_key:
        store.remember(idempotency_key, result)
    return result


def schedule_meeting(store: DataStore, title: str, attendees: list[str] | str,
                     start: str, duration_minutes: int = 30,
                     idempotency_key: str | None = None) -> dict[str, Any]:
    if idempotency_key and (existing := store.seen(idempotency_key)):
        return {**existing, "idempotent_replay": True}
    if isinstance(attendees, str):
        attendees = [a.strip() for a in attendees.replace(" and ", ",").split(",") if a.strip()]
    if not attendees:
        raise ToolError("A meeting needs at least one attendee.")
    if not (5 <= int(duration_minutes) <= 480):
        raise ToolError("Meeting duration must be between 5 and 480 minutes.")
    start_dt = datetime.fromisoformat(start.replace(" ", "T"))
    end_dt = start_dt + timedelta(minutes=int(duration_minutes))
    for event in store.all("calendar"):
        ev_start = datetime.fromisoformat(event["start"])
        ev_end = datetime.fromisoformat(event["end"])
        overlap = start_dt < ev_end and ev_start < end_dt
        shared = {a.lower() for a in attendees} & {a.lower() for a in event.get("attendees", [])}
        if overlap and shared:
            raise ToolError(
                f"Conflict: {sorted(shared)} already in '{event['title']}' "
                f"({event['start']} to {event['end']})."
            )
    record = {
        "id": store.next_id("EVT", "calendar"),
        "title": title.strip(),
        "attendees": attendees,
        "start": start_dt.isoformat(timespec="minutes"),
        "end": end_dt.isoformat(timespec="minutes"),
    }
    store.add("calendar", record)
    result = {"created": True, "event": record}
    if idempotency_key:
        store.remember(idempotency_key, result)
    return result


def approve_invoice(store: DataStore, invoice_id: str) -> dict[str, Any]:
    check = check_invoice(store, invoice_id)
    if check["decision"] != "approvable":
        raise ToolError(
            f"Invoice {invoice_id} cannot be approved: decision is "
            f"'{check['decision']}'. {'; '.join(check['reasons'])}"
        )
    updated = store.update("invoices", invoice_id, {"status": "approved"})
    return {"approved": True, "invoice": updated, "policy_check": check}


def create_task(store: DataStore, title: str, assignee: str | None = None,
                due_date: str | None = None,
                idempotency_key: str | None = None) -> dict[str, Any]:
    if idempotency_key and (existing := store.seen(idempotency_key)):
        return {**existing, "idempotent_replay": True}
    record = {
        "id": store.next_id("TASK", "tasks"),
        "title": title.strip(),
        "assignee": assignee or "unassigned",
        "due_date": due_date,
        "status": "open",
    }
    store.add("tasks", record)
    result = {"created": True, "task": record}
    if idempotency_key:
        store.remember(idempotency_key, result)
    return result


TOOL_FUNCTIONS: dict[str, Callable[..., dict[str, Any]]] = {
    "lookup_customer": lookup_customer,
    "list_tickets": list_tickets,
    "triage_ticket": triage_ticket,
    "create_ticket": create_ticket,
    "get_calendar": get_calendar,
    "schedule_meeting": schedule_meeting,
    "draft_email": draft_email,
    "check_invoice": check_invoice,
    "approve_invoice": approve_invoice,
    "create_task": create_task,
    "lookup_policy": lookup_policy,
}
