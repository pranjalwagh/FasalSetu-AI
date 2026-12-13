"""Pydantic v2 data contracts for FasalSetu AI."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

PerilType = Literal[
    "hailstorm",
    "inundation",
    "landslide",
    "post_harvest_rain",
    "drought",
    "pest",
    "cloudburst",
    "natural_fire",
    "cyclone_post_harvest",
    "dry_spell",
    "widespread_pest",
    "flood_widespread",
    "other",
]

ClaimTrackType = Literal[
    "localised_72hr",
    "post_harvest_72hr",
    "area_yield_cce",
    "ineligible",
]

GateActionType = Literal[
    "AUTO_FILE",
    "HITL_REVIEW",
    "BLOCKED_GUARDRAIL",
    "AREA_YIELD_GUIDANCE",
]


class ClaimDraft(BaseModel):
    """Structured claim slots extracted from voice or text intake."""

    farmer_id: str = ""
    farmer_name: str = ""
    language: Literal["mr", "hi", "hinglish", "en"] = "hinglish"
    plot_number: str = ""
    crop: str = ""
    peril: PerilType = "other"
    loss_date: str = ""
    hours_since_loss: Optional[float] = None
    estimated_damage_pct: Optional[int] = Field(default=None, ge=0, le=100)
    days_since_harvest: Optional[int] = Field(default=None, ge=0)
    transcript: str = ""
    missing_fields: list[str] = Field(default_factory=list)


class PolicyResult(BaseModel):
    """Result from land-record verification and PMFBY clause grounding."""

    policy_found: bool = False
    enrolled_crop: Optional[str] = None
    crop_matches: bool = False
    plot_lat: float = 0.0
    plot_lon: float = 0.0
    claim_track: ClaimTrackType = "ineligible"
    within_window: bool = False
    cited_clauses: list[str] = Field(default_factory=list)
    policy_notes: str = ""
    policy_number: Optional[str] = None
    farmer_name: Optional[str] = None
    district: Optional[str] = None
    taluka: Optional[str] = None
    sum_insured_inr: Optional[int] = None


class EvidenceResult(BaseModel):
    """Result from photo EXIF GPS, Gemini Vision damage check, weather, and cluster memory."""

    vision_damage_detected: bool = False
    vision_peril_match: bool = False
    vision_summary: str = ""
    photo_lat: Optional[float] = None
    photo_lon: Optional[float] = None
    gps_distance_km: Optional[float] = None
    weather_api_confirmed: bool = False
    weather_summary: str = ""
    taluka_cluster_count: int = 0
    cluster_boost_applied: bool = False


class GateDecision(BaseModel):
    """Final deterministic RiskGate decision and trace output."""

    action: GateActionType
    confidence_score: float = Field(ge=0.0, le=1.0)
    flags: list[dict[str, Any]] = Field(default_factory=list)
    claim_id: Optional[str] = None
    vernacular_summary: str = ""
    audio_base64: Optional[str] = None
    trace_spans: list[dict[str, Any]] = Field(default_factory=list)


class ClaimRecord(BaseModel):
    """Persisted claim record stored in NCIP ledger or HITL queue."""

    claim_id: str
    status: Literal[
        "AUTO_FILED",
        "HITL_PENDING",
        "APPROVED",
        "SURVEYOR_ASSIGNED",
        "REJECTED",
        "BLOCKED_GUARDRAIL",
        "AREA_YIELD_GUIDANCE",
    ]
    created_at: str
    updated_at: str
    draft: ClaimDraft
    policy: Optional[PolicyResult] = None
    evidence: Optional[EvidenceResult] = None
    decision: GateDecision
    adjuster_note: Optional[str] = None
    taluka: Optional[str] = None
    district: Optional[str] = None


class GuardrailResult(BaseModel):
    """Output of Model Armor / local prompt-injection and PII inspection."""

    allowed: bool = True
    sanitized_text: str = ""
    blocked_reasons: list[str] = Field(default_factory=list)
    pii_redacted: bool = False
    source: Literal["model_armor", "local_fallback"] = "local_fallback"
