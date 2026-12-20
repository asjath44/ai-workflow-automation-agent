import pytest

from workflow_agent.config import Settings
from workflow_agent.store import DataStore
from workflow_agent.tools import (
    ToolError,
    approve_invoice,
    check_invoice,
    create_ticket,
    draft_email,
    lookup_customer,
    schedule_meeting,
    triage_ticket,
)


@pytest.fixture()
def store() -> DataStore:
    return DataStore(Settings().data_dir)


def test_lookup_customer_found_and_missing(store):
    assert lookup_customer(store, "Acme")["found"] is True
    assert lookup_customer(store, "Nonexistent Corp")["found"] is False


def test_triage_classifies_billing(store):
    result = triage_ticket(store, "T-1003")
    assert result["category"] == "billing"
    assert result["sla_hours"] in (4, 8, 24, 72)


def test_triage_unknown_ticket_raises(store):
    with pytest.raises(ToolError):
        triage_ticket(store, "T-9999")


def test_draft_email_never_sends(store):
    result = draft_email(store, "Priya Nair", "the checkout update")
    assert result["status"] == "draft_only_not_sent"
    assert result["to"] == "priya.nair@acmeretail.example"


def test_invoice_policy_decisions(store):
    assert check_invoice(store, "INV-3001")["decision"] == "approvable"
    assert check_invoice(store, "INV-3003")["decision"] == "needs_manager_approval"
    assert check_invoice(store, "INV-3004")["decision"] == "blocked"      # unknown vendor
    assert check_invoice(store, "INV-3005")["decision"] == "blocked"      # duplicate
    assert check_invoice(store, "INV-3007")["decision"] == "blocked"      # over manager limit


def test_approve_invoice_blocked_by_policy(store):
    with pytest.raises(ToolError):
        approve_invoice(store, "INV-3004")
    assert approve_invoice(store, "INV-3001")["approved"] is True


def test_create_ticket_unknown_customer_raises(store):
    with pytest.raises(ToolError):
        create_ticket(store, "Ghost Company", "Something broke")


def test_meeting_conflict_detected(store):
    with pytest.raises(ToolError, match="Conflict"):
        schedule_meeting(store, "Clash", ["Priya Nair"], "2026-12-21T11:30", 30)


def test_meeting_created_without_conflict(store):
    result = schedule_meeting(store, "Planning", ["Ana Ruiz"], "2026-12-22T12:00", 45)
    assert result["created"] is True
    assert result["event"]["end"] == "2026-12-22T12:45"
