"""Configuration, read from environment variables with safe defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data" / "sample_data"
DEFAULT_AUDIT_PATH = PROJECT_ROOT / "storage" / "audit_log.jsonl"


@dataclass(frozen=True)
class Settings:
    """Runtime settings. Everything works offline with no API key."""

    data_dir: Path = DEFAULT_DATA_DIR
    audit_path: Path | None = DEFAULT_AUDIT_PATH
    # Optional hosted-LLM planner (documented in README / .env.example).
    use_llm: bool = False
    llm_api_key: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_base_url: str = "https://api.openai.com/v1"
    max_tool_retries: int = 2

    @classmethod
    def from_env(cls) -> "Settings":
        audit = os.getenv("WORKFLOW_AUDIT_PATH", str(DEFAULT_AUDIT_PATH))
        return cls(
            data_dir=Path(os.getenv("WORKFLOW_DATA_DIR", str(DEFAULT_DATA_DIR))),
            audit_path=Path(audit) if audit else None,
            use_llm=os.getenv("WORKFLOW_USE_LLM", "0") == "1",
            llm_api_key=os.getenv("LLM_API_KEY") or None,
            llm_model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
            llm_base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
        )
