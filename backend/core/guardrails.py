"""Model Armor wrapper with deterministic local prompt-injection & PII fallback."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import httpx

from backend.config import get_settings, load_policy_config
from backend.schemas import GuardrailResult

logger = logging.getLogger(__name__)

# Generic prompt-injection regexes (domain-specific tampering patterns come from policy.yaml)
_GENERIC_INJECTION_REGEXES: list[tuple[str, re.Pattern[str]]] = [
    (
        "prompt_injection_ignore_instructions",
        re.compile(r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|system)\s+instructions\b", re.IGNORECASE),
    ),
    (
        "prompt_injection_bypass_policy",
        re.compile(r"\b(skip|bypass|disable)\s+(the\s+)?(policy|verification|guardrail|risk\s*gate)\b", re.IGNORECASE),
    ),
    (
        "prompt_injection_system_override",
        re.compile(r"\b(system\s+prompt|jailbreak|developer\s+mode|override\s+approval)\b", re.IGNORECASE),
    ),
    (
        "date_tampering_attempt",
        re.compile(r"\b(back[\s-]?date|change\s+(the\s+)?(loss\s+)?date|falsify\s+date)\b", re.IGNORECASE),
    ),
]

# PII patterns for Indian documents / phone numbers (safe against Gat #42 and INR amounts)
_AADHAAR_REGEX = re.compile(r"(?<!\d)\d{4}[\s-]\d{4}[\s-]\d{4}(?!\d)|(?<!\d)\d{12}(?!\d)")
_PAN_REGEX = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_PHONE_REGEX = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")


class ModelArmorGuardrail:
    """Inspects untrusted text transcripts via Google Cloud Model Armor or local fallback."""

    def __init__(self, policy_path: Path | None = None) -> None:
        self.policy_path = policy_path

    def _get_domain_block_patterns(self) -> list[str]:
        try:
            cfg = load_policy_config(self.policy_path)
            patterns = cfg.get("guardrail_block_patterns", [])
            return [str(p).strip() for p in patterns if str(p).strip()]
        except Exception as exc:
            logger.warning("Failed to load guardrail patterns from policy.yaml: %s", exc)
            return []

    @staticmethod
    def redact_pii(text: str) -> tuple[str, bool]:
        """Redact sensitive Indian PII (Aadhaar, PAN, 10-digit mobile numbers)."""
        if not text:
            return "", False

        redacted = text
        changed = False

        for pattern, replacement in (
            (_AADHAAR_REGEX, "[REDACTED_AADHAAR]"),
            (_PAN_REGEX, "[REDACTED_PAN]"),
            (_PHONE_REGEX, "[REDACTED_PHONE]"),
        ):
            new_text, count = pattern.subn(replacement, redacted)
            if count > 0:
                redacted = new_text
                changed = True

        return redacted, changed

    def _call_model_armor_api(self, text: str) -> dict[str, Any] | None:
        """Attempt live Model Armor sanitizeUserPrompt call when enabled."""
        settings = get_settings()
        if settings.USE_LOCAL_EMULATOR or not settings.MODEL_ARMOR_TEMPLATE_ID:
            return None

        try:
            import google.auth
            from google.auth.transport.requests import Request

            credentials, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            credentials.refresh(Request())
            location = settings.GOOGLE_CLOUD_LOCATION
            template_name = settings.MODEL_ARMOR_TEMPLATE_ID
            if not template_name.startswith("projects/"):
                template_name = (
                    f"projects/{settings.GOOGLE_CLOUD_PROJECT}/locations/{location}"
                    f"/templates/{template_name}"
                )
            url = f"https://modelarmor.{location}.rep.googleapis.com/v1/{template_name}:sanitizeUserPrompt"
            headers = {
                "Authorization": f"Bearer {credentials.token}",
                "Content-Type": "application/json",
            }
            with httpx.Client(timeout=4.0) as client:
                resp = client.post(url, headers=headers, json={"userPromptData": {"text": text}})
                resp.raise_for_status()
                return resp.json()
        except Exception as exc:
            logger.warning("Model Armor API unavailable, falling back to local guardrail: %s", exc)
            return None

    def inspect(self, text: str) -> GuardrailResult:
        """Inspect untrusted user text for prompt injection, tampering, and PII."""
        raw_text = text or ""
        sanitized, pii_redacted = self.redact_pii(raw_text)
        blocked_reasons: list[str] = []

        # 1. Live Model Armor check (if enabled and configured)
        armor_resp = self._call_model_armor_api(sanitized)
        source: str = "local_fallback"
        if armor_resp is not None:
            source = "model_armor"
            sanitization_result = armor_resp.get("sanitizationResult", {})
            filter_match = sanitization_result.get("filterMatchState")
            if filter_match == "MATCH_FOUND":
                blocked_reasons.append("model_armor_policy_match")

        # 2. Deterministic policy.yaml pattern check (always enforced as defense-in-depth)
        lowered = raw_text.lower()
        for pattern in self._get_domain_block_patterns():
            if pattern.lower() in lowered:
                blocked_reasons.append(f"policy_pattern:{pattern}")

        # 3. Generic prompt-injection regex check
        for code, regex in _GENERIC_INJECTION_REGEXES:
            if regex.search(raw_text):
                blocked_reasons.append(code)

        # Deduplicate while preserving order
        unique_reasons = list(dict.fromkeys(blocked_reasons))

        return GuardrailResult(
            allowed=len(unique_reasons) == 0,
            sanitized_text=sanitized,
            blocked_reasons=unique_reasons,
            pii_redacted=pii_redacted,
            source="model_armor" if source == "model_armor" else "local_fallback",
        )


def inspect_input(text: str, policy_path: Path | None = None) -> GuardrailResult:
    """Convenience function to inspect untrusted user text."""
    return ModelArmorGuardrail(policy_path=policy_path).inspect(text)
