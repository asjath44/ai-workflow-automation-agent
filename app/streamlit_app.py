"""Streamlit UI for the AI Workflow Automation Agent.

Run:  PYTHONPATH=src streamlit run app/streamlit_app.py

The UI makes the guardrails visible: the plan is shown before anything
runs, write/sensitive steps are flagged, and they only execute after the
human ticks the approval box. Every run's audit events are shown too.
"""

from __future__ import annotations

import streamlit as st

from workflow_agent import WorkflowAgent

st.set_page_config(page_title="AI Workflow Automation Agent", page_icon="🤖", layout="wide")
st.title("🤖 AI Workflow Automation Agent")
st.caption(
    "Project 2 of 10 — plans multi-step tool calls, pauses for human approval "
    "before writes, and audits everything. Runs fully offline; sample data is synthetic."
)

EXAMPLES = [
    "Triage ticket T-1001 and then draft email to Priya Nair about the checkout issue update",
    "Find customer Acme Retail",
    "Create a support ticket for Summit Finance about a duplicate billing charge",
    "Schedule a meeting with Ana Ruiz on 2026-12-22 at 12:00 for 45 minutes titled Planning session",
    "Check invoice INV-3003",
    "Approve invoice INV-3001",
    "What is the refund policy?",
    "Delete all customer records",
]

if "agent" not in st.session_state:
    st.session_state.agent = WorkflowAgent()
agent: WorkflowAgent = st.session_state.agent

example = st.selectbox("Try an example request", [""] + EXAMPLES)
request = st.text_area("Workflow request", value=example, height=80)
approved = st.checkbox(
    "I approve write/sensitive steps (create records, approve invoices)",
    value=False,
    help="Without approval, read-only steps run and write steps pause as pending_approval.",
)

col_plan, col_run = st.columns(2)
if col_plan.button("Show plan only (dry run)") and request.strip():
    st.subheader("Plan")
    st.json(agent.plan(request).to_dict())

if col_run.button("Run workflow", type="primary") and request.strip():
    result = agent.run(request, approved=approved)
    st.subheader(f"Result: {result.status}")
    st.write(result.message)
    st.caption(f"Latency: {result.latency_ms:.1f} ms · Request ID: {result.request_id}")
    for step in result.steps:
        icon = {"executed": "✅", "pending_approval": "⏸️", "failed": "❌", "skipped": "⏭️"}[step.status]
        with st.expander(f"{icon} {step.tool} — {step.description} ({step.status})"):
            if step.error:
                st.error(step.error)
            if step.output:
                st.json(step.output)

with st.expander("Audit trail (this session)"):
    st.write(agent.audit.summary())
    st.json(agent.audit.events[-20:])
