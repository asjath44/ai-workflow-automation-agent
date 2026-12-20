import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from api.main import app  # noqa: E402

client = TestClient(app)


def test_health():
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["tools"] == 11


def test_tools_allow_list():
    tools = client.get("/tools").json()["tools"]
    names = {t["name"] for t in tools}
    assert "create_ticket" in names
    assert "delete_everything" not in names
    assert next(t for t in tools if t["name"] == "approve_invoice")["requires_approval"] is True


def test_run_read_only_workflow():
    body = client.post("/run", json={"request": "Triage ticket T-1001"}).json()
    assert body["status"] == "completed"
    assert body["steps"][0]["tool"] == "triage_ticket"


def test_run_write_without_approval_pauses():
    body = client.post(
        "/run", json={"request": "Approve invoice INV-3002", "approved": False}
    ).json()
    assert body["status"] == "pending_approval"


def test_plan_endpoint_executes_nothing():
    body = client.post("/plan", json={"request": "Check invoice INV-3001"}).json()
    assert body["steps"][0]["tool"] == "check_invoice"
    assert body["needs_approval"] is False
