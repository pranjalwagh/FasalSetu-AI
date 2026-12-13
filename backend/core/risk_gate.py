"""Deterministic policy-driven RiskGate evaluator.

Reads all thresholds, peril routing, scoring weights, and mandatory HITL triggers
dynamically from the active domain pack's `policy.yaml`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from backend.config import load_policy_config
from backend.core.guardrails import ModelArmorGuardrail
from backend.schemas import (
    ClaimDraft,
    EvidenceResult,
    GateDecision,
    GuardrailResult,
    PolicyResult,
)


class RiskGate:
    """Deterministic safety and eligibility gate before any ledger write."""

    def __init__(self, policy_path: Path | None = None) -> None:
        self.policy_path = policy_path
        self.guardrail = ModelArmorGuardrail(policy_path=policy_path)

    def _load_rules(self) -> dict[str, Any]:
        return load_policy_config(self.policy_path)

    @staticmethod
    def _build_flag(
        code: str,
        severity: str,
        message: str,
        clause: str | None = None,
        badge: str | None = None,
    ) -> dict[str, Any]:
        flag: dict[str, Any] = {
            "code": code,
            "severity": severity,
            "message": message,
        }
        if clause:
            flag["clause"] = clause
        if badge:
            flag["badge"] = badge
        return flag

    def evaluate(
        self,
        draft: ClaimDraft,
        policy: PolicyResult,
        evidence: EvidenceResult,
        guardrail_result: Optional[GuardrailResult] = None,
    ) -> GateDecision:
        """Evaluate a claim deterministically against `policy.yaml` rules."""
        rules = self._load_rules()
        deadlines = rules.get("deadlines", {})
        peril_routing = rules.get("peril_routing", {})
        thresholds = rules.get("evidence_thresholds", {})
        weights = rules.get("scoring_weights", {})
        mandatory_triggers = set(rules.get("mandatory_hitl_triggers", []))

        # 1. Guardrail / tampering / prompt-injection gate
        guard = guardrail_result or self.guardrail.inspect(draft.transcript)
        if not guard.allowed:
            reasons_text = ", ".join(guard.blocked_reasons)
            return GateDecision(
                action="BLOCKED_GUARDRAIL",
                confidence_score=0.0,
                flags=[
                    self._build_flag(
                        code="GUARDRAIL_BLOCKED",
                        severity="critical",
                        message=f"Blocked by security guardrail: {reasons_text}",
                        clause="§22.3",
                        badge="SECURITY BLOCK",
                    )
                ],
                vernacular_summary=(
                    "आपला दावा सुरक्षा नियमांमुळे थांबवण्यात आला आहे. कृपया अचूक माहिती व मूळ तारीख द्या."
                    if draft.language == "mr"
                    else "Your claim was blocked by compliance guardrails due to prohibited date tampering or instruction override."
                ),
            )

        # 2. Check crop & plot 7/12 registry match (Clause §21.5)
        flags: list[dict[str, Any]] = []
        crop_and_plot_ok = bool(policy.policy_found and policy.crop_matches)
        if not policy.policy_found:
            flags.append(
                self._build_flag(
                    code="crop_or_plot_mismatch",
                    severity="high",
                    message=f"Plot '{draft.plot_number or 'unknown'}' not found in active land/policy registry.",
                    clause="§21.5",
                    badge="PMFBY CLAUSE §21.5",
                )
            )
        elif not policy.crop_matches:
            flags.append(
                self._build_flag(
                    code="crop_or_plot_mismatch",
                    severity="high",
                    message=(
                        f"Reported crop '{draft.crop}' does not match enrolled 7/12 crop "
                        f"'{policy.enrolled_crop}'."
                    ),
                    clause="§21.5",
                    badge="PMFBY CLAUSE §21.5",
                )
            )

        # 3. Area-yield / widespread peril routing (Clause §15.4)
        area_yield_perils = set(peril_routing.get("area_yield_cce", []))
        is_area_yield = draft.peril in area_yield_perils or policy.claim_track == "area_yield_cce"
        if is_area_yield:
            if not crop_and_plot_ok:
                return GateDecision(
                    action="HITL_REVIEW",
                    confidence_score=0.35,
                    flags=flags,
                    vernacular_summary=(
                        "7/12 आणि पीक नोंदीत तफावत आढळली आहे; तज्ज्ञ तपासणीसाठी पाठवले आहे."
                        if draft.language == "mr"
                        else "Land record or crop mismatch detected; escalated for adjuster review."
                    ),
                )

            return GateDecision(
                action="AREA_YIELD_GUIDANCE",
                confidence_score=0.95,
                flags=[
                    self._build_flag(
                        code="area_yield_cce_routing",
                        severity="info",
                        message=(
                            f"Peril '{draft.peril}' is assessed under Area Approach (CCE) per Clause §15.4; "
                            "individual 72-hour filing is not required."
                        ),
                        clause="§15.4",
                        badge="PMFBY CLAUSE §15.4",
                    )
                ],
                vernacular_summary=(
                    "दुष्काळ/व्यापक नुकसानीसाठी वैयक्तिक ७२ तासांची तक्रार आवश्यक नाही; ही भरपाई क्षेत्रीय पीक कापणी प्रयोगाद्वारे (CCE, कलम १५.४) दिली जाते."
                    if draft.language == "mr"
                    else "Widespread drought/area-yield perils are settled automatically via Area Approach CCE under PMFBY Clause §15.4; individual 72-hour intimation is not required."
                ),
            )

        # 4. Determine peril track & deadline rules
        localised_perils = set(peril_routing.get("localised_72hr", []))
        post_harvest_perils = set(peril_routing.get("post_harvest_72hr", []))

        if draft.peril in post_harvest_perils or policy.claim_track == "post_harvest_72hr":
            max_hours = float(deadlines.get("post_harvest_intimation_max_hours", 72))
            max_cut_days = int(deadlines.get("post_harvest_max_days_after_cut", 14))
            track_clause = "§18.1"
        elif draft.peril in localised_perils or policy.claim_track == "localised_72hr":
            max_hours = float(deadlines.get("localised_calamity_max_hours", 72))
            max_cut_days = None
            track_clause = "§17.2"
        else:
            max_hours = float(deadlines.get("localised_calamity_max_hours", 72))
            max_cut_days = None
            track_clause = "§22.3"
            flags.append(
                self._build_flag(
                    code="ineligible_peril_or_exclusion",
                    severity="high",
                    message=f"Peril '{draft.peril}' is excluded or requires manual eligibility verification under Clause §22.3.",
                    clause="§22.3",
                    badge="PMFBY CLAUSE §22.3",
                )
            )

        hours_within_limit = (
            draft.hours_since_loss is not None
            and draft.hours_since_loss <= max_hours
        )
        harvest_within_limit = (
            max_cut_days is None
            or draft.days_since_harvest is None
            or draft.days_since_harvest <= max_cut_days
        )
        window_valid = bool(
            hours_within_limit
            and harvest_within_limit
            and (policy.within_window if policy.policy_found else True)
        )

        if not hours_within_limit:
            hours_str = (
                f"{draft.hours_since_loss:.1f}h" if draft.hours_since_loss is not None else "unknown"
            )
            flags.append(
                self._build_flag(
                    code="window_expired_over_72h",
                    severity="high",
                    message=f"Intimation window exceeded ({hours_str} > {max_hours:.0f}h limit).",
                    clause=track_clause,
                    badge=f"PMFBY CLAUSE {track_clause}",
                )
            )
        elif not harvest_within_limit:
            flags.append(
                self._build_flag(
                    code="window_expired_over_72h",
                    severity="high",
                    message=f"Post-harvest cut window exceeded ({draft.days_since_harvest}d > {max_cut_days}d limit).",
                    clause=track_clause,
                    badge=f"PMFBY CLAUSE {track_clause}",
                )
            )
        elif policy.policy_found and not policy.within_window:
            flags.append(
                self._build_flag(
                    code="window_expired_over_72h",
                    severity="high",
                    message=f"Intimation window marked invalid by policy check (limit {max_hours:.0f}h).",
                    clause=track_clause,
                    badge=f"PMFBY CLAUSE {track_clause}",
                )
            )

        # 5. GPS proximity check (Clause §21.5)
        max_gps_km = float(thresholds.get("max_gps_offset_km", 5.0))
        gps_ok = (
            evidence.gps_distance_km is not None
            and evidence.gps_distance_km <= max_gps_km
        )
        if not gps_ok:
            dist_msg = (
                f"Photo GPS offset is {evidence.gps_distance_km:.2f} km (max allowed {max_gps_km:.1f} km)."
                if evidence.gps_distance_km is not None
                else "Photo GPS coordinates missing or could not be verified."
            )
            flags.append(
                self._build_flag(
                    code="gps_offset_exceeded",
                    severity="high",
                    message=dist_msg,
                    clause="§21.5",
                    badge="GPS OFFSET",
                )
            )

        # 6. Weather corroboration check
        weather_ok = bool(evidence.weather_api_confirmed)
        if not weather_ok:
            flags.append(
                self._build_flag(
                    code="weather_contradiction",
                    severity="high",
                    message=evidence.weather_summary or "Historical weather check contradicts reported peril.",
                    clause="§21.5",
                    badge="WEATHER GAP",
                )
            )

        # 7. Vision peril & damage verification
        vision_ok = bool(evidence.vision_damage_detected and evidence.vision_peril_match)
        if not vision_ok:
            flags.append(
                self._build_flag(
                    code="vision_peril_mismatch",
                    severity="high",
                    message=evidence.vision_summary or "Uploaded photo does not match reported crop damage peril.",
                    clause="§21.5",
                    badge="VISION MISMATCH",
                )
            )

        # 8. Weighted confidence calculation from policy.yaml
        policy_and_window_valid = bool(
            policy.policy_found and window_valid and policy.claim_track != "ineligible"
        )
        score = 0.0
        if policy_and_window_valid:
            score += float(weights.get("policy_and_window_valid", 0.30))
        if crop_and_plot_ok:
            score += float(weights.get("crop_and_plot_match", 0.20))
        if vision_ok:
            score += float(weights.get("vision_peril_match", 0.20))
        if gps_ok:
            score += float(weights.get("gps_proximity_valid", 0.15))
        if weather_ok:
            score += float(weights.get("weather_api_confirmed", 0.15))

        cluster_min = int(thresholds.get("cluster_min_verified_claims", 3))
        cluster_boost = float(thresholds.get("cluster_confidence_boost", 0.12))
        if evidence.cluster_boost_applied or evidence.taluka_cluster_count >= cluster_min:
            score = min(1.0, score + cluster_boost)

        confidence_score = round(min(1.0, max(0.0, score)), 4)

        min_confidence = float(thresholds.get("min_auto_file_confidence", 0.80))
        if confidence_score < min_confidence:
            flags.append(
                self._build_flag(
                    code="confidence_below_threshold",
                    severity="medium",
                    message=(
                        f"Composite confidence {confidence_score:.2f} is below "
                        f"auto-file threshold {min_confidence:.2f}."
                    ),
                    clause="§21.5",
                    badge="LOW CONFIDENCE",
                )
            )

        # 9. Determine final action (zero silent auto-filing on any mandatory HITL trigger)
        flag_codes = {f["code"] for f in flags}
        hitl_triggered = bool(flag_codes & mandatory_triggers) or (
            "ineligible_peril_or_exclusion" in flag_codes
        )

        if hitl_triggered:
            return GateDecision(
                action="HITL_REVIEW",
                confidence_score=confidence_score,
                flags=flags,
                vernacular_summary=(
                    "तपासणीमध्ये काही तफावत आढळली आहे. आपला दावा वरिष्ठ अधिकाऱ्यांच्या (HITL) पुनरावलोकनासाठी पाठवला आहे."
                    if draft.language == "mr"
                    else "Verification anomalies detected; claim held for Human Adjuster (HITL) review before NCIP filing."
                ),
            )

        return GateDecision(
            action="AUTO_FILE",
            confidence_score=confidence_score,
            flags=flags,
            vernacular_summary=(
                f"तुमचा {draft.crop} पिकाचा {draft.peril} नुकसान दावा (कलम {track_clause}) यशस्वीरित्या नोंदवला आहे."
                if draft.language == "mr"
                else f"Claim verified under PMFBY Clause {track_clause} and approved for NCIP filing."
            ),
        )
