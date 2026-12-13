"""Verification Pipeline package exported for Google ADK (`adk web`) discovery."""

from backend.agents.verification_pipeline.agent import (
    agent,
    claims_action_agent,
    evidence_agent,
    parallel_verification_agent,
    policy_check_agent,
    root_agent,
)

__all__ = [
    "agent",
    "claims_action_agent",
    "evidence_agent",
    "parallel_verification_agent",
    "policy_check_agent",
    "root_agent",
]
