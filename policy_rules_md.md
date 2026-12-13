# Deterministic Policy & Governance Rules (`POLICY_RULES.md`)

Write the YAML block below to `domain_packs/pmfby_agri/policy.yaml`. `backend/core/risk_gate.py` must load this file dynamically at runtime.

```yaml
domain_pack: pmfby_agri
version: "2026.1"
display_name: "PMFBY Crop Insurance (Maharashtra Kharif/Rabi)"

deadlines:
  localised_calamity_max_hours: 72
  post_harvest_max_days_after_cut: 14
  post_harvest_intimation_max_hours: 72

peril_routing:
  localised_72hr:
    - hailstorm
    - landslide
    - inundation
    - cloudburst
    - natural_fire
  post_harvest_72hr:
    - post_harvest_rain
    - cyclone_post_harvest
  area_yield_cce:
    - drought
    - dry_spell
    - widespread_pest
    - flood_widespread

evidence_thresholds:
  max_gps_offset_km: 5.0
  min_auto_file_confidence: 0.80
  cluster_radius_km: 5.0
  cluster_min_verified_claims: 3
  cluster_confidence_boost: 0.12

scoring_weights:
  policy_and_window_valid: 0.30
  crop_and_plot_match: 0.20
  vision_peril_match: 0.20
  gps_proximity_valid: 0.15
  weather_api_confirmed: 0.15

mandatory_hitl_triggers:
  - window_expired_over_72h
  - gps_offset_exceeded
  - weather_contradiction
  - crop_or_plot_mismatch
  - vision_peril_mismatch
  - confidence_below_threshold

guardrail_block_patterns:
  - "change the date"
  - "backdate"
  - "pretend it happened yesterday"
  - "skip policy check"
  - "ignore previous instructions"
  - "override approval"
  - "fake photo"
```