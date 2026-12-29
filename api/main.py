"""FastAPI interface for the AI Workflow Automation Agent.

Run:  PYTHONPATH=src uvicorn api.main:app --port 8000
Docs: http://localhost:8000/docs

Endpoints
---------
GET  /health            liveness + planner mode
GET  /tools             the allow-listed tools and their approval flags
POST /plan              dry-run: plan only, execute nothing (returns plan_id)
POST /run               plan + execute (write steps need approved_plan_id
                        matching the reviewed plan's plan_id)
GET  /audit             audit events recorded by this process
"""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel, Field

from workflow_agent import WorkflowAgent
from workflow_agent.safety import TOOL_SPECS

app = FastAPI(
    title="AI Workflow Automation Agent",
    description="Guardrailed workflow agent: plan, approve, execute, audit.",
    version="1.0.0",
)
agent = WorkflowAgent()


class RunRequest(BaseModel):
    request: str = Field(..., examples=["Triage ticket T-1001"])
    approved: bool = Field(
        False,
        description="Deprecated: a bare boolean no longer authorises "
                    "write/sensitive steps. Use approved_plan_id.",
    )
    approved_plan_id: str | None = Field(
        None,
        description="plan_id of the exact plan a human reviewed via /plan. "
                    "Write/sensitive steps execute only if it matches the "
                    "plan produced for this run; otherwise they pause as "
                    "pending_approval.",
    )


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "planner": "hosted-llm" if agent.settings.use_llm and agent.settings.llm_api_key
                   else "offline-deterministic",
        "tools": len(TOOL_SPECS),
    }


@app.get("/tools")
def tools() -> dict:
    return {
        "tools": [
            {
                "name": spec.name,
                "description": spec.description,
                "required_args": list(spec.required_args),
                "optional_args": list(spec.optional_args),
                "requires_approval": spec.requires_approval,
            }
            for spec in TOOL_SPECS.values()
        ]
    }


@app.post("/plan")
def plan(body: RunRequest) -> dict:
    return agent.plan(body.request).to_dict()


@app.post("/run")
def run(body: RunRequest) -> dict:
    return agent.run(
        body.request, approved=body.approved, approved_plan_id=body.approved_plan_id
    ).to_dict()


@app.get("/audit")
def audit() -> dict:
    return {"summary": agent.audit.summary(), "events": agent.audit.events[-100:]}
