"""Google ADK multi-agent package for FasalSetu AI."""

from typing import Any

__all__ = ["process_claim_pipeline"]


def __getattr__(name: str) -> Any:
    if name == "process_claim_pipeline":
        from backend.agents.orchestrator import process_claim_pipeline

        return process_claim_pipeline
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
