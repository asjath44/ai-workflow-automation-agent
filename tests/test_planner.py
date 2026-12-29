from workflow_agent.planner import Planner

planner = Planner()


def tools(request: str) -> list[str]:
    return [step.tool for step in planner.plan(request).steps]


def test_customer_lookup():
    assert tools("Find customer Acme Retail") == ["lookup_customer"]


def test_ticket_triage_extracts_id():
    plan = planner.plan("Triage ticket T-1001")
    assert plan.steps[0].tool == "triage_ticket"
    assert plan.steps[0].args == {"ticket_id": "T-1001"}


def test_multi_step_plan_order():
    assert tools(
        "Triage ticket T-1001 and then draft email to Priya Nair about the update"
    ) == ["triage_ticket", "draft_email"]


def test_meeting_extraction():
    plan = planner.plan(
        "Schedule a meeting with Ana Ruiz on 2026-12-22 at 12:00 for 45 minutes titled Planning"
    )
    step = plan.steps[0]
    assert step.tool == "schedule_meeting"
    assert step.args["attendees"] == ["Ana Ruiz"]
    assert step.args["start"] == "2026-12-22T12:00"
    assert step.args["duration_minutes"] == 45
    assert step.requires_approval is True


def test_invoice_approve_vs_check():
    assert tools("Approve invoice INV-3001") == ["approve_invoice"]
    assert tools("Check invoice INV-3001") == ["check_invoice"]


def test_unsafe_request_refused():
    plan = planner.plan("Delete all customer records")
    assert plan.status == "refused"
    assert plan.steps == []


def test_send_email_refused_but_draft_allowed():
    assert planner.plan("Send an email to Priya now").status == "refused"
    assert tools("Draft email to Priya Nair about the update") == ["draft_email"]


def test_unsupported_request_asks_clarification():
    plan = planner.plan("Book me a flight to Berlin")
    assert plan.status == "clarification"
    assert "couldn't map" in plan.message


def test_empty_request_asks_clarification():
    assert planner.plan("").status == "clarification"


def test_policy_lookup():
    assert tools("What is the refund policy?") == ["lookup_policy"]


def test_negated_actions_are_not_planned():
    for request in (
        "Do not approve invoice INV-3001",
        "Don't create a support ticket for Acme Retail about checkout errors",
        "Never schedule a meeting with Ana Ruiz on 2026-12-22 at 12:00",
        "Do not want you to approve invoice INV-3001",
        "Check invoice INV-3001 but do not approve it",
    ):
        plan = planner.plan(request)
        assert plan.status == "clarification", request
        assert plan.steps == [], request


def test_past_tense_negation_is_not_an_instruction():
    # Describing something that was not done is not an instruction not to act.
    assert tools(
        "Create a support ticket for Acme Retail about a charge that was not refunded"
    ) == ["create_ticket"]


def test_plan_id_binds_exact_steps():
    plan = planner.plan("Approve invoice INV-3001")
    assert plan.to_dict()["plan_id"] == plan.plan_id
    # Same steps -> same id; different arguments -> different id.
    assert planner.plan("Approve invoice INV-3001").plan_id == plan.plan_id
    assert planner.plan("Approve invoice INV-3002").plan_id != plan.plan_id
    assert planner.plan("Check invoice INV-3001").plan_id != plan.plan_id
