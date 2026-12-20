import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from workflow_agent import WorkflowAgent  # noqa: E402
from workflow_agent.config import Settings  # noqa: E402


@pytest.fixture()
def agent() -> WorkflowAgent:
    """Fresh agent + fresh sample data, audit kept in memory only."""
    return WorkflowAgent(settings=Settings(audit_path=None))
