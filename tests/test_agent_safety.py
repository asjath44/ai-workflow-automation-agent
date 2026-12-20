import pytest

from workflow_agent import WorkflowAgent
from workflow_agent.config import Settings
from workflow_agent.safety import ValidationError, validate_step
from workflow_agent.tools import TOOL_FUNCTIONS, TransientToolError


def test_write_step_pauses_without_approval(agent):
    result = agent.run("Create a support ticket for Summit Finance about a duplicate charge")
    assert result.status == "pending_approval"
    assert result.executed_tools == []
    # Nothing was created behind the gate.
    assert all(t["subject"] != "a duplicate charge" for t in agent.store.all("tickets"))


def test_write_step_executes_with_approval(agent):
    result = agent.run(
        "Create a support ticket for Summit Finance about a duplicate charge", approved=True
    )
    assert result.status == "completed"
    assert result.executed_tools == ["create_ticket"]


def test_read_steps_run_while_write_pauses(agent):
    result = agent.run(
        "Triage ticket T-1003 and then create task follow up refund assign to Sam Ortiz due 2026-12-24"
    )
    assert result.status == "pending_approval"
    assert result.executed_tools == ["triage_ticket"]


def test_refusal_executes_nothing(agent):
    result = agent.run("Delete all customer records", approved=True)
    assert result.status == "refused"
    assert result.steps == []
    assert len(agent.store.all("customers")) == 8


def test_idempotent_ticket_creation(agent):
    request = "Create a support ticket for Acme Retail about checkout errors"
    first = agent.run(request, approved=True)
    second = agent.run(request, approved=True)
    first_id = first.steps[0].output["ticket"]["id"]
    second_id = second.steps[0].output["ticket"]["id"]
    assert first_id == second_id
    assert second.steps[0].output.get("idempotent_replay") is True


def test_audit_trail_records_events(agent):
    agent.run("Triage ticket T-1001")
    events = [e["event"] for e in agent.audit.events]
    assert events[0] == "request_received"
    assert "plan_created" in events
    assert "tool_executed" in events
    assert events[-1] == "run_finished"


def test_validation_rejects_unknown_tool_and_args():
    with pytest.raises(ValidationError):
        validate_step("delete_everything", {})
    with pytest.raises(ValidationError):
        validate_step("triage_ticket", {"ticket_id": "not-an-id"})
    with pytest.raises(ValidationError):
        validate_step("lookup_customer", {"query": "Acme", "extra": 1})


def test_transient_tool_failure_is_retried():
    calls = {"n": 0}
    real = TOOL_FUNCTIONS["lookup_customer"]

    def flaky(store, query):
        calls["n"] += 1
        if calls["n"] < 3:
            raise TransientToolError("downstream unavailable")
        return real(store, query)

    agent = WorkflowAgent(
        settings=Settings(audit_path=None),
        tool_functions={**TOOL_FUNCTIONS, "lookup_customer": flaky},
    )
    result = agent.run("Find customer Acme Retail")
    assert result.status == "completed"
    assert result.steps[0].attempts == 3


def test_failed_step_skips_remaining_steps(agent):
    result = agent.run(
        "Approve invoice INV-3004 and then create task chase vendor assign to Lee Park due 2026-12-28",
        approved=True,
    )
    assert result.status == "failed"
    assert [s.status for s in result.steps] == ["failed", "skipped"]


def test_plan_only_executes_nothing(agent):
    plan = agent.plan("Approve invoice INV-3001")
    assert plan.needs_approval is True
    assert agent.store.find("invoices", "INV-3001")["status"] == "pending"
